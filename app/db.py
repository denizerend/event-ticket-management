from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterator

import pyodbc
from werkzeug.security import check_password_hash, generate_password_hash

log = logging.getLogger(__name__)

MAX_TICKETS_PER_ORDER = 10
DEFAULT_SERVER = r"localhost\SQLEXPRESS"
DEFAULT_DATABASE = "EtkinlikDB"
# Azure SQL'in saati her zaman UTC'dir; etkinlik saatleri ise Türkiye saatidir.
NOW_SQL = "CAST(SYSDATETIMEOFFSET() AT TIME ZONE 'Turkey Standard Time' AS DATETIME2)"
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
    "UX_BeklemeListesi_Bekleyen": "Zaten bekleme listesindesiniz!",
    "CK_BiletTransferleri_FarkliKisi": "Bilet aynı kullanıcıya transfer edilemez!",
}

# İşlem geçmişi tetikleyicilerinin "kim yaptı" bilgisi; her istekte main.py tarafından atanır.
current_actor: ContextVar[int | None] = ContextVar("current_actor", default=None)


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
    ]
    user = os.getenv("DB_USER")
    if user:
        # Uzak sunucu / hosting: SQL Server kimlik doğrulaması
        password = os.getenv("DB_PASSWORD", "").replace("}", "}}")
        parts += [f"UID={user}", f"PWD={{{password}}}"]
    else:
        parts.append("Trusted_Connection=yes")
    if server.lower().endswith(".database.windows.net"):
        parts.append("Encrypt=yes")
    elif "Driver 18" in driver:
        parts.append("TrustServerCertificate=yes")
    return ";".join(parts) + ";"

def get_connection() -> pyodbc.Connection:
    """DB_WAKE_SECONDS: ücretsiz Azure veritabanı boştayken uyur, ilk bağlantıda uyanması bu kadar beklenir."""

    deadline = time.monotonic() + float(os.getenv("DB_WAKE_SECONDS", "0"))
    while True:
        try:
            return pyodbc.connect(get_connection_string(), autocommit=False, timeout=5)
        except pyodbc.Error as exc:
            # 28000: kullanıcı adı veya şifre hatalı, beklemek işe yaramaz.
            if exc.args[0] == "28000" or time.monotonic() >= deadline:
                raise
            time.sleep(2)

@contextmanager
def db_session() -> Iterator[pyodbc.Connection]:

    conn = get_connection()
    try:
        # Bağlantı havuzdan gelebildiği için değer her seferinde (boşsa NULL olarak) yazılır.
        actor = current_actor.get()
        conn.cursor().execute(
            f"EXEC sys.sp_set_session_context N'KullaniciID', {'NULL' if actor is None else int(actor)};"
        )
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

    if not re.search(r"\(50\d{3}\)", raw_text):
        # THROW ile üretilmeyen ham SQL hatası: ayrıntıyı kullanıcıya değil loga yaz.
        log.error("Beklenmeyen SQL hatası: %s", raw_text)
        return "İşlem tamamlanamadı. Girdiğiniz bilgileri kontrol edip tekrar deneyin."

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

def get_events(only_active: bool = False, limit: int | None = None) -> list[dict[str, Any]]:

    sql = f"""
        WITH FiyatOzet AS (
            SELECT
                bb.EtkinlikID,
                MIN(bb.BirimFiyat) AS MinFiyat,
                MAX(bb.BirimFiyat) AS MaxFiyat
            FROM dbo.BiletBolumleri bb
            GROUP BY bb.EtkinlikID
        )
        SELECT {f"TOP ({int(limit)})" if limit else ""}
            r.EtkinlikID,
            r.EtkinlikAd,
            r.KategoriAd,
            r.MekanAdi,
            r.Sehir,
            r.OrganizatorAdSoyad,
            e.OrganizatorID,
            e.MekanID,
            e.GorselDosya,
            CAST(CASE WHEN se.EtkinlikID IS NULL THEN 0 ELSE 1 END AS BIT) AS SimulasyonMu,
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
        INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = r.EtkinlikID
        LEFT JOIN FiyatOzet f ON f.EtkinlikID = r.EtkinlikID
        LEFT JOIN dbo.SimulasyonEtkinlikleri se ON se.EtkinlikID = r.EtkinlikID
        WHERE (? = 0 OR (r.Durum = N'AKTIF' AND r.BaslangicTarihi > {NOW_SQL}))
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
            e.OrganizatorID,
            r.SatisTipi,
            r.BaslangicTarihi,
            e.BitisTarihi,
            e.OlusturmaTarihi,
            e.Aciklama,
            e.Sanatcilar,
            e.YasSiniri,
            e.KapiOnceDakika,
            e.GorselDosya,
            se.KaynakAd,
            se.KaynakMekan,
            se.KaynakSehir,
            fk.Yazar AS FotoYazar,
            fk.Lisans AS FotoLisans,
            fk.LisansUrl AS FotoLisansUrl,
            fk.KaynakUrl AS FotoKaynakUrl,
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
        LEFT JOIN dbo.SimulasyonEtkinlikleri se ON se.EtkinlikID = r.EtkinlikID
        LEFT JOIN dbo.FotografKaynaklari fk ON fk.GorselDosya = e.GorselDosya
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

def get_sections_by_event() -> dict[int, list[dict[str, Any]]]:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT BolumID, EtkinlikID, BolumAdi, KoltukluMu, BirimFiyat, ToplamKontenjan, KalanKontenjan
            FROM dbo.BiletBolumleri
            ORDER BY EtkinlikID, BolumID;
            """
        )
        rows = _fetchall_dicts(cursor)
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["EtkinlikID"]), []).append(row)
    return grouped

