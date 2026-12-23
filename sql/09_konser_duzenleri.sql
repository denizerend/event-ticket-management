USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

/* =========================================================
   09_konser_duzenleri.sql
   Üç oturma düzeninin her biri için örnek konser ekler:
     KONTENJAN = ayakta, KARMA = karışık, NUMARALI = oturmalı.
   08 betiğinden sonra çalıştırılır. Tekrar çalıştırılabilir:
   aynı adlı etkinlik varsa ona dokunmaz.
   ========================================================= */

DECLARE @Bugun DATETIME2(0) = CAST(CAST(GETDATE() AS DATE) AS DATETIME2(0));

DECLARE @Konser TABLE (
    Ad NVARCHAR(50), Mekan NVARCHAR(100), Eposta NVARCHAR(100), Bas DATETIME2(0), Bit DATETIME2(0), Tip NVARCHAR(20),
    Sanatcilar NVARCHAR(200), Yas TINYINT, Kapi SMALLINT, Aciklama NVARCHAR(2000));

INSERT INTO @Konser VALUES
(N'İstanbul Gece Konseri', N'KüçükÇiftlik Park', N'burak.ozturk@sahneorg.com.tr',
    DATEADD(MINUTE, 1260, DATEADD(DAY, 143, @Bugun)), DATEADD(MINUTE, 1430, DATEADD(DAY, 143, @Bugun)), N'KONTENJAN',
    N'Üç grup art arda sahnede', 13, 90,
    N'Açık havada, tamamı ayakta bir konser. Üç grup ara vermeden art arda sahneye çıkıyor.' + NCHAR(10) + NCHAR(10)
    + N'Numaralı koltuk yoktur. Sahne önü biletiyle sahneye en yakın alana girilir.'),
(N'Yıldızlar Altında Konser', N'İzmir Kültürpark Açıkhava', N'selin.karaca@egeorganizasyon.com.tr',
    DATEADD(MINUTE, 1260, DATEADD(DAY, 157, @Bugun)), DATEADD(MINUTE, 1410, DATEADD(DAY, 157, @Bugun)), N'KARMA',
    N'Pop ve rock şarkıları, canlı orkestra', 7, 60,
    N'İster tribünde numaralı koltuğunuzdan, ister çim alanda ayakta izleyebileceğiniz bir açık hava konseri.' + NCHAR(10) + NCHAR(10)
    + N'Tribün biletlerinde koltuk seçilir, çim alan biletlerinde yer numarası yoktur.'),
(N'Piyano ve Yaylılar: Akustik Akşam', N'Zorlu PSM Turkcell Sahnesi', N'zeynep.demir@kultursanat.com.tr',
    DATEADD(MINUTE, 1230, DATEADD(DAY, 52, @Bugun)), DATEADD(MINUTE, 1350, DATEADD(DAY, 52, @Bugun)), N'NUMARALI',
    N'Piyano ve yaylı çalgılar dörtlüsü', 7, 45,
    N'Piyano ve yaylı çalgılarla sakin bir akşam. Salonun tamamı oturmalıdır, her bilet numaralı bir koltuğa aittir.' + NCHAR(10) + NCHAR(10)
    + N'Konser başladıktan sonra salona yalnızca arada seyirci alınır.');

DECLARE @Bolum TABLE (Ad NVARCHAR(50), BolumAdi NVARCHAR(50), Koltuklu BIT, Fiyat DECIMAL(10,2), Kontenjan INT);
INSERT INTO @Bolum VALUES
(N'İstanbul Gece Konseri',               N'Sahne Önü Ayakta',   0, 1100, 150),
(N'İstanbul Gece Konseri',               N'Genel Alan Ayakta',  0,  650, 400),
(N'Yıldızlar Altında Konser',            N'Tribün A Numaralı',  1, 1300,  15),
(N'Yıldızlar Altında Konser',            N'Çim Alan Ayakta',    0,  700, 200),
(N'Piyano ve Yaylılar: Akustik Akşam',   N'VIP Blok Ön Sıra',   1, 1400,   5),
(N'Piyano ve Yaylılar: Akustik Akşam',   N'A Blok Salon',       1,  800,  15);

DECLARE @Yeni TABLE (EtkinlikID INT, Ad NVARCHAR(50));

BEGIN TRANSACTION;

INSERT INTO dbo.Etkinlikler
    (EtkinlikAd, KategoriID, MekanID, OrganizatorID, BaslangicTarihi, BitisTarihi, SatisTipi, Durum,
     Aciklama, Sanatcilar, YasSiniri, KapiOnceDakika)
OUTPUT inserted.EtkinlikID, inserted.EtkinlikAd INTO @Yeni
SELECT k.Ad, kt.KategoriID, m.MekanID, u.KullaniciID, k.Bas, k.Bit, k.Tip, N'AKTIF', k.Aciklama, k.Sanatcilar, k.Yas, k.Kapi
FROM @Konser k
INNER JOIN dbo.EtkinlikKategorileri kt ON kt.KategoriAd = N'Konser'
INNER JOIN dbo.Mekanlar m ON m.MekanAdi = k.Mekan
INNER JOIN dbo.Kullanicilar u ON u.Eposta = k.Eposta
WHERE NOT EXISTS (SELECT 1 FROM dbo.Etkinlikler e WHERE e.EtkinlikAd = k.Ad);

INSERT INTO dbo.BiletBolumleri (EtkinlikID, BolumAdi, KoltukluMu, BirimFiyat, ToplamKontenjan, KalanKontenjan)
SELECT y.EtkinlikID, b.BolumAdi, b.Koltuklu, b.Fiyat, b.Kontenjan, b.Kontenjan
FROM @Yeni y
INNER JOIN @Bolum b ON b.Ad = y.Ad;

COMMIT;
GO
