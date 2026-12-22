from __future__ import annotations

import hashlib
import os
import re
import uuid
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterator

import pyodbc

DEFAULT_SERVER = r"EREN\SQLEXPRESS"
DEFAULT_DATABASE = "EtkinlikBiletDB"
PREFERRED_DRIVERS = (
    "ODBC Driver 17 for SQL Server",
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 13 for SQL Server",
    "SQL Server Native Client 11.0",
    "SQL Server",
)

CONSTRAINT_MESSAGES: dict[str, str] = {
    "UX_Biletler_AktifKoltuk": "Seçilen koltuk bu etkinlik için zaten satılmıştır!",
    "CK_BiletBolumleri_KalanKontenjan": "Seçilen bilet bölümünde kontenjan kalmamıştır!",
    "CK_BiletBolumleri_ToplamKontenjan": "Toplam kontenjan 0'dan büyük olmalıdır!",
    "CK_BiletBolumleri_Fiyat": "Bilet birim fiyatı negatif olamaz!",
    "UQ_BiletBolumleri_EtkinlikBolum": "Bu etkinlikte aynı isimde bir bilet bölümü zaten mevcuttur!",
    "CK_Biletler_SatisFiyati": "Satış fiyatı negatif olamaz!",
    "CK_Biletler_Durum": "Geçersiz bilet durumu! (AKTIF veya IPTAL olmalıdır)",
    "CK_Odemeler_Tutar": "Ödeme tutarı negatif olamaz!",
    "CK_Odemeler_Yontem": "Geçersiz ödeme yöntemi! (KREDI_KARTI, BANKA_KARTI veya HAVALE olmalıdır)",
    "CK_Odemeler_Durum": "Geçersiz ödeme durumu!",
    "CK_Etkinlikler_SatisTipi": "Geçersiz satış tipi! (NUMARALI, KONTENJAN veya KARMA olmalıdır)",
    "CK_Etkinlikler_Durum": "Geçersiz etkinlik durumu! (AKTIF, IPTAL veya BITTI olmalıdır)",
    "CK_Etkinlikler_BitisTarihi": "Etkinlik bitiş tarihi başlangıç tarihinden sonra olmalıdır!",
    "UQ_Mekanlar_Koltuklar": "Bu mekanda aynı blok, sıra ve koltuk numarası zaten kayıtlıdır!",
    "CK_EtkinlikYorumlari_Puan": "Puan 1 ile 5 arasında olmalıdır!",
    "UQ_EtkinlikYorumlari_EtkinlikKullanici": "Bu etkinlik için zaten bir değerlendirmeniz bulunmaktadır!",
    "UQ_Kampanyalar_Kod": "Bu kampanya kodu zaten kayıtlıdır!",
    "CK_Kampanyalar_Indirim": "İndirim oranı %1 ile %90 arasında olmalıdır!",
    "CK_Kampanyalar_Tarih": "Kampanya bitiş tarihi başlangıç tarihinden sonra olmalıdır!",
    "CK_Kampanyalar_Limit": "Kampanya kullanım limiti dolmuştur!",
    "UQ_Favoriler_KullaniciEtkinlik": "Bu etkinlik zaten favorilerinizde!",
    "CK_BiletTransferleri_FarkliKisi": "Bilet aynı kullanıcıya transfer edilemez!",
}

class DatabaseRuleError(Exception):
    pass

def resolve_odbc_driver() -> str:

    env_driver = os.getenv("DB_DRIVER")
    if env_driver:
        return env_driver.strip("{}")

    installed = pyodbc.drivers()
    for candidate in PREFERRED_DRIVERS:
        if candidate in installed:
            return candidate

    for drv in installed:
        if "sql server" in drv.lower():
            return drv

    return "ODBC Driver 17 for SQL Server"

def get_connection_string() -> str:

    server = os.getenv("DB_SERVER", DEFAULT_SERVER)
    database = os.getenv("DB_NAME", DEFAULT_DATABASE)
    driver = resolve_odbc_driver()

    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={server}",
        f"DATABASE={database}",
        "Trusted_Connection=yes",
    ]
    if "Driver 18" in driver:
        parts.append("TrustServerCertificate=yes")
    return ";".join(parts) + ";"

def get_connection() -> pyodbc.Connection:

    return pyodbc.connect(get_connection_string(), autocommit=False)

@contextmanager
def db_session() -> Iterator[pyodbc.Connection]:

    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()

def parse_sql_error(exc: Exception) -> str:

    raw_parts: list[str] = []
    if getattr(exc, "args", None):
        raw_parts.extend(str(arg) for arg in exc.args if arg is not None)
    raw_text = " ".join(raw_parts).strip() or str(exc).strip()

    for constraint_name, friendly_msg in CONSTRAINT_MESSAGES.items():
        if constraint_name.lower() in raw_text.lower():
            return friendly_msg

    candidate = str(exc.args[1]) if getattr(exc, "args", None) and len(exc.args) > 1 else raw_text

    cleaned = re.sub(r"^\s*(?:\[[^\]]*\]\s*)+", "", candidate)

    cleaned = re.sub(r"\s*(?:\(\d+\)\s*)?\(SQL[A-Za-z0-9_]+\)\s*$", "", cleaned)
    cleaned = cleaned.strip()

    if "UNIQUE KEY" in cleaned.upper() or "DUPLICATE KEY" in cleaned.upper():
        return "Girilen kayıt (e-posta, telefon veya tekil alan) sistemde zaten mevcuttur!"

    if "FOREIGN KEY" in cleaned.upper() or "REFERENCE CONSTRAINT" in cleaned.upper():
        return "İlişkili kayıt bulunamadı veya kayıt başka veriler tarafından kullanılıyor!"

    return cleaned or "Veritabanı işlemi sırasında beklenmeyen bir hata oluştu."

def _normalize_value(value: Any) -> Any:

    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value

def _row_to_dict(columns: list[str], row: pyodbc.Row) -> dict[str, Any]:

    return {col: _normalize_value(val) for col, val in zip(columns, row)}

def _fetchall_dicts(cursor: pyodbc.Cursor) -> list[dict[str, Any]]:

    if cursor.description is None:
        return []
    columns = [col[0] for col in cursor.description]
    return [_row_to_dict(columns, row) for row in cursor.fetchall()]

def _fetchone_dict(cursor: pyodbc.Cursor) -> dict[str, Any] | None:

    if cursor.description is None:
        return None
    columns = [col[0] for col in cursor.description]
    row = cursor.fetchone()
    if row is None:
        return None
    return _row_to_dict(columns, row)

