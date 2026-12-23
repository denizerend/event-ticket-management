USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

/* =========================================================
   15_elazig.sql
   Elazığ'a iki hayali salon ve beş etkinlik ekler.
   14 betiğinden sonra çalıştırılır (fotoğrafların kaynak bilgisi oradadır).
   Tekrar çalıştırılabilir: var olan salona ve etkinliğe dokunmaz.
   ========================================================= */

DECLARE @Bugun DATETIME2(0) = CAST(CAST(GETDATE() AS DATE) AS DATETIME2(0));
DECLARE @Il NVARCHAR(20) = N'Elazığ';

DECLARE @Mekan TABLE (Ad NVARCHAR(50), Kapasite INT);
INSERT INTO @Mekan VALUES
(N'Harput Sahnesi',      210),    -- 162 parter + 48 balkon
(N'Hazar Konser Salonu', 436);    -- 156 tribün + 280 ayakta

/* Her sırada solda, ortada ve sağda koltuk grubu vardır, aralarında koridor. */
DECLARE @Sira TABLE (Mekan NVARCHAR(50), Blok NVARCHAR(50), IlkSira INT, SonSira INT, Yan INT, Orta INT, EnGenisYan INT);
INSERT INTO @Sira VALUES
(N'Harput Sahnesi',      N'Parter', 1, 3, 4,  8, 6),
(N'Harput Sahnesi',      N'Parter', 4, 6, 5,  8, 6),
(N'Harput Sahnesi',      N'Parter', 7, 9, 6,  8, 6),
(N'Harput Sahnesi',      N'Balkon', 1, 2, 7, 10, 7),
(N'Hazar Konser Salonu', N'Tribün', 1, 2, 6, 12, 8),
(N'Hazar Konser Salonu', N'Tribün', 3, 4, 7, 12, 8),
(N'Hazar Konser Salonu', N'Tribün', 5, 6, 8, 12, 8);

DECLARE @Etkinlik TABLE (
    Ad NVARCHAR(50), Kategori NVARCHAR(50), Mekan NVARCHAR(50), Eposta NVARCHAR(100), Gun INT, Dakika INT, Sure INT,
    Tip NVARCHAR(20), Yas TINYINT, Kapi SMALLINT, Gorsel NVARCHAR(100), Sanatcilar NVARCHAR(200), Aciklama NVARCHAR(2000));
INSERT INTO @Etkinlik VALUES
(N'Harput Türküleri Gecesi', N'Konser', N'Harput Sahnesi', N'zeynep.demir@kultursanat.com.tr', 38, 1200, 120,
    N'NUMARALI', 7, 45, N'arsiv/elazig-harput-turkuleri.jpg', N'Bağlama ve yöresel sazlardan oluşan topluluk',
    N'Harput yöresinin türküleri ve uzun havaları, kürsübaşı sohbetlerinin havasında bir gecede buluşuyor.' + NCHAR(10) + NCHAR(10)
    + N'Bütün koltuklar numaralıdır, yerinizi salon planından seçersiniz.'),
(N'Karagöz ile Hacivat Gölge Oyunu', N'Tiyatro', N'Harput Sahnesi', N'zeynep.demir@kultursanat.com.tr', 52, 840, 75,
    N'NUMARALI', 4, 30, N'arsiv/elazig-karagoz.jpg', N'Tek perdelik gölge oyunu',
    N'Karagöz ile Hacivat''ın bitmeyen atışması, geleneksel perdede ve canlı müzikle.' + NCHAR(10) + NCHAR(10)
    + N'Çocuklar ve aileler için uygundur. Bütün koltuklar numaralıdır.'),
(N'Çayda Çıra Halk Dansları Festivali', N'Festival', N'Hazar Konser Salonu', N'selin.karaca@egeorganizasyon.com.tr', 66, 1020, 240,
    N'KARMA', 7, 60, N'arsiv/elazig-halk-danslari.jpg', N'Farklı yörelerden halk dansları toplulukları',
    N'Adını, Elazığ''ın ellerde mumlarla oynanan Çayda Çıra oyunundan alan bir halk dansları buluşması.' + NCHAR(10) + NCHAR(10)
    + N'Tribün numaralı koltukludur, sahne önü ayaktadır.'),
(N'Elazığ Rock Gecesi', N'Konser', N'Hazar Konser Salonu', N'burak.ozturk@sahneorg.com.tr', 87, 1260, 150,
    N'KONTENJAN', 16, 60, N'arsiv/elazig-rock.jpg', N'Üç grup art arda sahnede',
    N'Üç grubun ara vermeden sahneye çıktığı, tamamı ayakta bir rock gecesi.' + NCHAR(10) + NCHAR(10)
    + N'Numaralı koltuk yoktur. Sahne önü biletiyle sahneye en yakın alana girilir.'),
(N'Elazığ Stand-Up Gecesi', N'Stand-Up', N'Harput Sahnesi', N'kaan.yildiz@arenaetkinlik.com.tr', 101, 1230, 90,
    N'NUMARALI', 16, 45, N'arsiv/elazig-stand-up.jpg', N'Üç komedyen, tek mikrofon',
    N'Üç komedyenin kısa gösterileriyle bir akşam.' + NCHAR(10) + NCHAR(10)
    + N'Bütün koltuklar numaralıdır, yerinizi salon planından seçersiniz.');