def get_section_seat_map(
    etkinlik_id: int, bolum_id: int | None = None, kullanici_id: int | None = None
) -> list[dict[str, Any]]:
    """Bölümün, bölüm verilmezse bütün salonun koltuklarını durumlarıyla döndürür: BOS, SATILDI, TUTULUYOR (başkası) veya SENDE (kullanıcının kendisi)."""

    sql = f"""
        SELECT
            bb.BolumID,
            k.KoltukID,
            k.BlokAd,
            k.SiraNo,
            k.KoltukNo,
            k.PlanSutun,
            CASE
                WHEN b.BiletID IS NOT NULL THEN N'SATILDI'
                WHEN t.TutmaID IS NULL THEN N'BOS'
                WHEN t.KullaniciID = ? AND t.BolumID = bb.BolumID THEN N'SENDE'
                ELSE N'TUTULUYOR'
            END AS Durum,
            CASE WHEN t.KullaniciID = ? AND t.BolumID = bb.BolumID THEN DATEDIFF(MILLISECOND, {NOW_SQL}, t.BitisTarihi) / 1000.0 END AS KalanSaniye
        FROM dbo.Etkinlikler e
        INNER JOIN dbo.BiletBolumleri bb
            ON bb.EtkinlikID = e.EtkinlikID
           AND (? IS NULL OR bb.BolumID = ?)
           AND bb.KoltukluMu = 1
        INNER JOIN dbo.Koltuklar k
            ON k.MekanID = e.MekanID
           -- LIKE burada her koltuk için ayrı arama yaptırıyor ve küçük sunucuda 20 saniye sürüyordu.
           AND (bb.BolumAdi = k.BlokAd OR LEFT(bb.BolumAdi, LEN(k.BlokAd) + 1) = k.BlokAd + N' ')
        LEFT JOIN dbo.Biletler b
            ON b.KoltukID = k.KoltukID
           AND b.EtkinlikID = ?
           AND b.Durum <> N'IPTAL'
        LEFT JOIN dbo.KoltukTutmalari t
            ON t.KoltukID = k.KoltukID
           AND t.EtkinlikID = e.EtkinlikID
           AND t.BitisTarihi > {NOW_SQL}
        WHERE e.EtkinlikID = ?
        ORDER BY k.BlokAd ASC, LEN(k.SiraNo) ASC, k.SiraNo ASC, k.KoltukNo ASC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (kullanici_id, kullanici_id, bolum_id, bolum_id, etkinlik_id, etkinlik_id))
        return _fetchall_dicts(cursor)


def hold_seat(etkinlik_id: int, bolum_id: int, koltuk_id: int, kullanici_id: int) -> int:
    """Koltuğu kullanıcıya ayırır, kalan süreyi saniye olarak döndürür."""

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SET NOCOUNT ON; EXEC dbo.sp_KoltukTut @EtkinlikID=?, @BolumID=?, @KoltukID=?, @KullaniciID=?;",
                (etkinlik_id, bolum_id, koltuk_id, kullanici_id),
            )
            kalan = int(cursor.fetchone()[0])
            conn.commit()
            return kalan
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def release_seats(kullanici_id: int, koltuk_id: int | None = None) -> None:
    """Kullanıcının tuttuğu tek koltuğu, koltuk verilmezse hepsini bırakır."""

    with db_session() as conn:
        conn.cursor().execute(
            "DELETE FROM dbo.KoltukTutmalari WHERE KullaniciID = ? AND (? IS NULL OR KoltukID = ?);",
            (kullanici_id, koltuk_id, koltuk_id),
        )
        conn.commit()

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
        WHERE (? = 0 OR r.RolAdi = N'MUSTERI') AND u.SimulasyonMu = 0
        ORDER BY u.KullaniciID ASC;
    """
    customer_flag = 1 if only_customers else 0
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (customer_flag,))
        return _fetchall_dicts(cursor)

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

_TICKET_COLUMNS = f"""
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
            b.KullanimTarihi,
            e.BaslangicTarihi,
            e.KapiOnceDakika,
            CAST(CASE WHEN e.BaslangicTarihi <= {NOW_SQL} THEN 1 ELSE 0 END AS BIT) AS BasladiMi,
            o.OdemeYontemi,
            o.OdemeDurumu
"""
_TICKET_TABLES = """
        FROM dbo.Biletler b
        INNER JOIN dbo.Etkinlikler e     ON e.EtkinlikID = b.EtkinlikID
        INNER JOIN dbo.Mekanlar m        ON m.MekanID = e.MekanID
        INNER JOIN dbo.BiletBolumleri bb ON bb.BolumID = b.BolumID
        INNER JOIN dbo.Kullanicilar u    ON u.KullaniciID = b.KullaniciID
        LEFT JOIN dbo.Koltuklar k        ON k.KoltukID = b.KoltukID
        LEFT JOIN dbo.Odemeler o         ON o.BiletID = b.BiletID
"""
_TICKET_MATCH = " WHERE CHARINDEX(?, CONCAT(u.AdSoyad, N'|', e.EtkinlikAd, N'|', m.MekanAdi, N'|', b.BiletKodu)) > 0"


def get_tickets(kullanici_id: int | None = None) -> list[dict[str, Any]]:

    with db_session() as conn:
        cursor = conn.cursor()
        where, args = (" WHERE b.KullaniciID = ?", (kullanici_id,)) if kullanici_id is not None else ("", ())
        cursor.execute(f"SELECT {_TICKET_COLUMNS} {_TICKET_TABLES} {where} ORDER BY b.BiletID DESC;", args)
        return _fetchall_dicts(cursor)