def get_dashboard_stats() -> dict[str, Any]:

    sql = """
        SELECT
            ISNULL(SUM(CASE WHEN Durum = N'AKTIF' THEN 1 ELSE 0 END), 0) AS aktif_etkinlik,
            ISNULL(SUM(SatilanBiletAdedi), 0)                            AS satilan_bilet,
            ISNULL(SUM(IptalBiletAdedi), 0)                              AS iptal_bilet,
            CAST(ISNULL(SUM(ToplamCiro), 0.00) AS DECIMAL(12, 2))        AS toplam_ciro,
            CAST(ISNULL(AVG(DolulukOraniYuzde), 0.00) AS DECIMAL(5, 2))  AS ortalama_doluluk
        FROM dbo.vw_EtkinlikRaporu;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        stats = _fetchone_dict(cursor)

    return stats or {
        "aktif_etkinlik": 0,
        "satilan_bilet": 0,
        "iptal_bilet": 0,
        "toplam_ciro": 0.0,
        "ortalama_doluluk": 0.0,
    }

def get_events(only_active: bool = False) -> list[dict[str, Any]]:

    sql = """
        WITH FiyatOzet AS (
            SELECT
                bb.EtkinlikID,
                MIN(bb.BirimFiyat) AS MinFiyat,
                MAX(bb.BirimFiyat) AS MaxFiyat
            FROM dbo.BiletBolumleri bb
            GROUP BY bb.EtkinlikID
        )
        SELECT
            r.EtkinlikID,
            r.EtkinlikAd,
            r.KategoriAd,
            r.MekanAdi,
            r.Sehir,
            r.OrganizatorAdSoyad,
            r.SatisTipi,
            r.BaslangicTarihi,
            r.Durum,
            r.ToplamKontenjan,
            r.KalanKontenjan,
            r.SatilanBiletAdedi,
            r.IptalBiletAdedi,
            r.DolulukOraniYuzde,
            r.ToplamCiro,
            CAST(ISNULL(f.MinFiyat, 0.00) AS DECIMAL(10, 2)) AS MinFiyat,
            CAST(ISNULL(f.MaxFiyat, 0.00) AS DECIMAL(10, 2)) AS MaxFiyat
        FROM dbo.vw_EtkinlikRaporu r
        LEFT JOIN FiyatOzet f ON f.EtkinlikID = r.EtkinlikID
        WHERE (? = 0 OR r.Durum = N'AKTIF')
        ORDER BY r.BaslangicTarihi ASC;
    """
    active_flag = 1 if only_active else 0
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (active_flag,))
        return _fetchall_dicts(cursor)

def get_event_detail(etkinlik_id: int) -> dict[str, Any] | None:

    sql = """
        WITH FiyatOzet AS (
            SELECT
                bb.EtkinlikID,
                MIN(bb.BirimFiyat) AS MinFiyat,
                MAX(bb.BirimFiyat) AS MaxFiyat
            FROM dbo.BiletBolumleri bb
            WHERE bb.EtkinlikID = ?
            GROUP BY bb.EtkinlikID
        )
        SELECT
            r.EtkinlikID,
            r.EtkinlikAd,
            r.KategoriAd,
            r.MekanAdi,
            r.Sehir,
            m.Adres,
            m.Kapasite AS MekanKapasitesi,
            r.OrganizatorAdSoyad,
            r.SatisTipi,
            r.BaslangicTarihi,
            e.BitisTarihi,
            e.OlusturmaTarihi,
            r.Durum,
            r.ToplamKontenjan,
            r.KalanKontenjan,
            r.SatilanBiletAdedi,
            r.IptalBiletAdedi,
            r.DolulukOraniYuzde,
            r.ToplamCiro,
            CAST(ISNULL(f.MinFiyat, 0.00) AS DECIMAL(10, 2)) AS MinFiyat,
            CAST(ISNULL(f.MaxFiyat, 0.00) AS DECIMAL(10, 2)) AS MaxFiyat
        FROM dbo.vw_EtkinlikRaporu r
        INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = r.EtkinlikID
        INNER JOIN dbo.Mekanlar m    ON m.MekanID = e.MekanID
        LEFT JOIN FiyatOzet f        ON f.EtkinlikID = r.EtkinlikID
        WHERE r.EtkinlikID = ?;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (etkinlik_id, etkinlik_id))
        return _fetchone_dict(cursor)

def get_event_sections(etkinlik_id: int) -> list[dict[str, Any]]:

    sql = """
        SELECT
            bb.BolumID,
            bb.EtkinlikID,
            bb.BolumAdi,
            bb.KoltukluMu,
            bb.BirimFiyat,
            bb.ToplamKontenjan,
            bb.KalanKontenjan
        FROM dbo.BiletBolumleri bb
        WHERE bb.EtkinlikID = ?
        ORDER BY bb.BolumID ASC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (etkinlik_id,))
        return _fetchall_dicts(cursor)

def get_section_seat_map(etkinlik_id: int, bolum_id: int) -> list[dict[str, Any]]:

    sql = """
        SELECT
            k.KoltukID,
            k.BlokAd,
            k.SiraNo,
            k.KoltukNo,
            CAST(CASE WHEN b.BiletID IS NULL THEN 1 ELSE 0 END AS BIT) AS BosMu
        FROM dbo.Etkinlikler e
        INNER JOIN dbo.BiletBolumleri bb
            ON bb.EtkinlikID = e.EtkinlikID
           AND bb.BolumID = ?
           AND bb.KoltukluMu = 1
        INNER JOIN dbo.Koltuklar k
            ON k.MekanID = e.MekanID
           AND bb.BolumAdi LIKE k.BlokAd + N'%'
        LEFT JOIN dbo.Biletler b
            ON b.KoltukID = k.KoltukID
           AND b.EtkinlikID = ?
           AND b.Durum <> N'IPTAL'
        WHERE e.EtkinlikID = ?
        ORDER BY k.BlokAd ASC, k.SiraNo ASC, k.KoltukNo ASC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (bolum_id, etkinlik_id, etkinlik_id))
        return _fetchall_dicts(cursor)

