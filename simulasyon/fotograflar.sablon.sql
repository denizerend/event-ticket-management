USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

/* =========================================================
   14_fotograflar.sql
   Etkinliklere kendi konularıyla ilgili fotoğrafları bağlar ve her fotoğrafın
   çekenini, lisansını ve kaynağını kaydeder. 13 betiğinden sonra çalıştırılır.
   Tekrar çalıştırılabilir. Organizatörün yüklediği fotoğrafa dokunmaz.

   Fotoğraf dosyaları: app/static/events/arsiv
   Kaynak: https://commons.wikimedia.org (yalnızca serbest lisanslı fotoğraflar)

   Bu dosyayı simulasyon/fotograf_hazirla.py üretir; elle değiştirmeyin.
   ========================================================= */

DROP TABLE IF EXISTS #Kaynak, #Esleme;
CREATE TABLE #Kaynak (GorselDosya NVARCHAR(100) PRIMARY KEY, Yazar NVARCHAR(200), Lisans NVARCHAR(60), LisansUrl NVARCHAR(300), KaynakUrl NVARCHAR(600));
/* KaynakNo: TICKIT etkinliği. EtkinlikAd: projenin kendi etkinliği. */
CREATE TABLE #Esleme (KaynakNo INT, EtkinlikAd NVARCHAR(50), GorselDosya NVARCHAR(100));
GO
--{KAYNAK}
--{ESLEME}
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;

UPDATE f SET Yazar = k.Yazar, Lisans = k.Lisans, LisansUrl = k.LisansUrl, KaynakUrl = k.KaynakUrl
FROM dbo.FotografKaynaklari f INNER JOIN #Kaynak k ON k.GorselDosya = f.GorselDosya;

INSERT INTO dbo.FotografKaynaklari (GorselDosya, Yazar, Lisans, LisansUrl, KaynakUrl)
SELECT k.GorselDosya, k.Yazar, k.Lisans, k.LisansUrl, k.KaynakUrl
FROM #Kaynak k
WHERE NOT EXISTS (SELECT 1 FROM dbo.FotografKaynaklari f WHERE f.GorselDosya = k.GorselDosya);

UPDATE e SET GorselDosya = m.GorselDosya
FROM dbo.Etkinlikler e
LEFT JOIN dbo.SimulasyonEtkinlikleri s ON s.EtkinlikID = e.EtkinlikID
INNER JOIN #Esleme m ON m.KaynakNo = s.KaynakNo OR (s.EtkinlikID IS NULL AND m.EtkinlikAd = e.EtkinlikAd)
WHERE e.GorselDosya IS NULL OR (e.GorselDosya LIKE N'arsiv/%' AND e.GorselDosya <> m.GorselDosya);

COMMIT TRANSACTION;

DECLARE @Bagli INT = (SELECT COUNT(*) FROM dbo.Etkinlikler WHERE GorselDosya LIKE N'arsiv/%');
PRINT CONCAT(N'Fotoğrafı olan etkinlik sayısı: ', @Bagli);
GO
DROP TABLE IF EXISTS #Kaynak, #Esleme;
GO