def search_tickets(ara: str = "", limit: int = 100) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Bütün müşterilerin son biletleri ile aramaya uyanların tamamının sayısı ve tutarı."""

    where, args = (_TICKET_MATCH, (ara,)) if ara else ("", ())
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            f"SELECT TOP ({int(limit)}) {_TICKET_COLUMNS} {_TICKET_TABLES} {where} ORDER BY b.BiletID DESC;", args
        )
        biletler = _fetchall_dicts(cursor)
        cursor.execute(
            f"""
            SELECT COUNT(*) AS Toplam,
                   ISNULL(SUM(CASE WHEN b.Durum = N'AKTIF' THEN 1 ELSE 0 END), 0) AS Aktif,
                   ISNULL(SUM(CASE WHEN b.Durum = N'IPTAL' THEN 1 ELSE 0 END), 0) AS Iptal,
                   ISNULL(SUM(CASE WHEN b.Durum = N'AKTIF' THEN b.SatisFiyati ELSE 0 END), 0) AS Tutar
            {_TICKET_TABLES} {where};
            """,
            args,
        )
        return biletler, _fetchone_dict(cursor) or {"Toplam": 0, "Aktif": 0, "Iptal": 0, "Tutar": 0}


def get_sample_tickets(durum: str, limit: int) -> list[dict[str, Any]]:
    """Bilet doğrulama sayfasındaki hazır örnekler: tarihi gelmemiş etkinliklerin son biletleri."""

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            f"""
            SELECT TOP ({int(limit)}) {_TICKET_COLUMNS} {_TICKET_TABLES}
            WHERE b.Durum = ? AND (b.Durum = N'IPTAL' OR e.BaslangicTarihi > {NOW_SQL}) AND u.SimulasyonMu = 0
            ORDER BY b.BiletID DESC;
            """,
            (durum,),
        )
        return _fetchall_dicts(cursor)


_OWNED_EVENTS = "EtkinlikID IN (SELECT EtkinlikID FROM dbo.Etkinlikler WHERE OrganizatorID = ?)"


def get_event_report(organizator_id: int | None = None) -> list[dict[str, Any]]:
    """organizator_id verilirse yalnızca o organizatörün etkinliklerini döndürür."""

    where, args = (f"WHERE {_OWNED_EVENTS}", (organizator_id,)) if organizator_id else ("", ())
    sql = f"SELECT * FROM dbo.vw_EtkinlikRaporu {where} ORDER BY ToplamCiro DESC, EtkinlikID ASC;"
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, args)
        return _fetchall_dicts(cursor)


def get_simulation_user_count() -> int:

    with db_session() as conn:
        return int(conn.cursor().execute("SELECT COUNT(*) FROM dbo.Kullanicilar WHERE SimulasyonMu = 1;").fetchone()[0])


def hash_password(password: str) -> str:

    return generate_password_hash(password)


# sql/02_seed_data.sql içindeki örnek şifrelerin SHA-256 başlangıçları. Dosya herkese açık olduğu için bu şifreler gizli sayılmaz.
SAMPLE_PASSWORD_DIGESTS = frozenset({
    "8c6976e5b541", "2cf24dba5fb0", "486ea46224d1", "9f86d081884c", "085f61772fba",
    "5e884898da28", "6b86b273ff34", "d4735e3a265e", "4e07408562be", "4b227777d4dd",
    "ef2d127de37b", "e7f6c011776e", "7902699be42c", "2c624232cdd2", "19581e27de7c",
})


def is_sample_password(password: str) -> bool:

    return hashlib.sha256(password.encode("utf-8")).hexdigest()[:12] in SAMPLE_PASSWORD_DIGESTS


def _check_new_password(password: str) -> None:

    if len(password) < 8:
        raise DatabaseRuleError("Şifre en az 8 karakter olmalıdır!")
    if is_sample_password(password):
        raise DatabaseRuleError("Bu şifre çok kolay tahmin edilir, başka bir şifre seçin!")


def _is_legacy_hash(stored: str) -> bool:

    return re.fullmatch(r"[0-9a-fA-F]{64}", stored) is not None


def verify_password(stored: str, password: str) -> bool:
    """Tuzlu werkzeug özetini veya örnek verideki eski SHA-256 özetini doğrular."""

    if not stored or not password:
        return False
    if _is_legacy_hash(stored):
        digest = hashlib.sha256(password.encode("utf-8")).hexdigest()
        return hmac.compare_digest(digest, stored.lower())
    return check_password_hash(stored, password)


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
    stored = str(user.pop("SifreHash", None) or "")
    if not verify_password(stored, password):
        return None
    if _is_legacy_hash(stored):
        with db_session() as conn:
            conn.cursor().execute(
                "UPDATE dbo.Kullanicilar SET SifreHash = ? WHERE KullaniciID = ?;",
                (hash_password(password), int(user["KullaniciID"])),
            )
            conn.commit()
    return user


def _clean_contact(ad_soyad: str, eposta: str, tel: str) -> tuple[str, str, str]:

    ad_soyad = ad_soyad.strip()
    eposta = eposta.strip().lower()
    tel = re.sub(r"[\s()-]", "", tel)
    if not ad_soyad or not eposta or not tel:
        raise DatabaseRuleError("Ad soyad, e-posta ve telefon alanları zorunludur!")
    if len(ad_soyad) > 50:
        raise DatabaseRuleError("Ad soyad en fazla 50 karakter olabilir!")
    if len(eposta) > 100 or not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)+", eposta):
        raise DatabaseRuleError("Geçerli bir e-posta adresi giriniz!")
    if not re.fullmatch(r"\+?\d{10,14}", tel):
        raise DatabaseRuleError("Geçerli bir telefon numarası giriniz! (örn: 05321234567)")
    return ad_soyad, eposta, tel


def register_customer(
    ad_soyad: str,
    eposta: str,
    tel: str,
    password: str,
    rol: str = "MUSTERI",
) -> dict[str, Any]:

    ad_soyad, eposta, tel = _clean_contact(ad_soyad, eposta, tel)
    _check_new_password(password)

    sifre_hash = hash_password(password)
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT RolID FROM dbo.Roller WHERE RolAdi = ?;", (rol,))
            rol_row = cursor.fetchone()
            if not rol_row:
                raise DatabaseRuleError(f"Sistemde {rol} rolü tanımlı değil!")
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


def save_admin(ad_soyad: str, eposta: str, tel: str, password: str) -> bool:
    """Yönetici hesabı açar ve True döner; e-posta zaten bir yöneticininse yalnızca şifresini yeniler."""

    _check_new_password(password)
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT u.KullaniciID, r.RolAdi
            FROM dbo.Kullanicilar u
            INNER JOIN dbo.Roller r ON r.RolID = u.RolID
            WHERE LOWER(u.Eposta) = LOWER(?);
            """,
            (eposta.strip(),),
        )
        row = cursor.fetchone()
        if row is not None:
            if row[1] != "ADMIN":
                raise DatabaseRuleError("Bu e-posta yönetici olmayan bir hesaba ait!")
            cursor.execute(
                "UPDATE dbo.Kullanicilar SET SifreHash = ? WHERE KullaniciID = ?;", (hash_password(password), int(row[0]))
            )
            conn.commit()
            return False
    # Telefon sütunu zorunlu ve benzersizdir; boş bırakılırsa gerçek olmadığı belli bir numara yazılır.
    register_customer(ad_soyad, eposta, tel.strip() or f"000{secrets.randbelow(10**8):08d}", password, rol="ADMIN")
    return True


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
            CASE WHEN {NOW_SQL} < k.BaslangicTarihi THEN 1 ELSE 0 END AS HenuzBaslamadi,
            CASE WHEN {NOW_SQL} > k.BitisTarihi     THEN 1 ELSE 0 END AS SuresiDoldu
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
    kullanici_id: int,
    secimler: list[tuple[int, int | None]],
    odeme_yontemi: str = "KREDI_KARTI",
    kampanya_kodu: str | None = None,
) -> list[dict[str, Any]]:
    """(bölüm, koltuk) çiftlerini tek işlemde satın alır. Koltuksuz bölümde koltuk None olur."""

    if not secimler:
        raise DatabaseRuleError("Satın alınacak en az 1 bilet seçilmelidir!")
    if len(secimler) > MAX_TICKETS_PER_ORDER:
        raise DatabaseRuleError(f"Tek işlemde en fazla {MAX_TICKETS_PER_ORDER} adet bilet satın alınabilir!")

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
                    adet=len(secimler),
                    lock=True,
                )

            # Bölümler hep aynı sırayla kilitlenir: aynı anda verilen iki sipariş birbirini kilitlemez.
            for bolum_id, koltuk_id in sorted(secimler, key=lambda s: s[0]):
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

    sql = f"""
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
            b.KullanimTarihi,
            e.OrganizatorID,
            CAST(CASE WHEN e.BitisTarihi < {NOW_SQL} THEN 1 ELSE 0 END AS BIT) AS EtkinlikBitti,
            CAST(CASE WHEN CAST(e.BaslangicTarihi AS DATE) = CAST({NOW_SQL} AS DATE) THEN 1 ELSE 0 END AS BIT) AS BugunMu,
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


def get_report_analytics(organizator_id: int | None = None) -> dict[str, list[dict[str, Any]]]:

    args = (organizator_id,) if organizator_id else ()
    kategori_where = f"WHERE {_OWNED_EVENTS}" if organizator_id else ""
    odeme_where = f"WHERE b.{_OWNED_EVENTS}" if organizator_id else ""
    kategori_sql = f"""
        SELECT
            KategoriAd,
            COUNT(*) AS EtkinlikSayisi,
            ISNULL(SUM(SatilanBiletAdedi), 0) AS SatilanBilet,
            ISNULL(SUM(ToplamKontenjan), 0) AS ToplamKontenjan,
            CAST(ISNULL(SUM(ToplamCiro), 0.00) AS DECIMAL(12, 2)) AS ToplamCiro
        FROM dbo.vw_EtkinlikRaporu
        {kategori_where}
        GROUP BY KategoriAd
        ORDER BY ToplamCiro DESC, EtkinlikSayisi DESC;
    """
    odeme_sql = f"""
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
        {odeme_where}
        GROUP BY o.OdemeYontemi
        ORDER BY NetTutar DESC;
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(kategori_sql, args)
        kategoriler = _fetchall_dicts(cursor)
        cursor.execute(odeme_sql, args)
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