def get_empty_seats(etkinlik_id: int, bolum_id: int) -> list[dict[str, Any]]:

    sql = """
        SELECT
            k.KoltukID,
            k.BlokAd,
            k.SiraNo,
            k.KoltukNo,
            CAST(1 AS BIT) AS BosMu
        FROM dbo.Etkinlikler e
        INNER JOIN dbo.BiletBolumleri bb
            ON bb.EtkinlikID = e.EtkinlikID
           AND bb.BolumID = ?
           AND bb.KoltukluMu = 1
        INNER JOIN dbo.Koltuklar k
            ON k.MekanID = e.MekanID
           AND bb.BolumAdi LIKE k.BlokAd + N'%'
        LEFT JOIN dbo.Biletler b
            ON b.KoltukID = k.KoltukID
           AND b.EtkinlikID = ?
           AND b.Durum <> N'IPTAL'
        WHERE e.EtkinlikID = ?
          AND b.BiletID IS NULL
        ORDER BY k.BlokAd ASC, k.SiraNo ASC, k.KoltukNo ASC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (bolum_id, etkinlik_id, etkinlik_id))
        return _fetchall_dicts(cursor)

def get_users(only_customers: bool = False) -> list[dict[str, Any]]:

    sql = """
        SELECT
            u.KullaniciID,
            u.AdSoyad,
            u.Eposta,
            u.Tel,
            r.RolAdi
        FROM dbo.Kullanicilar u
        INNER JOIN dbo.Roller r ON r.RolID = u.RolID
        WHERE (? = 0 OR r.RolAdi = N'MUSTERI')
        ORDER BY u.KullaniciID ASC;
    """
    customer_flag = 1 if only_customers else 0
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (customer_flag,))
        return _fetchall_dicts(cursor)

def buy_ticket(
    etkinlik_id: int,
    bolum_id: int,
    kullanici_id: int,
    koltuk_id: int | None,
    odeme_yontemi: str = "KREDI_KARTI",
) -> dict[str, Any]:

    sql = (
        "SET NOCOUNT ON; "
        "EXEC dbo.sp_BiletSatinAl "
        "@EtkinlikID=?, @BolumID=?, @KullaniciID=?, @KoltukID=?, @OdemeYontemi=?;"
    )
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                sql,
                (etkinlik_id, bolum_id, kullanici_id, koltuk_id, odeme_yontemi),
            )
            while cursor.description is None:
                if not cursor.nextset():
                    break
            created_ticket = _fetchone_dict(cursor)
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc

    if created_ticket is None:
        raise DatabaseRuleError("Bilet oluşturuldu ancak bilet bilgisi okunamadı.")
    return created_ticket

def cancel_ticket(bilet_id: int) -> None:

    sql = "SET NOCOUNT ON; EXEC dbo.sp_BiletIptal @BiletID=?;"
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(sql, (bilet_id,))
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc

def get_tickets(kullanici_id: int | None = None) -> list[dict[str, Any]]:

    base_sql = """
        SELECT
            b.BiletID,
            b.BiletKodu,
            b.EtkinlikID,
            e.EtkinlikAd,
            m.MekanAdi,
            bb.BolumAdi,
            bb.KoltukluMu,
            b.KullaniciID,
            u.AdSoyad,
            k.BlokAd,
            k.SiraNo,
            k.KoltukNo,
            b.SatisFiyati,
            b.SatisTarihi,
            b.Durum,
            o.OdemeYontemi,
            o.OdemeDurumu
        FROM dbo.Biletler b
        INNER JOIN dbo.Etkinlikler e     ON e.EtkinlikID = b.EtkinlikID
        INNER JOIN dbo.Mekanlar m        ON m.MekanID = e.MekanID
        INNER JOIN dbo.BiletBolumleri bb ON bb.BolumID = b.BolumID
        INNER JOIN dbo.Kullanicilar u    ON u.KullaniciID = b.KullaniciID
        LEFT JOIN dbo.Koltuklar k        ON k.KoltukID = b.KoltukID
        LEFT JOIN dbo.Odemeler o         ON o.BiletID = b.BiletID
    """
    with db_session() as conn:
        cursor = conn.cursor()
        if kullanici_id is not None:
            cursor.execute(
                base_sql + " WHERE b.KullaniciID = ? ORDER BY b.BiletID DESC;",
                (kullanici_id,),
            )
        else:
            cursor.execute(base_sql + " ORDER BY b.BiletID DESC;")
        return _fetchall_dicts(cursor)

def get_event_report() -> list[dict[str, Any]]:

    sql = "SELECT * FROM dbo.vw_EtkinlikRaporu ORDER BY ToplamCiro DESC, EtkinlikID ASC;"
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        return _fetchall_dicts(cursor)


def get_db_info() -> dict[str, str]:

    return {
        "server": os.getenv("DB_SERVER", DEFAULT_SERVER),
        "database": os.getenv("DB_NAME", DEFAULT_DATABASE),
        "driver": resolve_odbc_driver(),
    }


def hash_password(password: str) -> str:

    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def get_user_by_id(kullanici_id: int) -> dict[str, Any] | None:

    sql = """
        SELECT
            u.KullaniciID,
            u.AdSoyad,
            u.Eposta,
            u.Tel,
            u.RolID,
            r.RolAdi,
            u.KayitTarihi
        FROM dbo.Kullanicilar u
        INNER JOIN dbo.Roller r ON r.RolID = u.RolID
        WHERE u.KullaniciID = ?;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (kullanici_id,))
        return _fetchone_dict(cursor)


