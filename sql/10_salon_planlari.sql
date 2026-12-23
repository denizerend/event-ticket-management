USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

/* =========================================================
   10_salon_planlari.sql
   Mekanlara gerçekçi sayıda koltuk ve her birine ayrı bir plan verir.
   Tekrar çalıştırılabilir; var olan koltuklar ve satılmış biletler korunur.

   PlanSutun: koltuğun plandaki yatay yeri, yarım koltuk biriminde
   (1 = en sol, yan yana iki koltuk arası 2). Koridor ve girinti bu
   sayının atlamasıyla oluşur. NULL ise sıra ortalanarak çizilir.
   ========================================================= */

/* Her satır bir sıra. Girinti: soldan boşluk (yarım koltuk).
   Ters = 1 ise 1 numara sağdadır. K1, K2: soldan kaçıncı koltuktan sonra koridor var. */
DECLARE @Sira TABLE (Mekan NVARCHAR(100), Blok NVARCHAR(50), Sira INT, Adet INT, Girinti INT, Ters BIT, K1 INT, K2 INT);

-- Zorlu PSM: önde VIP, arkada iki koridorlu ve geriye doğru genişleyen salon
INSERT INTO @Sira
SELECT N'Zorlu PSM Turkcell Sahnesi', N'VIP Blok', s, n, 14 - n, 0, 99, 99
FROM (VALUES (1,12),(2,14),(3,14)) v(s, n);
INSERT INTO @Sira
SELECT N'Zorlu PSM Turkcell Sahnesi', N'A Blok', s, n, 20 - n, 0, (n - 8) / 2, (n - 8) / 2 + 8
FROM (VALUES (1,14),(2,16),(3,16),(4,18),(5,18),(6,20),(7,20),(8,20),(9,20),(10,18)) v(s, n);

-- ATO Congresium: ortası koridorlu dikdörtgen salon, üstte üç parçalı balkon
INSERT INTO @Sira
SELECT N'ATO Congresium Ankara', N'Salon A', s, n, 18 - n, 0, n / 2, 99
FROM (VALUES (1,14),(2,18),(3,18),(4,18),(5,18),(6,18),(7,18),(8,18),(9,18),(10,18),(11,18),(12,18)) v(s, n);
INSERT INTO @Sira
SELECT N'ATO Congresium Ankara', N'Balkon', s, 20, 0, 0, 5, 15
FROM (VALUES (1),(2),(3),(4)) v(s);

-- İzmir Açıkhava: her sırada bir koltuk artan yelpaze tribün
INSERT INTO @Sira
SELECT N'İzmir Kültürpark Açıkhava', N'Tribün A', s, s + 11, 11 - s, 0, 99, 99
FROM (VALUES (1),(2),(3),(4),(5),(6),(7),(8),(9),(10),(11)) v(s);

-- Merinos AKKM: sağdan numaralı, sol kenarı girintili salon
INSERT INTO @Sira
SELECT N'Merinos AKKM Osmangazi', N'Ana Salon', s, n, 2 * (17 - n), 1, 99, 99
FROM (VALUES (1,15),(2,16),(3,16),(4,16),(5,16),(6,15),(7,16),(8,16),(9,17),(10,17),(11,17),(12,16),(13,15),(14,16)) v(s, n);

-- Aspendos: küçük protokol alanı
INSERT INTO @Sira
SELECT N'Aspendos Antik Tiyatro', N'Protokol', s, n, 2 * (8 - n), 1, 99, 99
FROM (VALUES (1,8),(2,8),(3,7),(4,8),(5,8),(6,5),(7,6)) v(s, n);

DECLARE @Koltuk TABLE (MekanID INT, Blok NVARCHAR(50), Sira NVARCHAR(10), No INT, Sutun SMALLINT, PRIMARY KEY (MekanID, Blok, Sira, No));
WITH Sayi AS (
    SELECT TOP (50) CAST(ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS INT) AS i FROM sys.all_objects
)
INSERT INTO @Koltuk
SELECT m.MekanID, r.Blok, CAST(r.Sira AS NVARCHAR(10)),
       CASE WHEN r.Ters = 1 THEN r.Adet - i + 1 ELSE i END,
       1 + r.Girinti + 2 * (i - 1) + CASE WHEN i > r.K1 THEN 2 ELSE 0 END + CASE WHEN i > r.K2 THEN 2 ELSE 0 END
FROM @Sira r
INNER JOIN Sayi ON i <= r.Adet
INNER JOIN dbo.Mekanlar m ON m.MekanAdi = r.Mekan
WHERE EXISTS (SELECT 1 FROM dbo.Koltuklar k WHERE k.MekanID = m.MekanID AND k.BlokAd = r.Blok);

DECLARE @Eski TABLE (MekanID INT, Blok NVARCHAR(50), Adet INT);
INSERT INTO @Eski SELECT MekanID, BlokAd, COUNT(*) FROM dbo.Koltuklar GROUP BY MekanID, BlokAd;

BEGIN TRANSACTION;