def _matching_blocks(cursor: pyodbc.Cursor, mekan_id: int, bolum_adi: str) -> dict[str, int]:

    cursor.execute(
        """
        SELECT k.BlokAd, COUNT(*)
        FROM dbo.Koltuklar k
        WHERE k.MekanID = ?
          AND (? = k.BlokAd OR ? LIKE k.BlokAd + N' %')
        GROUP BY k.BlokAd;
        """,
        (mekan_id, bolum_adi, bolum_adi),
    )
    return {str(row[0]): int(row[1]) for row in cursor.fetchall()}


def _check_seated_section(
    cursor: pyodbc.Cursor, mekan_id: int, bolum_adi: str, toplam_kontenjan: int
) -> set[str]:

    bloklar = _matching_blocks(cursor, mekan_id, bolum_adi)
    if not bloklar:
        raise DatabaseRuleError(
            f"Numaralı '{bolum_adi}' bölümü seçilen mekandaki hiçbir fiziksel koltuk bloğuyla eşleşmiyor! "
            f"Bölüm adını mekandaki blok adıyla başlatın veya kontenjanlı (ayakta) seçin."
        )
    koltuk_sayisi = sum(bloklar.values())
    if toplam_kontenjan > koltuk_sayisi:
        raise DatabaseRuleError(
            f"'{bolum_adi}' için girilen kontenjan ({toplam_kontenjan}), "
            f"bloğun fiziksel koltuk sayısından ({koltuk_sayisi}) fazla olamaz!"
        )
    return set(bloklar)


def _blok_cakisma_mesaji(bolum_adi: str) -> str:

    return f"'{bolum_adi}' bölümünün koltuk bloğu bu etkinlikte başka bir bölüm tarafından kullanılıyor!"


def _check_venue_capacity(cursor: pyodbc.Cursor, mekan_id: int, toplam: int) -> None:

    cursor.execute("SELECT Kapasite FROM dbo.Mekanlar WHERE MekanID = ?;", (mekan_id,))
    row = cursor.fetchone()
    if row is None:
        raise DatabaseRuleError("Mekan bulunamadı!")
    if toplam > int(row[0]):
        raise DatabaseRuleError(f"Toplam kontenjan ({toplam}) mekan kapasitesini ({int(row[0])}) aşamaz!")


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
    if baslangic_tarihi <= datetime.now():
        raise DatabaseRuleError("Etkinlik başlangıç tarihi ileri bir tarih olmalıdır!")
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
            kullanilan_bloklar: set[str] = set()
            toplam = 0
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
                    bloklar = _check_seated_section(cursor, mekan_id, bolum_adi, toplam_kontenjan)
                    if bloklar & kullanilan_bloklar:
                        raise DatabaseRuleError(_blok_cakisma_mesaji(bolum_adi))
                    kullanilan_bloklar |= bloklar
                toplam += toplam_kontenjan

            _check_venue_capacity(cursor, mekan_id, toplam)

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
                "SELECT MekanID, SatisTipi, Durum, BitisTarihi FROM dbo.Etkinlikler WITH (UPDLOCK) WHERE EtkinlikID = ?;",
                (etkinlik_id,),
            )
            ev = _fetchone_dict(cursor)
            if not ev:
                raise DatabaseRuleError("Etkinlik bulunamadı!")
            if ev["Durum"] != "AKTIF" or ev["BitisTarihi"] < datetime.now():
                raise DatabaseRuleError("Yalnızca aktif ve sona ermemiş etkinliklere bölüm eklenebilir!")

            mekan_id = int(ev["MekanID"])
            cursor.execute(
                "SELECT BolumAdi, KoltukluMu, ToplamKontenjan FROM dbo.BiletBolumleri WHERE EtkinlikID = ?;",
                (etkinlik_id,),
            )
            mevcut = _fetchall_dicts(cursor)
            if koltuklu_mu:
                bloklar = _check_seated_section(cursor, mekan_id, bolum_adi, toplam_kontenjan)
                for sec in mevcut:
                    if sec["KoltukluMu"] and bloklar & _matching_blocks(cursor, mekan_id, sec["BolumAdi"]).keys():
                        raise DatabaseRuleError(_blok_cakisma_mesaji(bolum_adi))
            _check_venue_capacity(
                cursor, mekan_id, toplam_kontenjan + sum(int(sec["ToplamKontenjan"]) for sec in mevcut)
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


def update_event_status(etkinlik_id: int, yeni_durum: str) -> int:
    """Durumu günceller; iptalde iade edilen bilet sayısını döndürür."""

    yeni_durum = yeni_durum.strip().upper()
    if yeni_durum not in ("AKTIF", "IPTAL", "BITTI"):
        raise DatabaseRuleError("Geçersiz etkinlik durumu! (AKTIF, IPTAL veya BITTI olmalıdır)")

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            iade = 0
            if yeni_durum == "IPTAL":
                cursor.execute("SET NOCOUNT ON; EXEC dbo.sp_EtkinlikIptal @EtkinlikID=?;", (etkinlik_id,))
                while cursor.description is None:
                    if not cursor.nextset():
                        break
                row = _fetchone_dict(cursor)
                iade = int(row["IadeEdilenBilet"]) if row else 0
            else:
                cursor.execute(
                    f"""
                    UPDATE dbo.Etkinlikler
                    SET Durum = ?
                    WHERE EtkinlikID = ?
                      AND (? <> N'AKTIF' OR BitisTarihi > {NOW_SQL});
                    """,
                    (yeni_durum, etkinlik_id, yeni_durum),
                )
                if cursor.rowcount == 0:
                    raise DatabaseRuleError("Etkinlik bulunamadı veya tarihi geçtiği için yeniden aktifleştirilemez!")
            conn.commit()
            return iade
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def get_event_owner_id(etkinlik_id: int) -> int | None:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT OrganizatorID FROM dbo.Etkinlikler WHERE EtkinlikID = ?;", (etkinlik_id,))
        row = cursor.fetchone()
        return int(row[0]) if row else None


def get_campaign_event_id(kampanya_id: int) -> int | None:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT EtkinlikID FROM dbo.Kampanyalar WHERE KampanyaID = ?;", (kampanya_id,))
        row = cursor.fetchone()
        return int(row[0]) if row and row[0] is not None else None


def get_review_owner_id(yorum_id: int) -> int | None:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT KullaniciID FROM dbo.EtkinlikYorumlari WHERE YorumID = ?;", (yorum_id,))
        row = cursor.fetchone()
        return int(row[0]) if row else None


def get_user_by_email(eposta: str) -> dict[str, Any] | None:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT KullaniciID, AdSoyad FROM dbo.Kullanicilar WHERE LOWER(Eposta) = LOWER(?);",
            (eposta.strip(),),
        )
        return _fetchone_dict(cursor)