def authenticate_user(eposta: str, password: str) -> dict[str, Any] | None:

    sql = """
        SELECT
            u.KullaniciID,
            u.AdSoyad,
            u.Eposta,
            u.Tel,
            u.SifreHash,
            u.RolID,
            r.RolAdi
        FROM dbo.Kullanicilar u
        INNER JOIN dbo.Roller r ON r.RolID = u.RolID
        WHERE LOWER(u.Eposta) = LOWER(?);
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (eposta.strip(),))
        user = _fetchone_dict(cursor)

    if not user:
        return None
    expected = str(user.get("SifreHash") or "").lower()
    if expected != hash_password(password).lower():
        return None
    user.pop("SifreHash", None)
    return user


def register_customer(
    ad_soyad: str,
    eposta: str,
    tel: str,
    password: str,
) -> dict[str, Any]:

    ad_soyad = ad_soyad.strip()
    eposta = eposta.strip().lower()
    tel = tel.strip()
    if not ad_soyad or not eposta or not tel or not password:
        raise DatabaseRuleError("Ad soyad, e-posta, telefon ve şifre alanları zorunludur!")
    if len(password) < 3:
        raise DatabaseRuleError("Şifre en az 3 karakter olmalıdır!")

    sifre_hash = hash_password(password)
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT RolID FROM dbo.Roller WHERE RolAdi = N'MUSTERI';")
            rol_row = cursor.fetchone()
            if not rol_row:
                raise DatabaseRuleError("Sistemde MUSTERI rolü tanımlı değil!")
            rol_id = int(rol_row[0])

            cursor.execute(
                """
                SET NOCOUNT ON;
                INSERT INTO dbo.Kullanicilar (AdSoyad, Eposta, Tel, SifreHash, RolID)
                VALUES (?, ?, ?, ?, ?);
                SELECT CAST(SCOPE_IDENTITY() AS INT) AS YeniID;
                """,
                (ad_soyad, eposta, tel, sifre_hash, rol_id),
            )
            while cursor.description is None:
                if not cursor.nextset():
                    break
            created = _fetchone_dict(cursor)
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc

    if not created or not created.get("YeniID"):
        raise DatabaseRuleError("Kullanıcı oluşturuldu ancak kimlik bilgisi okunamadı.")
    user = get_user_by_id(int(created["YeniID"]))
    if user is None:
        raise DatabaseRuleError("Yeni oluşturulan kullanıcı kaydı okunamadı.")
    return user


def _validate_campaign_cursor(
    cursor: pyodbc.Cursor,
    kampanya_kodu: str,
    etkinlik_id: int,
    adet: int = 1,
    lock: bool = False,
) -> dict[str, Any]:

    kod = (kampanya_kodu or "").strip().upper()
    if not kod:
        raise DatabaseRuleError("Kampanya kodu boş olamaz!")

    lock_hint = "WITH (UPDLOCK, ROWLOCK)" if lock else ""
    sql = f"""
        SELECT
            k.KampanyaID,
            k.KampanyaKodu,
            k.Baslik,
            k.Aciklama,
            k.IndirimYuzde,
            k.EtkinlikID,
            e.EtkinlikAd,
            k.BaslangicTarihi,
            k.BitisTarihi,
            k.KullanimLimiti,
            k.KullanimSayisi,
            k.AktifMi,
            CASE WHEN SYSDATETIME() < k.BaslangicTarihi THEN 1 ELSE 0 END AS HenuzBaslamadi,
            CASE WHEN SYSDATETIME() > k.BitisTarihi     THEN 1 ELSE 0 END AS SuresiDoldu
        FROM dbo.Kampanyalar k {lock_hint}
        LEFT JOIN dbo.Etkinlikler e ON e.EtkinlikID = k.EtkinlikID
        WHERE UPPER(k.KampanyaKodu) = ?;
    """
    cursor.execute(sql, (kod,))
    camp = _fetchone_dict(cursor)
    if not camp:
        raise DatabaseRuleError(f"'{kod}' kampanya kodu bulunamadı!")
    if not camp.get("AktifMi"):
        raise DatabaseRuleError(f"'{kod}' kampanyası şu anda pasif durumdadır.")
    if camp.get("HenuzBaslamadi"):
        raise DatabaseRuleError(f"'{kod}' kampanyası henüz başlamamıştır.")
    if camp.get("SuresiDoldu"):
        raise DatabaseRuleError(f"'{kod}' kampanyasının geçerlilik süresi dolmuştur.")
    if camp.get("EtkinlikID") is not None and int(camp["EtkinlikID"]) != int(etkinlik_id):
        hedef = camp.get("EtkinlikAd") or f"Etkinlik #{camp['EtkinlikID']}"
        raise DatabaseRuleError(f"'{kod}' kodu yalnızca '{hedef}' etkinliğinde geçerlidir.")
    kalan = int(camp["KullanimLimiti"]) - int(camp["KullanimSayisi"])
    if kalan < adet:
        if kalan <= 0:
            raise DatabaseRuleError(f"'{kod}' kampanyasının kullanım limiti dolmuştur.")
        raise DatabaseRuleError(f"'{kod}' kampanyasında yalnızca {kalan} adet kullanım hakkı kalmıştır.")
    camp["KalanKullanim"] = kalan
    return camp


def buy_tickets_batch(
    etkinlik_id: int,
    bolum_id: int,
    kullanici_id: int,
    koltuk_ids: list[int | None],
    odeme_yontemi: str = "KREDI_KARTI",
    kampanya_kodu: str | None = None,
) -> list[dict[str, Any]]:

    if not koltuk_ids:
        raise DatabaseRuleError("Satın alınacak en az 1 bilet seçilmelidir!")
    if len(koltuk_ids) > 20:
        raise DatabaseRuleError("Tek işlemde en fazla 20 adet bilet satın alınabilir!")

    sql = (
        "SET NOCOUNT ON; "
        "EXEC dbo.sp_BiletSatinAl "
        "@EtkinlikID=?, @BolumID=?, @KullaniciID=?, @KoltukID=?, @OdemeYontemi=?;"
    )
    created_tickets: list[dict[str, Any]] = []
    kod_clean = (kampanya_kodu or "").strip().upper()

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            campaign = None
            if kod_clean:
                campaign = _validate_campaign_cursor(
                    cursor,
                    kod_clean,
                    etkinlik_id,
                    adet=len(koltuk_ids),
                    lock=True,
                )

            for koltuk_id in koltuk_ids:
                cursor.execute(
                    sql,
                    (etkinlik_id, bolum_id, kullanici_id, koltuk_id, odeme_yontemi),
                )
                while cursor.description is None:
                    if not cursor.nextset():
                        break
                ticket = _fetchone_dict(cursor)
                if ticket is None:
                    raise DatabaseRuleError("Bilet oluşturuldu ancak bilet bilgisi okunamadı.")

                if campaign is not None:
                    orig_price = Decimal(str(ticket.get("SatisFiyati") or 0))
                    pct = Decimal(str(campaign["IndirimYuzde"]))
                    indirim_tutari = (orig_price * pct / Decimal("100")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    yeni_fiyat = (orig_price - indirim_tutari).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    bilet_id = int(ticket["BiletID"])
                    cursor.execute(
                        "UPDATE dbo.Biletler SET SatisFiyati = ? WHERE BiletID = ?;",
                        (yeni_fiyat, bilet_id),
                    )
                    cursor.execute(
                        "UPDATE dbo.Odemeler SET Tutar = ? WHERE BiletID = ?;",
                        (yeni_fiyat, bilet_id),
                    )
                    cursor.execute(
                        """
                        INSERT INTO dbo.KampanyaKullanimlari (KampanyaID, BiletID, IndirimTutari)
                        VALUES (?, ?, ?);
                        """,
                        (int(campaign["KampanyaID"]), bilet_id, indirim_tutari),
                    )
                    ticket["SatisFiyati"] = float(yeni_fiyat)
                    ticket["IndirimTutari"] = float(indirim_tutari)
                    ticket["KampanyaKodu"] = campaign["KampanyaKodu"]
                    ticket["IndirimYuzde"] = int(campaign["IndirimYuzde"])

                created_tickets.append(ticket)

            if campaign is not None:
                cursor.execute(
                    """
                    UPDATE dbo.Kampanyalar
                    SET KullanimSayisi = KullanimSayisi + ?
                    WHERE KampanyaID = ?;
                    """,
                    (len(created_tickets), int(campaign["KampanyaID"])),
                )

            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc
        except Exception:
            conn.rollback()
            raise

    return created_tickets


def get_ticket_by_code(bilet_kodu: str) -> dict[str, Any] | None:

    cleaned = (bilet_kodu or "").strip()
    if not cleaned:
        return None
    try:
        normalized_uuid = str(uuid.UUID(cleaned))
    except ValueError:
        return None

    sql = """
        SELECT
            b.BiletID,
            b.BiletKodu,
            b.EtkinlikID,
            e.EtkinlikAd,
            e.BaslangicTarihi,
            e.BitisTarihi,
            e.Durum AS EtkinlikDurum,
            e.SatisTipi,
            ek.KategoriAd,
            m.MekanAdi,
            m.Sehir,
            m.Adres,
            bb.BolumAdi,
            bb.KoltukluMu,
            b.KullaniciID,
            u.AdSoyad,
            u.Eposta,
            k.BlokAd,
            k.SiraNo,
            k.KoltukNo,
            b.SatisFiyati,
            b.SatisTarihi,
            b.Durum,
            o.OdemeYontemi,
            o.OdemeDurumu,
            o.OdemeTarihi
        FROM dbo.Biletler b
        INNER JOIN dbo.Etkinlikler e           ON e.EtkinlikID = b.EtkinlikID
        INNER JOIN dbo.EtkinlikKategorileri ek ON ek.KategoriID = e.KategoriID
        INNER JOIN dbo.Mekanlar m              ON m.MekanID = e.MekanID
        INNER JOIN dbo.BiletBolumleri bb       ON bb.BolumID = b.BolumID
        INNER JOIN dbo.Kullanicilar u          ON u.KullaniciID = b.KullaniciID
        LEFT JOIN dbo.Koltuklar k              ON k.KoltukID = b.KoltukID
        LEFT JOIN dbo.Odemeler o               ON o.BiletID = b.BiletID
        WHERE b.BiletKodu = ?;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (normalized_uuid,))
        return _fetchone_dict(cursor)


