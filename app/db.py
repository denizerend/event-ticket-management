"""MS SQL Server (pyodbc) veri erişim katmanı — EtkinlikBiletDB."""

from __future__ import annotations

import os
import re
import uuid
from contextlib import contextmanager
from decimal import Decimal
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
}


class DatabaseRuleError(Exception):
    """SQL Server iş kuralı (THROW / CHECK / UNIQUE) ihlallerini temsil eden kullanıcı dostu hata."""


def resolve_odbc_driver() -> str:
    """Kurulu SQL Server ODBC sürücüsünü tespit eder (ODBC Driver 17 önceliklidir)."""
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
    """Çevre değişkenleri veya varsayılan ayarlarla pyodbc bağlantı dizgesini oluşturur."""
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
    """EtkinlikBiletDB veritabanına yeni bir pyodbc bağlantısı açar (autocommit=False)."""
    return pyodbc.connect(get_connection_string(), autocommit=False)


@contextmanager
def db_session() -> Iterator[pyodbc.Connection]:
    """Bağlantıyı güvenli şekilde yöneten ve çıkışta kapatan context manager."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def parse_sql_error(exc: Exception) -> str:
    """pyodbc.Error içinden sürücü öneklerini temizleyerek Türkçe iş kuralı mesajını döndürür."""
    raw_parts: list[str] = []
    if getattr(exc, "args", None):
        raw_parts.extend(str(arg) for arg in exc.args if arg is not None)
    raw_text = " ".join(raw_parts).strip() or str(exc).strip()

    for constraint_name, friendly_msg in CONSTRAINT_MESSAGES.items():
        if constraint_name.lower() in raw_text.lower():
            return friendly_msg

    # pyodbc hata metni genellikle arg[1] içindedir:
    # "[42000] [Microsoft][ODBC Driver 17 for SQL Server][SQL Server]Mesaj! (50007) (SQLExecDirectW)"
    candidate = str(exc.args[1]) if getattr(exc, "args", None) and len(exc.args) > 1 else raw_text

    # Baştaki [SQLSTATE] ve [Microsoft][ODBC ...][SQL Server] etiketlerini temizle
    cleaned = re.sub(r"^\s*(?:\[[^\]]*\]\s*)+", "", candidate)
    # Sondaki "(50007) (SQLExecDirectW)" veya "(SQLFetch)" eklerini temizle
    cleaned = re.sub(r"\s*(?:\(\d+\)\s*)?\(SQL[A-Za-z0-9_]+\)\s*$", "", cleaned)
    cleaned = cleaned.strip()

    if "FOREIGN KEY" in cleaned.upper() or "REFERENCE CONSTRAINT" in cleaned.upper():
        return "İlişkili kayıt bulunamadı veya kayıt başka veriler tarafından kullanılıyor!"

    return cleaned or "Veritabanı işlemi sırasında beklenmeyen bir hata oluştu."


def _normalize_value(value: Any) -> Any:
    """SQL veri tiplerini (Decimal, UUID, datetime) Jinja2 şablonlarına uygun Python tiplerine dönüştürür."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _row_to_dict(columns: list[str], row: pyodbc.Row) -> dict[str, Any]:
    """Tek bir pyodbc.Row kaydını sözlüğe dönüştürür."""
    return {col: _normalize_value(val) for col, val in zip(columns, row)}


def _fetchall_dicts(cursor: pyodbc.Cursor) -> list[dict[str, Any]]:
    """Geçerli sonuç kümesindeki tüm satırları list[dict] olarak döndürür."""
    if cursor.description is None:
        return []
    columns = [col[0] for col in cursor.description]
    return [_row_to_dict(columns, row) for row in cursor.fetchall()]


def _fetchone_dict(cursor: pyodbc.Cursor) -> dict[str, Any] | None:
    """Geçerli sonuç kümesindeki ilk satırı dict (yoksa None) olarak döndürür."""
    if cursor.description is None:
        return None
    columns = [col[0] for col in cursor.description]
    row = cursor.fetchone()
    if row is None:
        return None
    return _row_to_dict(columns, row)


# ============================================================================
# VERİ ERİŞİM FONKSİYONLARI
# ============================================================================


def get_dashboard_stats() -> dict[str, Any]:
    """Ana sayfa özet KPI istatistiklerini döndürür."""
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
    """Etkinlik listesini bölüm bazlı min/max bilet fiyatlarıyla birlikte başlangıç tarihine göre döndürür."""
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
    """Tek bir etkinliğin rapor, tarih ve mekan detaylarını döndürür (bulunamazsa None)."""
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
    """Belirtilen etkinliğe ait bilet bölümlerini (numaralı ve kontenjanlı) döndürür."""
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
    """Numaralı bir bölümdeki tüm fiziksel koltukları dolu/boş (BosMu) durumuyla birlikte döndürür."""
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
    """Numaralı bir bölümdeki yalnızca boş koltukları (LEFT JOIN + IS NULL tekniğiyle) döndürür."""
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
    """Kullanıcıları rolleriyle birlikte listeler (only_customers=True ise yalnızca MUSTERI rolü)."""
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
    """dbo.sp_BiletSatinAl saklı yordamını çalıştırarak atomik bilet satışı ve ödeme kaydı oluşturur."""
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
    """dbo.sp_BiletIptal saklı yordamını çalıştırarak bileti iptal eder, ödemeyi ve kontenjanı iade eder."""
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
    """Satılan ve iptal edilen biletleri etkinlik, mekan, bölüm, koltuk ve ödeme bilgileriyle listeler."""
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
    """dbo.vw_EtkinlikRaporu görünümünden ciroya göre sıralı etkinlik satış ve doluluk raporunu döndürür."""
    sql = "SELECT * FROM dbo.vw_EtkinlikRaporu ORDER BY ToplamCiro DESC, EtkinlikID ASC;"
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute(sql)
        return _fetchall_dicts(cursor)