def use_ticket(bilet_id: int) -> None:
    """Kapı girişini kaydeder (bilet tek kullanımlıktır)."""

    with db_session() as conn:
        try:
            conn.cursor().execute("SET NOCOUNT ON; EXEC dbo.sp_BiletKullan @BiletID=?;", (bilet_id,))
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
                    f"""
                    UPDATE dbo.EtkinlikYorumlari
                    SET Puan = ?, YorumMetni = ?, OlusturmaTarihi = {NOW_SQL}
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
            (k.KullanimLimiti - k.KullanimSayisi) AS KalanKullanim,
            k.AktifMi,
            CASE
                WHEN k.AktifMi = 0 THEN N'PASIF'
                WHEN {NOW_SQL} > k.BitisTarihi THEN N'SURESI_DOLDU'
                WHEN {NOW_SQL} < k.BaslangicTarihi THEN N'YAKLASAN'
                WHEN k.KullanimSayisi >= k.KullanimLimiti THEN N'LIMIT_DOLDU'
                ELSE N'AKTIF'
            END AS KampanyaDurum
        FROM dbo.Kampanyalar k
        LEFT JOIN dbo.Etkinlikler e ON e.EtkinlikID = k.EtkinlikID
        WHERE (? IS NULL OR k.EtkinlikID IS NULL OR k.EtkinlikID = ?)
        ORDER BY
            CASE
                WHEN k.AktifMi = 1
                 AND {NOW_SQL} BETWEEN k.BaslangicTarihi AND k.BitisTarihi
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
    if not re.fullmatch(r"[A-Z0-9_-]+", kod):
        raise DatabaseRuleError("Kampanya kodu yalnızca İngilizce harf, rakam, tire ve alt çizgi içerebilir!")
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
            if not row:
                raise DatabaseRuleError("Kampanya bulunamadı!")
            conn.commit()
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
            (SELECT e.GorselDosya FROM dbo.Etkinlikler e WHERE e.EtkinlikID = r.EtkinlikID) AS GorselDosya,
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


def toggle_follow(kullanici_id: int, organizator_id: int) -> bool:
    """Organizatörü takip eder veya takibi bırakır; takipteyse True döndürür."""

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM dbo.OrganizatorTakip WHERE KullaniciID = ? AND OrganizatorID = ?;", (kullanici_id, organizator_id)
            )
            takipte = cursor.rowcount == 0
            if takipte:
                if kullanici_id == organizator_id:
                    raise DatabaseRuleError("Kendinizi takip edemezsiniz!")
                cursor.execute("SELECT 1 FROM dbo.Etkinlikler WHERE OrganizatorID = ?;", (organizator_id,))
                if cursor.fetchone() is None:
                    raise DatabaseRuleError("Organizatör bulunamadı!")
                cursor.execute(
                    "INSERT INTO dbo.OrganizatorTakip (KullaniciID, OrganizatorID) VALUES (?, ?);", (kullanici_id, organizator_id)
                )
            conn.commit()
            return takipte
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def get_follower_count(organizator_id: int) -> int:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM dbo.OrganizatorTakip WHERE OrganizatorID = ?;", (organizator_id,))
        return int(cursor.fetchone()[0])


def get_followed_organizers(kullanici_id: int) -> list[dict[str, Any]]:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            f"""
            SELECT t.OrganizatorID, u.AdSoyad,
                   (SELECT COUNT(*) FROM dbo.Etkinlikler e
                    WHERE e.OrganizatorID = t.OrganizatorID AND e.Durum = N'AKTIF' AND e.BaslangicTarihi > {NOW_SQL}) AS YaklasanEtkinlik
            FROM dbo.OrganizatorTakip t
            INNER JOIN dbo.Kullanicilar u ON u.KullaniciID = t.OrganizatorID
            WHERE t.KullaniciID = ?
            ORDER BY u.AdSoyad;
            """,
            (kullanici_id,),
        )
        return _fetchall_dicts(cursor)


def get_hall_history(mekan_id: int, tur: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Salonun geçmiş gösterimlerinin özeti ve aylara göre dökümü (yüzde olarak)."""

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT DISTINCT COUNT(*) OVER () AS Adet,
                   SUM(CASE WHEN Doluluk < 0.7 THEN 1 ELSE 0 END) OVER () AS Bos,
                   CAST(ROUND(100 * PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY Doluluk) OVER (), 0) AS INT) AS Alt,
                   CAST(ROUND(100 * PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY Doluluk) OVER (), 0) AS INT) AS Ust
            FROM dbo.vw_GecmisDoluluk
            WHERE MekanID = ? AND Tur = ?;
            """,
            (mekan_id, tur),
        )
        ozet = _fetchone_dict(cursor) or {"Adet": 0, "Bos": 0, "Alt": 0, "Ust": 0}
        cursor.execute(
            """
            SELECT MONTH(Tarih) AS Ay, COUNT(*) AS Adet, SUM(CASE WHEN Doluluk < 0.7 THEN 1 ELSE 0 END) AS Bos,
                   CAST(ROUND(100 * AVG(Doluluk), 0) AS INT) AS Ortalama
            FROM dbo.vw_GecmisDoluluk
            WHERE MekanID = ? AND Tur = ?
            GROUP BY MONTH(Tarih)
            ORDER BY (MONTH(Tarih) + 3) % 12;   -- sezon eylülde başlar
            """,
            (mekan_id, tur),
        )
        return ozet, _fetchall_dicts(cursor)


def get_hall_slots(mekan_id: int, tur: str) -> list[dict[str, Any]]:
    """Salonun en az 10 kez kullandığı gün ve saatler. Gun: 0 = pazartesi, Dakika: gece yarısından beri."""

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT z.Gun, z.Dakika, COUNT(*) AS Adet
            FROM dbo.vw_GecmisDoluluk d
            CROSS APPLY (SELECT DATEDIFF(DAY, 0, d.Tarih) % 7 AS Gun,
                                DATEDIFF(MINUTE, CAST(d.Tarih AS DATE), d.Tarih) AS Dakika) z
            WHERE d.MekanID = ? AND d.Tur = ?
            GROUP BY z.Gun, z.Dakika
            HAVING COUNT(*) >= 10
            ORDER BY z.Gun, z.Dakika;
            """,
            (mekan_id, tur),
        )
        return _fetchall_dicts(cursor)