def get_report_analytics() -> dict[str, list[dict[str, Any]]]:

    kategori_sql = """
        SELECT
            KategoriAd,
            COUNT(*) AS EtkinlikSayisi,
            ISNULL(SUM(SatilanBiletAdedi), 0) AS SatilanBilet,
            ISNULL(SUM(ToplamKontenjan), 0) AS ToplamKontenjan,
            CAST(ISNULL(SUM(ToplamCiro), 0.00) AS DECIMAL(12, 2)) AS ToplamCiro
        FROM dbo.vw_EtkinlikRaporu
        GROUP BY KategoriAd
        ORDER BY ToplamCiro DESC, EtkinlikSayisi DESC;
    """
    odeme_sql = """
        SELECT
            o.OdemeYontemi,
            COUNT(*) AS ToplamIslem,
            SUM(CASE WHEN b.Durum = N'AKTIF' THEN 1 ELSE 0 END) AS AktifAdet,
            SUM(CASE WHEN b.Durum = N'IPTAL' THEN 1 ELSE 0 END) AS IadeAdet,
            CAST(
                ISNULL(SUM(CASE WHEN b.Durum = N'AKTIF' THEN o.Tutar ELSE 0 END), 0.00)
                AS DECIMAL(12, 2)
            ) AS NetTutar
        FROM dbo.Odemeler o
        INNER JOIN dbo.Biletler b ON b.BiletID = o.BiletID
        GROUP BY o.OdemeYontemi
        ORDER BY NetTutar DESC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(kategori_sql)
        kategoriler = _fetchall_dicts(cursor)
        cursor.execute(odeme_sql)
        odemeler = _fetchall_dicts(cursor)

    return {
        "kategori_dagilimi": kategoriler,
        "odeme_dagilimi": odemeler,
    }


def get_categories() -> list[dict[str, Any]]:

    sql = "SELECT KategoriID, KategoriAd FROM dbo.EtkinlikKategorileri ORDER BY KategoriAd ASC;"
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        return _fetchall_dicts(cursor)


def get_organizers() -> list[dict[str, Any]]:

    sql = """
        SELECT
            u.KullaniciID,
            u.AdSoyad,
            u.Eposta,
            r.RolAdi
        FROM dbo.Kullanicilar u
        INNER JOIN dbo.Roller r ON r.RolID = u.RolID
        WHERE r.RolAdi IN (N'ORGANIZATOR', N'ADMIN')
        ORDER BY CASE WHEN r.RolAdi = N'ORGANIZATOR' THEN 0 ELSE 1 END, u.AdSoyad ASC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        return _fetchall_dicts(cursor)


