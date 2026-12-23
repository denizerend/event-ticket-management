USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

/* =========================================================
   12_gecmis_gosterimler.sql
   İstanbul Şehir Tiyatroları'nın 2017-2023 arasındaki gösterimleri ve seyirci
   sayıları. Doluluk tahmini sayfası salonun geçmişini buradan okur.
   10 betiğinden sonra çalıştırılır. Tekrar çalıştırılabilir.

   Bu dosyayı model/doluluk_egit.py üretir; elle değiştirmeyin.

   Kaynak: İBB Açık Veri Portalı, Şehir Tiyatroları Veri Seti
   https://data.ibb.gov.tr/dataset/sehir-tiyatrolari-veri-seti
   Atıf 4.0 Uluslararası (CC BY 4.0) kapsamında lisanslanan kamu sektörü bilgilerini içerir.
   ========================================================= */
GO

/* Doluluk: dosyada kapasite olmadığı için salonun en kalabalık gösterimleri (%98'lik dilim) dolu sayılır. */
CREATE OR ALTER VIEW dbo.vw_GecmisDoluluk
AS
SELECT MekanID, OyunAdi, Tur, Tarih, SeyirciSayisi,
       CASE WHEN SeyirciSayisi >= Dolu THEN 1.0 ELSE SeyirciSayisi / Dolu END AS Doluluk
FROM (
    SELECT g.MekanID, o.OyunAdi, o.Tur, g.Tarih, g.SeyirciSayisi,
           PERCENTILE_CONT(0.98) WITHIN GROUP (ORDER BY g.SeyirciSayisi) OVER (PARTITION BY g.MekanID) AS Dolu
    FROM dbo.GecmisGosterimler g
    INNER JOIN dbo.GecmisOyunlar o ON o.OyunID = g.OyunID
    WHERE g.DislamaNedeni IS NULL
) x;
GO

DROP TABLE IF EXISTS #Salon, #Neden, #Oyun, #Kayit;
CREATE TABLE #Salon (No INT PRIMARY KEY, Ad NVARCHAR(50), Semt NVARCHAR(50), Kapasite INT);
CREATE TABLE #Neden (No INT PRIMARY KEY, Ad NVARCHAR(40));
CREATE TABLE #Oyun  (No INT PRIMARY KEY, Ad NVARCHAR(150), Tur NVARCHAR(20));
CREATE TABLE #Kayit (Salon INT, Oyun INT, Tarih DATETIME2(0), Seyirci INT, Neden INT);
GO
--{SALON}
--{NEDEN}
--{OYUN}
--{KAYIT}

SET XACT_ABORT ON;
BEGIN TRANSACTION;

/* Salonlar mekan olarak eklenir. Kapasite, kayıtlardaki en yüksek seyirci sayısıdır. */
INSERT INTO dbo.Mekanlar (MekanAdi, Sehir, Adres, Kapasite)
SELECT s.Ad, N'İstanbul', s.Semt + N' / İstanbul', s.Kapasite
FROM #Salon s
WHERE NOT EXISTS (SELECT 1 FROM dbo.Mekanlar m WHERE m.MekanAdi = s.Ad)
ORDER BY s.No;

/* Gerçek oturma planı veride yok: kapasite kadar koltuk, iki koridorlu temsili bir düzende. */
WITH Sayi AS (
    SELECT TOP (1000) CAST(ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS INT) AS i FROM sys.all_objects
), Yer AS (
    SELECT m.MekanID, g.En, (n.i - 1) / g.En + 1 AS Sira, (n.i - 1) % g.En + 1 AS No,
           CASE WHEN n.i > s.Kapasite / g.En * g.En THEN (g.En - s.Kapasite % g.En) / 2 ELSE 0 END AS Kayma
    FROM #Salon s
    INNER JOIN dbo.Mekanlar m ON m.MekanAdi = s.Ad
    CROSS APPLY (SELECT CASE WHEN s.Kapasite <= 200 THEN 14 WHEN s.Kapasite <= 300 THEN 18
                             WHEN s.Kapasite <= 450 THEN 22 ELSE 26 END AS En) g
    INNER JOIN Sayi n ON n.i <= s.Kapasite
    WHERE NOT EXISTS (SELECT 1 FROM dbo.Koltuklar k WHERE k.MekanID = m.MekanID)
)
INSERT INTO dbo.Koltuklar (MekanID, BlokAd, SiraNo, KoltukNo, PlanSutun)
SELECT MekanID, N'Salon', CAST(Sira AS NVARCHAR(10)), No,
       1 + 2 * (No + Kayma - 1) + CASE WHEN No + Kayma > En / 4 THEN 2 ELSE 0 END
         + CASE WHEN No + Kayma > En - En / 4 THEN 2 ELSE 0 END
FROM Yer
ORDER BY MekanID, Sira, No;

INSERT INTO dbo.GecmisOyunlar (OyunAdi, Tur)
SELECT o.Ad, o.Tur FROM #Oyun o
WHERE NOT EXISTS (SELECT 1 FROM dbo.GecmisOyunlar g WHERE g.OyunAdi = o.Ad AND g.Tur = o.Tur)
ORDER BY o.No;

INSERT INTO dbo.GecmisGosterimler (MekanID, OyunID, Tarih, SeyirciSayisi, DislamaNedeni)
SELECT m.MekanID, g.OyunID, k.Tarih, k.Seyirci, n.Ad
FROM #Kayit k
INNER JOIN #Salon s ON s.No = k.Salon
INNER JOIN dbo.Mekanlar m ON m.MekanAdi = s.Ad
INNER JOIN #Oyun o ON o.No = k.Oyun
INNER JOIN dbo.GecmisOyunlar g ON g.OyunAdi = o.Ad AND g.Tur = o.Tur
LEFT JOIN #Neden n ON n.No = k.Neden
WHERE NOT EXISTS (SELECT 1 FROM dbo.GecmisGosterimler x
                  WHERE x.MekanID = m.MekanID AND x.Tarih = k.Tarih AND x.OyunID = g.OyunID)
ORDER BY k.Tarih, m.MekanID;

COMMIT TRANSACTION;
DROP TABLE #Salon, #Neden, #Oyun, #Kayit;
GO