def get_photo_credits() -> list[dict[str, Any]]:
    """Kullanımdaki arşiv fotoğrafları, çekenleri ve lisansları."""

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT e.EtkinlikID, e.EtkinlikAd, e.GorselDosya, f.Yazar, f.Lisans, f.LisansUrl, f.KaynakUrl
            FROM dbo.FotografKaynaklari f
            INNER JOIN dbo.Etkinlikler e ON e.GorselDosya = f.GorselDosya
            ORDER BY e.EtkinlikAd;
            """
        )
        return _fetchall_dicts(cursor)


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


def get_sales_by_date(baslangic: datetime, aylik: bool, organizator_id: int | None = None) -> dict[Any, dict[str, Any]]:
    """Aktif biletlerin satışını güne veya aya göre toplar; anahtar dönemin ilk günüdür."""

    donem = (
        "DATEFROMPARTS(YEAR(b.SatisTarihi), MONTH(b.SatisTarihi), 1)" if aylik else "CAST(b.SatisTarihi AS DATE)"
    )
    where = f"AND b.{_OWNED_EVENTS}" if organizator_id else ""
    sql = f"""
        SELECT {donem} AS Donem, COUNT(*) AS Adet, SUM(b.SatisFiyati) AS Ciro
        FROM dbo.Biletler b
        WHERE b.Durum = N'AKTIF' AND b.SatisTarihi >= ? {where}
        GROUP BY {donem};
    """
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql, (baslangic, organizator_id) if organizator_id else (baslangic,))
        return {row["Donem"]: row for row in _fetchall_dicts(cursor)}


# ---------- Profil ----------


def update_profile(kullanici_id: int, ad_soyad: str, eposta: str, tel: str) -> None:

    ad_soyad, eposta, tel = _clean_contact(ad_soyad, eposta, tel)
    with db_session() as conn:
        try:
            conn.cursor().execute(
                "UPDATE dbo.Kullanicilar SET AdSoyad = ?, Eposta = ?, Tel = ? WHERE KullaniciID = ?;",
                (ad_soyad, eposta, tel, kullanici_id),
            )
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def change_password(kullanici_id: int, mevcut: str, yeni: str) -> None:

    _check_new_password(yeni)
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT SifreHash FROM dbo.Kullanicilar WHERE KullaniciID = ?;", (kullanici_id,))
        row = cursor.fetchone()
        if row is None or not verify_password(str(row[0]), mevcut):
            raise DatabaseRuleError("Mevcut şifre hatalı!")
        if mevcut == yeni:
            raise DatabaseRuleError("Yeni şifre mevcut şifreden farklı olmalıdır!")
        cursor.execute(
            "UPDATE dbo.Kullanicilar SET SifreHash = ? WHERE KullaniciID = ?;", (hash_password(yeni), kullanici_id)
        )
        conn.commit()


# ---------- Etkinlik düzenleme ----------


def get_event_for_edit(etkinlik_id: int) -> dict[str, Any] | None:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT e.*, m.MekanAdi, m.Sehir, m.Kapasite
            FROM dbo.Etkinlikler e
            INNER JOIN dbo.Mekanlar m ON m.MekanID = e.MekanID
            WHERE e.EtkinlikID = ?;
            """,
            (etkinlik_id,),
        )
        return _fetchone_dict(cursor)


def _lock_editable_event(cursor: pyodbc.Cursor, etkinlik_id: int) -> dict[str, Any]:

    cursor.execute(
        "SELECT MekanID, Durum, BaslangicTarihi, GorselDosya FROM dbo.Etkinlikler WITH (UPDLOCK) WHERE EtkinlikID = ?;",
        (etkinlik_id,),
    )
    event = _fetchone_dict(cursor)
    if event is None:
        raise DatabaseRuleError("Etkinlik bulunamadı!")
    if event["Durum"] != "AKTIF" or event["BaslangicTarihi"] <= datetime.now():
        raise DatabaseRuleError("Yalnızca aktif ve henüz başlamamış etkinlikler düzenlenebilir!")
    return event


def _clean_content(icerik: dict[str, Any]) -> tuple[str | None, str | None, int | None, int | None]:
    """Tanıtım alanlarını doğrular. Boş bırakılan alan NULL olur."""

    # Tarayıcı satır sonunu CRLF gönderir ama uzunluğu tek karakter sayar.
    aciklama = str(icerik.get("aciklama") or "").replace("\r\n", "\n").strip()
    sanatcilar = " ".join(str(icerik.get("sanatcilar") or "").split())
    yas, kapi = icerik.get("yas_siniri"), icerik.get("kapi_once_dakika")
    if len(aciklama) > 2000:
        raise DatabaseRuleError("Açıklama en fazla 2000 karakter olabilir!")
    if len(sanatcilar) > 200:
        raise DatabaseRuleError("Sanatçı alanı en fazla 200 karakter olabilir!")
    if yas is not None and not 0 <= yas <= 18:
        raise DatabaseRuleError("Yaş sınırı 0–18 arasında olmalıdır!")
    if kapi is not None and not 0 <= kapi <= 600:
        raise DatabaseRuleError("Kapı açılışı başlangıçtan en fazla 10 saat önce olabilir!")
    return aciklama or None, sanatcilar or None, yas, kapi