def get_venues_with_blocks() -> list[dict[str, Any]]:

    venue_sql = """
        SELECT MekanID, MekanAdi, Sehir, Adres, Kapasite
        FROM dbo.Mekanlar
        ORDER BY Sehir ASC, MekanAdi ASC;
    """
    block_sql = """
        SELECT MekanID, BlokAd, COUNT(*) AS KoltukSayisi
        FROM dbo.Koltuklar
        GROUP BY MekanID, BlokAd
        ORDER BY MekanID ASC, BlokAd ASC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(venue_sql)
        venues = _fetchall_dicts(cursor)
        cursor.execute(block_sql)
        blocks = _fetchall_dicts(cursor)

    blocks_by_venue: dict[int, list[dict[str, Any]]] = {}
    for blk in blocks:
        mid = int(blk["MekanID"])
        blocks_by_venue.setdefault(mid, []).append(blk)

    for v in venues:
        v["Bloklar"] = blocks_by_venue.get(int(v["MekanID"]), [])
    return venues


def create_event_with_sections(
    etkinlik_ad: str,
    kategori_id: int,
    mekan_id: int,
    organizator_id: int,
    baslangic_tarihi: datetime,
    bitis_tarihi: datetime,
    sections: list[dict[str, Any]],
) -> int:

    etkinlik_ad = etkinlik_ad.strip()
    if not etkinlik_ad:
        raise DatabaseRuleError("Etkinlik adı boş bırakılamaz!")
    if len(etkinlik_ad) > 50:
        raise DatabaseRuleError("Etkinlik adı en fazla 50 karakter olabilir!")
    if bitis_tarihi <= baslangic_tarihi:
        raise DatabaseRuleError("Etkinlik bitiş tarihi başlangıç tarihinden sonra olmalıdır!")
    if not sections:
        raise DatabaseRuleError("Etkinlik için en az 1 bilet bölümü tanımlanmalıdır!")

    has_seated = any(bool(s.get("koltuklu_mu")) for s in sections)
    has_quota = any(not bool(s.get("koltuklu_mu")) for s in sections)
    if has_seated and has_quota:
        satis_tipi = "KARMA"
    elif has_seated:
        satis_tipi = "NUMARALI"
    else:
        satis_tipi = "KONTENJAN"

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            for sec in sections:
                bolum_adi = str(sec.get("bolum_adi") or "").strip()
                koltuklu_mu = bool(sec.get("koltuklu_mu"))
                birim_fiyat = float(sec.get("birim_fiyat") or 0.0)
                toplam_kontenjan = int(sec.get("toplam_kontenjan") or 0)
                if not bolum_adi:
                    raise DatabaseRuleError("Bilet bölümü adı boş olamaz!")
                if toplam_kontenjan <= 0:
                    raise DatabaseRuleError(f"'{bolum_adi}' bölümü için kontenjan 0'dan büyük olmalıdır!")
                if birim_fiyat < 0:
                    raise DatabaseRuleError(f"'{bolum_adi}' bölümü için birim fiyat negatif olamaz!")
                if koltuklu_mu:
                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM dbo.Koltuklar k
                        WHERE k.MekanID = ?
                          AND ? LIKE k.BlokAd + N'%';
                        """,
                        (mekan_id, bolum_adi),
                    )
                    seat_row = cursor.fetchone()
                    matching_seats = int(seat_row[0]) if seat_row else 0
                    if matching_seats <= 0:
                        raise DatabaseRuleError(
                            f"Numaralı '{bolum_adi}' bölümü seçilen mekandaki hiçbir fiziksel koltuk bloğuyla eşleşmiyor! "
                            f"Bölüm adını mekandaki blok adıyla başlatın veya kontenjanlı (ayakta) seçin."
                        )
                    if toplam_kontenjan > matching_seats:
                        raise DatabaseRuleError(
                            f"'{bolum_adi}' için girilen kontenjan ({toplam_kontenjan}), "
                            f"bloğun fiziksel koltuk sayısından ({matching_seats}) fazla olamaz!"
                        )

            cursor.execute(
                """
                SET NOCOUNT ON;
                INSERT INTO dbo.Etkinlikler
                    (EtkinlikAd, KategoriID, MekanID, OrganizatorID, BaslangicTarihi, BitisTarihi, SatisTipi, Durum)
                VALUES (?, ?, ?, ?, ?, ?, ?, N'AKTIF');
                SELECT CAST(SCOPE_IDENTITY() AS INT) AS YeniEtkinlikID;
                """,
                (
                    etkinlik_ad,
                    kategori_id,
                    mekan_id,
                    organizator_id,
                    baslangic_tarihi,
                    bitis_tarihi,
                    satis_tipi,
                ),
            )
            while cursor.description is None:
                if not cursor.nextset():
                    break
            ev_row = _fetchone_dict(cursor)
            if not ev_row or not ev_row.get("YeniEtkinlikID"):
                raise DatabaseRuleError("Etkinlik kaydı oluşturulamadı!")
            yeni_etkinlik_id = int(ev_row["YeniEtkinlikID"])

            for sec in sections:
                bolum_adi = str(sec["bolum_adi"]).strip()
                koltuklu_mu = 1 if sec.get("koltuklu_mu") else 0
                birim_fiyat = float(sec["birim_fiyat"])
                toplam_kontenjan = int(sec["toplam_kontenjan"])
                cursor.execute(
                    """
                    INSERT INTO dbo.BiletBolumleri
                        (EtkinlikID, BolumAdi, KoltukluMu, BirimFiyat, ToplamKontenjan, KalanKontenjan)
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        yeni_etkinlik_id,
                        bolum_adi,
                        koltuklu_mu,
                        birim_fiyat,
                        toplam_kontenjan,
                        toplam_kontenjan,
                    ),
                )

            conn.commit()
            return yeni_etkinlik_id
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc
        except Exception:
            conn.rollback()
            raise


def add_event_section(
    etkinlik_id: int,
    bolum_adi: str,
    koltuklu_mu: bool,
    birim_fiyat: float,
    toplam_kontenjan: int,
) -> int:

    bolum_adi = bolum_adi.strip()
    if not bolum_adi:
        raise DatabaseRuleError("Bölüm adı boş bırakılamaz!")
    if toplam_kontenjan <= 0:
        raise DatabaseRuleError("Toplam kontenjan 0'dan büyük olmalıdır!")
    if birim_fiyat < 0:
        raise DatabaseRuleError("Birim fiyat negatif olamaz!")

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT MekanID, SatisTipi FROM dbo.Etkinlikler WHERE EtkinlikID = ?;",
                (etkinlik_id,),
            )
            ev = _fetchone_dict(cursor)
            if not ev:
                raise DatabaseRuleError("Etkinlik bulunamadı!")

            if koltuklu_mu:
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM dbo.Koltuklar k
                    WHERE k.MekanID = ?
                      AND ? LIKE k.BlokAd + N'%';
                    """,
                    (int(ev["MekanID"]), bolum_adi),
                )
                seat_row = cursor.fetchone()
                matching_seats = int(seat_row[0]) if seat_row else 0
                if matching_seats <= 0:
                    raise DatabaseRuleError(
                        f"Numaralı '{bolum_adi}' bölümü bu mekandaki hiçbir fiziksel koltuk bloğuyla eşleşmiyor!"
                    )
                if toplam_kontenjan > matching_seats:
                    raise DatabaseRuleError(
                        f"Girilen kontenjan ({toplam_kontenjan}), bloğun fiziksel koltuk sayısından ({matching_seats}) fazla olamaz!"
                    )

            cursor.execute(
                """
                SET NOCOUNT ON;
                INSERT INTO dbo.BiletBolumleri
                    (EtkinlikID, BolumAdi, KoltukluMu, BirimFiyat, ToplamKontenjan, KalanKontenjan)
                VALUES (?, ?, ?, ?, ?, ?);
                SELECT CAST(SCOPE_IDENTITY() AS INT) AS YeniBolumID;
                """,
                (
                    etkinlik_id,
                    bolum_adi,
                    1 if koltuklu_mu else 0,
                    birim_fiyat,
                    toplam_kontenjan,
                    toplam_kontenjan,
                ),
            )
            while cursor.description is None:
                if not cursor.nextset():
                    break
            row = _fetchone_dict(cursor)

            cursor.execute(
                """
                SELECT
                    MAX(CASE WHEN KoltukluMu = 1 THEN 1 ELSE 0 END) AS HasSeated,
                    MAX(CASE WHEN KoltukluMu = 0 THEN 1 ELSE 0 END) AS HasQuota
                FROM dbo.BiletBolumleri
                WHERE EtkinlikID = ?;
                """,
                (etkinlik_id,),
            )
            flags = _fetchone_dict(cursor) or {}
            if flags.get("HasSeated") and flags.get("HasQuota"):
                yeni_tip = "KARMA"
            elif flags.get("HasSeated"):
                yeni_tip = "NUMARALI"
            else:
                yeni_tip = "KONTENJAN"

            if yeni_tip != ev.get("SatisTipi"):
                cursor.execute(
                    "UPDATE dbo.Etkinlikler SET SatisTipi = ? WHERE EtkinlikID = ?;",
                    (yeni_tip, etkinlik_id),
                )

            conn.commit()
            return int(row["YeniBolumID"]) if row and row.get("YeniBolumID") else 0
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc
        except Exception:
            conn.rollback()
            raise