INSERT INTO dbo.Koltuklar (MekanID, BlokAd, SiraNo, KoltukNo, PlanSutun)
SELECT y.MekanID, y.Blok, y.Sira, y.No, y.Sutun
FROM @Koltuk y
WHERE NOT EXISTS (SELECT 1 FROM dbo.Koltuklar k
                  WHERE k.MekanID = y.MekanID AND k.BlokAd = y.Blok AND k.SiraNo = y.Sira AND k.KoltukNo = y.No)
ORDER BY y.MekanID, y.Blok, LEN(y.Sira), y.Sira, y.No;

UPDATE k SET PlanSutun = y.Sutun
FROM dbo.Koltuklar k
INNER JOIN @Koltuk y ON y.MekanID = k.MekanID AND y.Blok = k.BlokAd AND y.Sira = k.SiraNo AND y.No = k.KoltukNo
WHERE k.PlanSutun IS NULL;

/* Bloğun bütün koltuklarını satan bölümlere yeni koltuklar da açılır.
   Kontenjanı bilerek düşük tutulmuş, bitmiş veya iptal edilmiş etkinliklere dokunulmaz. */
DECLARE @Bolum TABLE (BolumID INT, EtkinlikID INT, MekanID INT, Blok NVARCHAR(50), Ek INT, Tukendi BIT);
INSERT INTO @Bolum
SELECT bb.BolumID, e.EtkinlikID, e.MekanID, o.Blok, y.Adet - o.Adet,
       CASE WHEN bb.KalanKontenjan = 0 AND e.EtkinlikAd = N'Kuğu Gölü Bale ve Senfoni' THEN 1 ELSE 0 END
FROM dbo.BiletBolumleri bb
INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = bb.EtkinlikID AND e.Durum = N'AKTIF'
INNER JOIN @Eski o ON o.MekanID = e.MekanID AND (bb.BolumAdi = o.Blok OR bb.BolumAdi LIKE o.Blok + N' %')
CROSS APPLY (SELECT COUNT(*) AS Adet FROM dbo.Koltuklar k WHERE k.MekanID = o.MekanID AND k.BlokAd = o.Blok) y
WHERE bb.KoltukluMu = 1 AND bb.ToplamKontenjan = o.Adet AND y.Adet > o.Adet;

UPDATE bb SET ToplamKontenjan = bb.ToplamKontenjan + b.Ek, KalanKontenjan = bb.KalanKontenjan + b.Ek
FROM dbo.BiletBolumleri bb
INNER JOIN @Bolum b ON b.BolumID = bb.BolumID AND b.Tukendi = 0;

/* Kuğu Gölü tükenmiş etkinlik örneğidir. Yeni koltukları ücretsiz protokol davetiyesiyle
   dolar; ücret 0 olduğu için ciro değişmez. Kalan 0'da sabit kaldığından kontenjan
   tetikleyicisi bu ekleme için kapatılır ve bekleme listesine yanlış "yer açıldı" gitmez. */
IF EXISTS (SELECT 1 FROM @Bolum WHERE Tukendi = 1)
BEGIN
    IF NOT EXISTS (SELECT 1 FROM dbo.Kullanicilar WHERE Eposta = 'protokol.davet@etkinlikbilet.com.tr')
        INSERT INTO dbo.Kullanicilar (AdSoyad, Eposta, Tel, SifreHash, RolID)
        SELECT N'Protokol Davetlisi', 'protokol.davet@etkinlikbilet.com.tr', N'05320000000', N'!', RolID   -- '!' ile giriş yapılamaz
        FROM dbo.Roller WHERE RolAdi = N'MUSTERI';

    UPDATE bb SET ToplamKontenjan = bb.ToplamKontenjan + b.Ek
    FROM dbo.BiletBolumleri bb
    INNER JOIN @Bolum b ON b.BolumID = bb.BolumID AND b.Tukendi = 1;

    DISABLE TRIGGER dbo.trg_BiletEklendi_KontenjanDus ON dbo.Biletler;

    DECLARE @Davet TABLE (BiletID INT);
    INSERT INTO dbo.Biletler (EtkinlikID, BolumID, KullaniciID, KoltukID, SatisFiyati)
    OUTPUT inserted.BiletID INTO @Davet
    SELECT b.EtkinlikID, b.BolumID, u.KullaniciID, k.KoltukID, 0
    FROM @Bolum b
    INNER JOIN dbo.Koltuklar k ON k.MekanID = b.MekanID AND k.BlokAd = b.Blok
    INNER JOIN dbo.Kullanicilar u ON u.Eposta = 'protokol.davet@etkinlikbilet.com.tr'
    WHERE b.Tukendi = 1
      AND NOT EXISTS (SELECT 1 FROM dbo.Biletler t
                      WHERE t.EtkinlikID = b.EtkinlikID AND t.KoltukID = k.KoltukID AND t.Durum <> N'IPTAL');

    ENABLE TRIGGER dbo.trg_BiletEklendi_KontenjanDus ON dbo.Biletler;

    INSERT INTO dbo.Odemeler (BiletID, Tutar, OdemeYontemi) SELECT BiletID, 0, N'HAVALE' FROM @Davet;
END;

COMMIT;
GO