def update_event(
    etkinlik_id: int,
    etkinlik_ad: str,
    kategori_id: int,
    baslangic_tarihi: datetime,
    bitis_tarihi: datetime,
    icerik: dict[str, Any],
    gorsel: str | None = None,
    gorseli_kaldir: bool = False,
) -> str | None:
    """Etkinliği günceller. Artık kullanılmayan eski görselin dosya adını döndürür."""

    etkinlik_ad = etkinlik_ad.strip()
    if not 1 <= len(etkinlik_ad) <= 50:
        raise DatabaseRuleError("Etkinlik adı 1–50 karakter olmalıdır!")
    if baslangic_tarihi <= datetime.now():
        raise DatabaseRuleError("Etkinlik başlangıç tarihi ileri bir tarih olmalıdır!")
    if bitis_tarihi <= baslangic_tarihi:
        raise DatabaseRuleError("Etkinlik bitiş tarihi başlangıç tarihinden sonra olmalıdır!")
    alanlar = _clean_content(icerik)
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            eski_gorsel = _lock_editable_event(cursor, etkinlik_id)["GorselDosya"]
            yeni_gorsel = gorsel or (None if gorseli_kaldir else eski_gorsel)
            cursor.execute(
                """
                UPDATE dbo.Etkinlikler
                SET EtkinlikAd = ?, KategoriID = ?, BaslangicTarihi = ?, BitisTarihi = ?,
                    Aciklama = ?, Sanatcilar = ?, YasSiniri = ?, KapiOnceDakika = ?, GorselDosya = ?
                WHERE EtkinlikID = ?;
                """,
                (etkinlik_ad, kategori_id, baslangic_tarihi, bitis_tarihi, *alanlar, yeni_gorsel, etkinlik_id),
            )
            conn.commit()
            return eski_gorsel if eski_gorsel != yeni_gorsel else None
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def update_section(
    etkinlik_id: int, bolum_id: int, bolum_adi: str, birim_fiyat: Decimal, toplam_kontenjan: int
) -> None:
    """Satılmış biletlerin fiyatı değişmez; kontenjan satılan sayının altına inemez."""

    bolum_adi = bolum_adi.strip()
    if not 1 <= len(bolum_adi) <= 60:
        raise DatabaseRuleError("Bölüm adı 1–60 karakter olmalıdır!")
    if not birim_fiyat.is_finite() or not 0 <= birim_fiyat < Decimal("100000000"):
        raise DatabaseRuleError("Birim fiyat geçersiz!")
    if toplam_kontenjan <= 0:
        raise DatabaseRuleError("Toplam kontenjan 0'dan büyük olmalıdır!")
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            mekan_id = int(_lock_editable_event(cursor, etkinlik_id)["MekanID"])
            cursor.execute(
                "SELECT * FROM dbo.BiletBolumleri WITH (UPDLOCK) WHERE EtkinlikID = ?;", (etkinlik_id,)
            )
            bolumler = _fetchall_dicts(cursor)
            bolum = next((b for b in bolumler if b["BolumID"] == bolum_id), None)
            if bolum is None:
                raise DatabaseRuleError("Bölüm bu etkinliğe ait değil!")
            satilan = int(bolum["ToplamKontenjan"]) - int(bolum["KalanKontenjan"])
            if toplam_kontenjan < satilan:
                raise DatabaseRuleError(f"Bu bölümde {satilan} bilet satıldı; kontenjan bunun altına inemez!")
            digerleri = [b for b in bolumler if b["BolumID"] != bolum_id]
            if bolum["KoltukluMu"]:
                bloklar = _check_seated_section(cursor, mekan_id, bolum_adi, toplam_kontenjan)
                if satilan and bloklar != set(_matching_blocks(cursor, mekan_id, bolum["BolumAdi"])):
                    raise DatabaseRuleError("Satılmış koltuk olduğu için bölüm başka bir bloğa taşınamaz!")
                for diger in digerleri:
                    if diger["KoltukluMu"] and bloklar & _matching_blocks(cursor, mekan_id, diger["BolumAdi"]).keys():
                        raise DatabaseRuleError(_blok_cakisma_mesaji(bolum_adi))
            _check_venue_capacity(
                cursor, mekan_id, toplam_kontenjan + sum(int(b["ToplamKontenjan"]) for b in digerleri)
            )
            cursor.execute(
                """
                UPDATE dbo.BiletBolumleri
                SET BolumAdi = ?, BirimFiyat = ?, ToplamKontenjan = ?, KalanKontenjan = ?
                WHERE BolumID = ?;
                """,
                (bolum_adi, birim_fiyat, toplam_kontenjan, toplam_kontenjan - satilan, bolum_id),
            )
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


# ---------- Bekleme listesi ve bildirimler ----------


def join_waitlist(etkinlik_id: int, kullanici_id: int) -> int:
    """Kişiyi listeye ekler ve sıra numarasını döndürür."""

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SET NOCOUNT ON; EXEC dbo.sp_BeklemeListesineKatil @EtkinlikID=?, @KullaniciID=?;",
                (etkinlik_id, kullanici_id),
            )
            while cursor.description is None:
                if not cursor.nextset():
                    break
            row = cursor.fetchone()
            conn.commit()
            return int(row[0])
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def leave_waitlist(etkinlik_id: int, kullanici_id: int) -> bool:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE dbo.BeklemeListesi SET Durum = N'AYRILDI'
            WHERE EtkinlikID = ? AND KullaniciID = ? AND Durum = N'BEKLIYOR';
            """,
            (etkinlik_id, kullanici_id),
        )
        changed = cursor.rowcount > 0
        conn.commit()
        return changed


def get_waitlist_status(etkinlik_id: int, kullanici_id: int | None) -> dict[str, int]:
    """Bekleyen kişi sayısı ve kullanıcının sırası (listede değilse 0)."""

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT KullaniciID FROM dbo.BeklemeListesi
            WHERE EtkinlikID = ? AND Durum = N'BEKLIYOR' ORDER BY BeklemeID;
            """,
            (etkinlik_id,),
        )
        ids = [int(row[0]) for row in cursor.fetchall()]
    return {"bekleyen": len(ids), "sira": ids.index(kullanici_id) + 1 if kullanici_id in ids else 0}


def get_waitlist_counts() -> dict[int, int]:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT EtkinlikID, COUNT(*) FROM dbo.BeklemeListesi WHERE Durum = N'BEKLIYOR' GROUP BY EtkinlikID;"
        )
        return {int(row[0]): int(row[1]) for row in cursor.fetchall()}


def get_unread_count(kullanici_id: int) -> int:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM dbo.Bildirimler WHERE KullaniciID = ? AND OkunduMu = 0;", (kullanici_id,)
        )
        return int(cursor.fetchone()[0])


def get_notifications(kullanici_id: int) -> list[dict[str, Any]]:

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT TOP 50 * FROM dbo.Bildirimler WHERE KullaniciID = ? ORDER BY BildirimID DESC;", (kullanici_id,)
        )
        return _fetchall_dicts(cursor)


def mark_notifications_read(kullanici_id: int) -> None:

    with db_session() as conn:
        conn.cursor().execute(
            "UPDATE dbo.Bildirimler SET OkunduMu = 1 WHERE KullaniciID = ? AND OkunduMu = 0;", (kullanici_id,)
        )
        conn.commit()


# ---------- Yönetici ekranları ----------