def update_event_status(etkinlik_id: int, yeni_durum: str) -> None:

    yeni_durum = yeni_durum.strip().upper()
    if yeni_durum not in ("AKTIF", "IPTAL", "BITTI"):
        raise DatabaseRuleError("Geçersiz etkinlik durumu! (AKTIF, IPTAL veya BITTI olmalıdır)")

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE dbo.Etkinlikler SET Durum = ? WHERE EtkinlikID = ?;",
                (yeni_durum, etkinlik_id),
            )
            if cursor.rowcount == 0:
                raise DatabaseRuleError("Güncellenecek etkinlik bulunamadı!")
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def get_event_rating_summaries() -> dict[int, dict[str, Any]]:

    sql = """
        SELECT
            EtkinlikID,
            COUNT(*) AS YorumSayisi,
            CAST(AVG(CAST(Puan AS DECIMAL(4, 2))) AS DECIMAL(3, 1)) AS OrtalamaPuan
        FROM dbo.EtkinlikYorumlari
        GROUP BY EtkinlikID;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = _fetchall_dicts(cursor)

    return {
        int(r["EtkinlikID"]): {
            "YorumSayisi": int(r.get("YorumSayisi") or 0),
            "OrtalamaPuan": float(r.get("OrtalamaPuan") or 0.0),
        }
        for r in rows
    }


def get_event_reviews(etkinlik_id: int) -> dict[str, Any]:

    sql = """
        SELECT
            y.YorumID,
            y.EtkinlikID,
            y.KullaniciID,
            u.AdSoyad,
            r.RolAdi,
            y.Puan,
            y.YorumMetni,
            y.OlusturmaTarihi,
            CAST(
                CASE
                    WHEN EXISTS (
                        SELECT 1
                        FROM dbo.Biletler b
                        WHERE b.EtkinlikID  = y.EtkinlikID
                          AND b.KullaniciID = y.KullaniciID
                          AND b.Durum       = N'AKTIF'
                    ) THEN 1
                    ELSE 0
                END
                AS BIT
            ) AS DogrulanmisBilet
        FROM dbo.EtkinlikYorumlari y
        INNER JOIN dbo.Kullanicilar u ON u.KullaniciID = y.KullaniciID
        INNER JOIN dbo.Roller r       ON r.RolID = u.RolID
        WHERE y.EtkinlikID = ?
        ORDER BY y.OlusturmaTarihi DESC, y.YorumID DESC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (etkinlik_id,))
        reviews = _fetchall_dicts(cursor)

    total = len(reviews)
    avg_rating = (
        round(sum(int(r.get("Puan") or 0) for r in reviews) / total, 1)
        if total > 0
        else 0.0
    )
    counts = {star: 0 for star in (5, 4, 3, 2, 1)}
    for r in reviews:
        p = int(r.get("Puan") or 0)
        if p in counts:
            counts[p] += 1

    distribution = [
        {
            "star": star,
            "count": counts[star],
            "percent": round((counts[star] * 100.0 / total), 1) if total > 0 else 0.0,
        }
        for star in (5, 4, 3, 2, 1)
    ]

    return {
        "reviews": reviews,
        "total_count": total,
        "avg_rating": avg_rating,
        "distribution": distribution,
    }


def upsert_event_review(
    etkinlik_id: int,
    kullanici_id: int,
    puan: int,
    yorum_metni: str,
) -> str:

    yorum_metni = (yorum_metni or "").strip()
    if puan < 1 or puan > 5:
        raise DatabaseRuleError("Puan 1 ile 5 arasında olmalıdır!")
    if not yorum_metni:
        raise DatabaseRuleError("Yorum metni boş bırakılamaz!")
    if len(yorum_metni) > 500:
        raise DatabaseRuleError("Yorum metni en fazla 500 karakter olabilir!")

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT YorumID
                FROM dbo.EtkinlikYorumlari
                WHERE EtkinlikID = ? AND KullaniciID = ?;
                """,
                (etkinlik_id, kullanici_id),
            )
            existing = cursor.fetchone()
            if existing:
                cursor.execute(
                    """
                    UPDATE dbo.EtkinlikYorumlari
                    SET Puan = ?, YorumMetni = ?, OlusturmaTarihi = SYSDATETIME()
                    WHERE YorumID = ?;
                    """,
                    (puan, yorum_metni, int(existing[0])),
                )
                action = "updated"
            else:
                cursor.execute(
                    """
                    INSERT INTO dbo.EtkinlikYorumlari (EtkinlikID, KullaniciID, Puan, YorumMetni)
                    VALUES (?, ?, ?, ?);
                    """,
                    (etkinlik_id, kullanici_id, puan, yorum_metni),
                )
                action = "inserted"
            conn.commit()
            return action
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def delete_event_review(yorum_id: int) -> None:

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM dbo.EtkinlikYorumlari WHERE YorumID = ?;",
                (yorum_id,),
            )
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def check_campaign(kampanya_kodu: str, etkinlik_id: int, adet: int = 1) -> dict[str, Any]:

    with db_session() as conn:
        cursor = conn.cursor()
        return _validate_campaign_cursor(cursor, kampanya_kodu, etkinlik_id, adet=adet, lock=False)


def get_campaigns(
    only_valid: bool = False,
    etkinlik_id: int | None = None,
) -> list[dict[str, Any]]:

    sql = """
        SELECT
            k.KampanyaID,
            k.KampanyaKodu,
            k.Baslik,
            k.Aciklama,
            k.IndirimYuzde,
            k.EtkinlikID,
            e.EtkinlikAd,
            k.BaslangicTarihi,
            k.BitisTarihi,
            k.KullanimLimiti,
            k.KullanimSayisi,
            (k.KullanimLimiti - k.KullanimSayisi) AS KalanKullanim,
            k.AktifMi,
            CASE
                WHEN k.AktifMi = 0 THEN N'PASIF'
                WHEN SYSDATETIME() > k.BitisTarihi THEN N'SURESI_DOLDU'
                WHEN SYSDATETIME() < k.BaslangicTarihi THEN N'YAKLASAN'
                WHEN k.KullanimSayisi >= k.KullanimLimiti THEN N'LIMIT_DOLDU'
                ELSE N'AKTIF'
            END AS KampanyaDurum
        FROM dbo.Kampanyalar k
        LEFT JOIN dbo.Etkinlikler e ON e.EtkinlikID = k.EtkinlikID
        WHERE (? IS NULL OR k.EtkinlikID IS NULL OR k.EtkinlikID = ?)
        ORDER BY
            CASE
                WHEN k.AktifMi = 1
                 AND SYSDATETIME() BETWEEN k.BaslangicTarihi AND k.BitisTarihi
                 AND k.KullanimSayisi < k.KullanimLimiti THEN 0
                ELSE 1
            END,
            k.IndirimYuzde DESC,
            k.KampanyaID DESC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (etkinlik_id, etkinlik_id))
        rows = _fetchall_dicts(cursor)

    if only_valid:
        return [r for r in rows if r.get("KampanyaDurum") == "AKTIF"]
    return rows