DECLARE @Bolum TABLE (Ad NVARCHAR(50), BolumAdi NVARCHAR(60), Koltuklu BIT, Fiyat DECIMAL(10,2), Kontenjan INT);
INSERT INTO @Bolum VALUES
(N'Harput Türküleri Gecesi',            N'Parter Numaralı',     1,  650, 162),
(N'Harput Türküleri Gecesi',            N'Balkon Numaralı',     1,  450,  48),
(N'Karagöz ile Hacivat Gölge Oyunu',    N'Parter Numaralı',     1,  250, 162),
(N'Karagöz ile Hacivat Gölge Oyunu',    N'Balkon Numaralı',     1,  180,  48),
(N'Çayda Çıra Halk Dansları Festivali', N'Tribün Numaralı',     1,  500, 156),
(N'Çayda Çıra Halk Dansları Festivali', N'Sahne Önü Ayakta',    0,  300, 280),
(N'Elazığ Rock Gecesi',                 N'Sahne Önü Ayakta',    0,  800, 120),
(N'Elazığ Rock Gecesi',                 N'Genel Giriş Ayakta',  0,  500, 160),
(N'Elazığ Stand-Up Gecesi',             N'Parter Numaralı',     1,  700, 162),
(N'Elazığ Stand-Up Gecesi',             N'Balkon Numaralı',     1,  500,  48);

DECLARE @Yeni TABLE (EtkinlikID INT, Ad NVARCHAR(50));

BEGIN TRANSACTION;

INSERT INTO dbo.Mekanlar (MekanAdi, Sehir, Adres, Kapasite)
SELECT m.Ad, @Il, N'Merkez / Elazığ (hayali mekan)', m.Kapasite
FROM @Mekan m
WHERE NOT EXISTS (SELECT 1 FROM dbo.Mekanlar x WHERE x.MekanAdi = m.Ad AND x.Sehir = @Il);

/* PlanSutun yarım koltuk birimindedir; koridor iki birim yer tutar. */
WITH Sayi AS (SELECT TOP (100) CAST(ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS INT) AS i FROM sys.all_objects)
INSERT INTO dbo.Koltuklar (MekanID, BlokAd, SiraNo, KoltukNo, PlanSutun)
SELECT m.MekanID, s.Blok, CAST(r.i AS NVARCHAR(10)), n.i,
       1 + 2 * (s.EnGenisYan - s.Yan + n.i - 1) + CASE WHEN n.i > s.Yan THEN 2 ELSE 0 END + CASE WHEN n.i > s.Yan + s.Orta THEN 2 ELSE 0 END
FROM @Sira s
INNER JOIN dbo.Mekanlar m ON m.MekanAdi = s.Mekan AND m.Sehir = @Il
INNER JOIN Sayi r ON r.i BETWEEN s.IlkSira AND s.SonSira
INNER JOIN Sayi n ON n.i <= 2 * s.Yan + s.Orta
WHERE NOT EXISTS (SELECT 1 FROM dbo.Koltuklar k WHERE k.MekanID = m.MekanID AND k.BlokAd = s.Blok)
ORDER BY m.MekanID, s.Blok, r.i, n.i;

INSERT INTO dbo.Etkinlikler
    (EtkinlikAd, KategoriID, MekanID, OrganizatorID, BaslangicTarihi, BitisTarihi, SatisTipi, Durum,
     Aciklama, Sanatcilar, YasSiniri, KapiOnceDakika, GorselDosya)
OUTPUT inserted.EtkinlikID, inserted.EtkinlikAd INTO @Yeni
SELECT e.Ad, k.KategoriID, m.MekanID, u.KullaniciID, z.Baslangic, DATEADD(MINUTE, e.Sure, z.Baslangic), e.Tip, N'AKTIF',
       e.Aciklama, e.Sanatcilar, e.Yas, e.Kapi, e.Gorsel
FROM @Etkinlik e
CROSS APPLY (SELECT DATEADD(MINUTE, e.Dakika, DATEADD(DAY, e.Gun, @Bugun)) AS Baslangic) z
INNER JOIN dbo.EtkinlikKategorileri k ON k.KategoriAd = e.Kategori
INNER JOIN dbo.Mekanlar m ON m.MekanAdi = e.Mekan AND m.Sehir = @Il
INNER JOIN dbo.Kullanicilar u ON u.Eposta = e.Eposta
WHERE NOT EXISTS (SELECT 1 FROM dbo.Etkinlikler x WHERE x.EtkinlikAd = e.Ad AND x.MekanID = m.MekanID)
ORDER BY e.Gun;

INSERT INTO dbo.BiletBolumleri (EtkinlikID, BolumAdi, KoltukluMu, BirimFiyat, ToplamKontenjan, KalanKontenjan)
SELECT y.EtkinlikID, b.BolumAdi, b.Koltuklu, b.Fiyat, b.Kontenjan, b.Kontenjan
FROM @Yeni y
INNER JOIN @Bolum b ON b.Ad = y.Ad
ORDER BY y.EtkinlikID, b.Fiyat DESC;

COMMIT;
GO