def create_venue(mekan_adi: str, sehir: str, adres: str, kapasite: int) -> int:

    mekan_adi, sehir, adres = mekan_adi.strip(), sehir.strip(), adres.strip()
    if not 1 <= len(mekan_adi) <= 50 or not 1 <= len(sehir) <= 20 or not 1 <= len(adres) <= 200:
        raise DatabaseRuleError("Mekan adı (en fazla 50), şehir (20) ve adres (200 karakter) zorunludur!")
    if not 1 <= kapasite <= 200000:
        raise DatabaseRuleError("Kapasite 1–200.000 arasında olmalıdır!")
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM dbo.Mekanlar WITH (UPDLOCK, HOLDLOCK) WHERE MekanAdi = ?;", (mekan_adi,))
            if cursor.fetchone():
                raise DatabaseRuleError("Bu adda bir mekan zaten kayıtlı!")
            cursor.execute(
                """
                INSERT INTO dbo.Mekanlar (MekanAdi, Sehir, Adres, Kapasite)
                OUTPUT inserted.MekanID VALUES (?, ?, ?, ?);
                """,
                (mekan_adi, sehir, adres, kapasite),
            )
            mekan_id = int(cursor.fetchone()[0])
            conn.commit()
            return mekan_id
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def add_seat_block(mekan_id: int, blok_ad: str, sira_sayisi: int, koltuk_sayisi: int) -> int:
    """Mekana sıra x koltuk düzeninde yeni blok ekler, eklenen koltuk sayısını döndürür."""

    blok_ad = " ".join(blok_ad.split())
    if not re.fullmatch(r"[\w .-]{1,40}", blok_ad):
        raise DatabaseRuleError("Blok adı yalnızca harf, rakam, boşluk, nokta ve tire içerebilir (en fazla 40)!")
    if not 1 <= sira_sayisi <= 50 or not 1 <= koltuk_sayisi <= 50:
        raise DatabaseRuleError("Sıra ve koltuk sayısı 1–50 arasında olmalıdır!")
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT Kapasite FROM dbo.Mekanlar WITH (UPDLOCK) WHERE MekanID = ?;", (mekan_id,))
            row = cursor.fetchone()
            if row is None:
                raise DatabaseRuleError("Mekan bulunamadı!")
            # Bölümler bloklarla ad başlangıcından eşleştiği için iç içe geçen adlar karışıklık yaratır.
            cursor.execute(
                """
                SELECT TOP 1 BlokAd FROM dbo.Koltuklar
                WHERE MekanID = ? AND (BlokAd = ? OR BlokAd LIKE ? OR ? LIKE BlokAd + N' %');
                """,
                (mekan_id, blok_ad, blok_ad.replace("_", "[_]") + " %", blok_ad),
            )
            cakisan = cursor.fetchone()
            if cakisan:
                raise DatabaseRuleError(f"'{blok_ad}' adı mevcut '{cakisan[0]}' bloğuyla karışıyor, farklı bir ad seçin!")
            cursor.execute("SELECT COUNT(*) FROM dbo.Koltuklar WHERE MekanID = ?;", (mekan_id,))
            yeni = sira_sayisi * koltuk_sayisi
            if int(cursor.fetchone()[0]) + yeni > int(row[0]):
                raise DatabaseRuleError(f"Toplam koltuk sayısı mekan kapasitesini ({int(row[0])}) aşamaz!")
            cursor.execute(
                """
                WITH Sayilar AS (
                    SELECT TOP (50) CAST(ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS INT) AS n
                    FROM sys.all_objects
                )
                INSERT INTO dbo.Koltuklar (MekanID, BlokAd, SiraNo, KoltukNo)
                SELECT ?, ?, CAST(s.n AS NVARCHAR(10)), k.n
                FROM Sayilar s CROSS JOIN Sayilar k
                WHERE s.n <= ? AND k.n <= ?;
                """,
                (mekan_id, blok_ad, sira_sayisi, koltuk_sayisi),
            )
            conn.commit()
            return yeni
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


def change_user_role(kullanici_id: int, yeni_rol: str) -> None:

    with db_session() as conn:
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT RolID FROM dbo.Roller WHERE RolAdi = ?;", (yeni_rol,))
            rol = cursor.fetchone()
            if rol is None:
                raise DatabaseRuleError("Geçersiz rol!")
            if yeni_rol == "MUSTERI":
                cursor.execute(
                    f"""
                    SELECT COUNT(*) FROM dbo.Etkinlikler
                    WHERE OrganizatorID = ? AND Durum = N'AKTIF' AND BitisTarihi > {NOW_SQL};
                    """,
                    (kullanici_id,),
                )
                adet = int(cursor.fetchone()[0])
                if adet:
                    raise DatabaseRuleError(f"Bu kişinin {adet} aktif etkinliği var; müşteri rolüne alınamaz!")
            cursor.execute(
                "UPDATE dbo.Kullanicilar SET RolID = ? WHERE KullaniciID = ?;", (int(rol[0]), kullanici_id)
            )
            if cursor.rowcount == 0:
                raise DatabaseRuleError("Kullanıcı bulunamadı!")
            conn.commit()
        except pyodbc.Error as exc:
            conn.rollback()
            raise DatabaseRuleError(parse_sql_error(exc)) from exc


AUDIT_PAGE_SIZE = 50


def get_audit_log(tablo: str = "", sayfa: int = 1) -> tuple[list[dict[str, Any]], int]:
    """İşlem geçmişinin istenen sayfasını ve toplam kayıt sayısını döndürür."""

    where, args = ("WHERE g.TabloAdi = ?", [tablo]) if tablo else ("", [])
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(f"SELECT COUNT(*) FROM dbo.IslemGecmisi g {where};", args)
        toplam = int(cursor.fetchone()[0])
        cursor.execute(
            f"""
            SELECT g.*, u.AdSoyad AS Yapan,
                   COALESCE(e.EtkinlikAd, be.EtkinlikAd + N' / ' + bb.BolumAdi, te.EtkinlikAd, k.AdSoyad) AS KayitAdi
            FROM dbo.IslemGecmisi g
            LEFT JOIN dbo.Kullanicilar u    ON u.KullaniciID = g.YapanKullaniciID
            LEFT JOIN dbo.Etkinlikler e     ON g.TabloAdi = N'Etkinlikler' AND e.EtkinlikID = g.KayitID
            LEFT JOIN dbo.BiletBolumleri bb ON g.TabloAdi = N'BiletBolumleri' AND bb.BolumID = g.KayitID
            LEFT JOIN dbo.Etkinlikler be    ON be.EtkinlikID = bb.EtkinlikID
            LEFT JOIN dbo.Biletler b        ON g.TabloAdi = N'Biletler' AND b.BiletID = g.KayitID
            LEFT JOIN dbo.Etkinlikler te    ON te.EtkinlikID = b.EtkinlikID
            LEFT JOIN dbo.Kullanicilar k    ON g.TabloAdi = N'Kullanicilar' AND k.KullaniciID = g.KayitID
            {where}
            ORDER BY g.IslemID DESC
            OFFSET ? ROWS FETCH NEXT ? ROWS ONLY;
            """,
            [*args, (sayfa - 1) * AUDIT_PAGE_SIZE, AUDIT_PAGE_SIZE],
        )
        return _fetchall_dicts(cursor), toplam