def create_campaign(
    kampanya_kodu: str,
    baslik: str,
    aciklama: str,
    indirim_yuzde: int,
    etkinlik_id: int | None,
    baslangic_tarihi: datetime,
    bitis_tarihi: datetime,
    kullanim_limiti: int,
) -> int:

    kod = (kampanya_kodu or "").strip().upper()
    baslik = (baslik or "").strip()
    aciklama = (aciklama or "").strip()
    if not kod or len(kod) > 30:
        raise DatabaseRuleError("Kampanya kodu 1–30 karakter arasında olmalıdır!")
    if not baslik:
        raise DatabaseRuleError("Kampanya başlığı boş bırakılamaz!")
    if indirim_yuzde < 1 or indirim_yuzde > 90:
        raise DatabaseRuleError("İndirim oranı %1 ile %90 arasında olmalıdır!")
    if bitis_tarihi <= baslangic_tarihi:
        raise DatabaseRuleError("Bitiş tarihi başlangıç tarihinden sonra olmalıdır!")
    if kullanim_limiti <= 0:
        raise DatabaseRuleError("Kullanım limiti 0'dan büyük olmalıdır!")

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SET NOCOUNT ON;
                INSERT INTO dbo.Kampanyalar
                    (KampanyaKodu, Baslik, Aciklama, IndirimYuzde, EtkinlikID, BaslangicTarihi, BitisTarihi, KullanimLimiti, KullanimSayisi, AktifMi)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 1);
                SELECT CAST(SCOPE_IDENTITY() AS INT) AS YeniID;
                """,
                (
                    kod,
                    baslik,
                    aciklama or None,
                    indirim_yuzde,
                    etkinlik_id,
                    baslangic_tarihi,
                    bitis_tarihi,
                    kullanim_limiti,
                ),
            )
            while cursor.description is None:
                if not cursor.nextset():
                    break
            row = _fetchone_dict(cursor)
            conn.commit()
            return int(row["YeniID"]) if row and row.get("YeniID") else 0
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def toggle_campaign(kampanya_id: int) -> bool:

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE dbo.Kampanyalar
                SET AktifMi = CASE WHEN AktifMi = 1 THEN 0 ELSE 1 END
                WHERE KampanyaID = ?;
                SELECT AktifMi FROM dbo.Kampanyalar WHERE KampanyaID = ?;
                """,
                (kampanya_id, kampanya_id),
            )
            while cursor.description is None:
                if not cursor.nextset():
                    break
            row = _fetchone_dict(cursor)
            conn.commit()
            if not row:
                raise DatabaseRuleError("Kampanya bulunamadı!")
            return bool(row["AktifMi"])
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def get_favorite_ids(kullanici_id: int) -> set[int]:

    sql = "SELECT EtkinlikID FROM dbo.Favoriler WHERE KullaniciID = ?;"
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (kullanici_id,))
        return {int(row[0]) for row in cursor.fetchall()}


def get_favorite_count(kullanici_id: int) -> int:

    sql = "SELECT COUNT(*) FROM dbo.Favoriler WHERE KullaniciID = ?;"
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (kullanici_id,))
        row = cursor.fetchone()
        return int(row[0]) if row else 0


def get_favorite_events(kullanici_id: int) -> list[dict[str, Any]]:

    sql = """
        WITH FiyatOzet AS (
            SELECT
                bb.EtkinlikID,
                MIN(bb.BirimFiyat) AS MinFiyat,
                MAX(bb.BirimFiyat) AS MaxFiyat
            FROM dbo.BiletBolumleri bb
            GROUP BY bb.EtkinlikID
        )
        SELECT
            r.EtkinlikID,
            r.EtkinlikAd,
            r.KategoriAd,
            r.MekanAdi,
            r.Sehir,
            r.OrganizatorAdSoyad,
            r.SatisTipi,
            r.BaslangicTarihi,
            r.Durum,
            r.ToplamKontenjan,
            r.KalanKontenjan,
            r.SatilanBiletAdedi,
            r.IptalBiletAdedi,
            r.DolulukOraniYuzde,
            r.ToplamCiro,
            CAST(ISNULL(f.MinFiyat, 0.00) AS DECIMAL(10, 2)) AS MinFiyat,
            CAST(ISNULL(f.MaxFiyat, 0.00) AS DECIMAL(10, 2)) AS MaxFiyat,
            fav.EklenmeTarihi
        FROM dbo.Favoriler fav
        INNER JOIN dbo.vw_EtkinlikRaporu r ON r.EtkinlikID = fav.EtkinlikID
        LEFT JOIN FiyatOzet f              ON f.EtkinlikID = r.EtkinlikID
        WHERE fav.KullaniciID = ?
        ORDER BY fav.EklenmeTarihi DESC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (kullanici_id,))
        return _fetchall_dicts(cursor)


def toggle_favorite(kullanici_id: int, etkinlik_id: int) -> bool:

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT FavoriID FROM dbo.Favoriler WHERE KullaniciID = ? AND EtkinlikID = ?;",
                (kullanici_id, etkinlik_id),
            )
            existing = cursor.fetchone()
            if existing:
                cursor.execute(
                    "DELETE FROM dbo.Favoriler WHERE FavoriID = ?;",
                    (int(existing[0]),),
                )
                added = False
            else:
                cursor.execute(
                    "INSERT INTO dbo.Favoriler (KullaniciID, EtkinlikID) VALUES (?, ?);",
                    (kullanici_id, etkinlik_id),
                )
                added = True
            conn.commit()
            return added
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def get_ticket_owner_id(bilet_id: int) -> int | None:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT KullaniciID FROM dbo.Biletler WHERE BiletID = ?;", (bilet_id,))
        row = cursor.fetchone()
        return int(row[0]) if row else None


def transfer_ticket(
    bilet_id: int,
    alici_kullanici_id: int,
    transfer_notu: str | None = None,
) -> dict[str, Any]:

    not_clean = (transfer_notu or "").strip()[:200] or None
    sql = (
        "SET NOCOUNT ON; "
        "EXEC dbo.sp_BiletTransfer @BiletID=?, @AliciKullaniciID=?, @TransferNotu=?;"
    )
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(sql, (bilet_id, alici_kullanici_id, not_clean))
            while cursor.description is None:
                if not cursor.nextset():
                    break
            updated = _fetchone_dict(cursor)
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc

    if updated is None:
        raise DatabaseRuleError("Bilet transfer edildi ancak güncel bilet bilgisi okunamadı.")
    return updated


def get_last_transfer_map() -> dict[int, dict[str, Any]]:

    sql = """
        WITH Ranked AS (
            SELECT
                bt.BiletID,
                bt.TransferNotu,
                bt.TransferTarihi,
                g.AdSoyad AS GonderenAd,
                a.AdSoyad AS AliciAd,
                ROW_NUMBER() OVER (PARTITION BY bt.BiletID ORDER BY bt.TransferTarihi DESC, bt.TransferID DESC) AS rn
            FROM dbo.BiletTransferleri bt
            INNER JOIN dbo.Kullanicilar g ON g.KullaniciID = bt.GonderenKullaniciID
            INNER JOIN dbo.Kullanicilar a ON a.KullaniciID = bt.AliciKullaniciID
        )
        SELECT BiletID, GonderenAd, AliciAd, TransferNotu, TransferTarihi
        FROM Ranked
        WHERE rn = 1;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = _fetchall_dicts(cursor)

    return {int(r["BiletID"]): r for r in rows}


def get_ticket_campaign_map() -> dict[int, dict[str, Any]]:

    sql = """
        SELECT
            kk.BiletID,
            k.KampanyaKodu,
            k.IndirimYuzde,
            kk.IndirimTutari
        FROM dbo.KampanyaKullanimlari kk
        INNER JOIN dbo.Kampanyalar k ON k.KampanyaID = kk.KampanyaID;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        rows = _fetchall_dicts(cursor)

    return {int(r["BiletID"]): r for r in rows}
