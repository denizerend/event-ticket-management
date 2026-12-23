USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

/* =========================================================
   13_simulasyon.sql
   TICKIT örnek veri setinden üretilen SİMÜLASYON etkinlikleri: 20 ile rastgele
   dağıtılmış etkinlikler, hayali mekanlar, hayali müşteriler ve bilet satışları.
   12 betiğinden sonra çalıştırılır. Tekrar çalıştırılabilir, ikinci kez bir şey eklemez.

   Veriden gelen:   etkinlik adı, haftanın günü ve saati, bilet fiyatı, satılan bilet sayısı
   Rastgele olan:   il, mekan, hafta, oturma düzeni, koltuk, müşteri, satış tarihi
   Takvim: etkinlikler betiğin çalıştığı günden 8 hafta öncesi ile 42 hafta sonrası arasına dağıtılır.

   Simülasyon hesaplarının şifresi yoktur, giriş yapamazlar; listelerde de gösterilmezler
   (Kullanicilar.SimulasyonMu = 1). Hangi etkinliğin simülasyon olduğu ve verideki asıl kaydı
   SimulasyonEtkinlikleri tablosundadır.

   Bu dosyayı simulasyon/tickit_uret.py üretir; elle değiştirmeyin.
   Kaynak: https://docs.aws.amazon.com/redshift/latest/dg/c_sampledb.html
   ========================================================= */

DROP TABLE IF EXISTS #Mekan, #Sira, #Kisi, #Etkinlik, #Bolum, #Satis;
CREATE TABLE #Mekan (Ad NVARCHAR(50) PRIMARY KEY, Sehir NVARCHAR(20), Adres NVARCHAR(200), Kapasite INT);
CREATE TABLE #Sira  (Mekan NVARCHAR(50), Blok NVARCHAR(50), Sira INT, Sol INT, Orta INT, Sag INT, EnGenisYan INT);
CREATE TABLE #Kisi  (No INT, AdSoyad NVARCHAR(50), OrganizatorMu BIT);
CREATE TABLE #Etkinlik (No INT PRIMARY KEY, Ad NVARCHAR(50), Kategori NVARCHAR(50), Mekan NVARCHAR(50), Sehir NVARCHAR(20),
    KaynakTarih DATETIME2(0), Hafta INT, Sure INT, Duzen NVARCHAR(20), Yas INT, Kapi INT, Organizator INT,
    KaynakAd NVARCHAR(100), KaynakMekan NVARCHAR(100), KaynakSehir NVARCHAR(60), KaynakBilet INT);
CREATE TABLE #Bolum (Etkinlik INT, Ad NVARCHAR(60), KoltukluMu BIT, Fiyat INT, Kontenjan INT, Satilan INT);
GO
--{MEKAN}
--{SIRA}
--{KISI}
--{ETKINLIK}
--{BOLUM}
ALTER TABLE #Etkinlik ADD Baslangic DATETIME2(0);
GO

SET XACT_ABORT ON;
IF NOT EXISTS (SELECT 1 FROM dbo.SimulasyonEtkinlikleri)
BEGIN
    BEGIN TRANSACTION;

    DECLARE @Simdi DATETIME2(0) = SYSDATETIME();
    /* Tam hafta kaydırılır ki cumartesi olan etkinlik yine cumartesiye düşsün. */
    UPDATE #Etkinlik SET Baslangic = DATEADD(DAY, (DATEDIFF(DAY, KaynakTarih, @Simdi) / 7 + Hafta) * 7, KaynakTarih);

    IF NOT EXISTS (SELECT 1 FROM dbo.EtkinlikKategorileri WHERE KategoriAd = N'Müzikal')
        INSERT INTO dbo.EtkinlikKategorileri (KategoriAd) VALUES (N'Müzikal');

    INSERT INTO dbo.Kullanicilar (AdSoyad, Eposta, Tel, SifreHash, RolID, SimulasyonMu)
    SELECT k.AdSoyad, CONCAT(x.Kod, '@example.com'), x.Kod, N'giris-yok', r.RolID, 1
    FROM #Kisi k
    CROSS APPLY (SELECT CONCAT(CASE WHEN k.OrganizatorMu = 1 THEN 'sim-org-' ELSE 'sim-' END, FORMAT(k.No + 1, '000')) AS Kod) x
    INNER JOIN dbo.Roller r ON r.RolAdi = CASE WHEN k.OrganizatorMu = 1 THEN N'ORGANIZATOR' ELSE N'MUSTERI' END
    ORDER BY k.OrganizatorMu DESC, k.No;

    INSERT INTO dbo.Mekanlar (MekanAdi, Sehir, Adres, Kapasite)
    SELECT m.Ad, m.Sehir, m.Adres, m.Kapasite FROM #Mekan m
    WHERE NOT EXISTS (SELECT 1 FROM dbo.Mekanlar x WHERE x.MekanAdi = m.Ad AND x.Sehir = m.Sehir)
    ORDER BY m.Sehir, m.Ad;

    /* Koltuk planı: solda, ortada ve sağda koltuk grubu, aralarında koridor. PlanSutun yarım koltuk birimindedir. */
    WITH Sayi AS (SELECT TOP (100) CAST(ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS INT) AS i FROM sys.all_objects)
    INSERT INTO dbo.Koltuklar (MekanID, BlokAd, SiraNo, KoltukNo, PlanSutun)
    SELECT m.MekanID, s.Blok, CAST(s.Sira AS NVARCHAR(10)), n.i,
           1 + 2 * (s.EnGenisYan - s.Sol + n.i - 1) + CASE WHEN n.i > s.Sol THEN 2 ELSE 0 END + CASE WHEN n.i > s.Sol + s.Orta THEN 2 ELSE 0 END
    FROM #Sira s
    INNER JOIN #Mekan t ON t.Ad = s.Mekan
    INNER JOIN dbo.Mekanlar m ON m.MekanAdi = t.Ad AND m.Sehir = t.Sehir
    INNER JOIN Sayi n ON n.i <= s.Sol + s.Orta + s.Sag
    WHERE NOT EXISTS (SELECT 1 FROM dbo.Koltuklar k WHERE k.MekanID = m.MekanID AND k.BlokAd = s.Blok)
    ORDER BY m.MekanID, s.Blok, s.Sira, n.i;

    INSERT INTO dbo.Etkinlikler (EtkinlikAd, KategoriID, MekanID, OrganizatorID, BaslangicTarihi, BitisTarihi, SatisTipi,
                                 OlusturmaTarihi, YasSiniri, KapiOnceDakika, Aciklama)
    SELECT e.Ad, k.KategoriID, m.MekanID, u.KullaniciID, e.Baslangic, DATEADD(MINUTE, e.Sure, e.Baslangic), e.Duzen,
           DATEADD(DAY, -80, CASE WHEN e.Baslangic < @Simdi THEN e.Baslangic ELSE @Simdi END), e.Yas, e.Kapi,
           CASE e.Duzen WHEN N'NUMARALI'  THEN N'Bütün koltuklar numaralıdır, yerinizi salon planından seçersiniz.'
                        WHEN N'KONTENJAN' THEN N'Bütün biletler ayaktadır, numaralı koltuk yoktur.'
                        ELSE N'Tribün numaralı koltukludur, sahne önü ayaktadır.' END
    FROM #Etkinlik e
    INNER JOIN dbo.EtkinlikKategorileri k ON k.KategoriAd = e.Kategori
    INNER JOIN dbo.Mekanlar m ON m.MekanAdi = e.Mekan AND m.Sehir = e.Sehir
    INNER JOIN dbo.Kullanicilar u ON u.Eposta = CONCAT('sim-org-', FORMAT(e.Organizator + 1, '000'), '@example.com')
    ORDER BY e.Baslangic, e.No;

    INSERT INTO dbo.SimulasyonEtkinlikleri (EtkinlikID, KaynakNo, KaynakAd, KaynakMekan, KaynakSehir, KaynakTarih, KaynakBilet)
    SELECT x.EtkinlikID, e.No, e.KaynakAd, e.KaynakMekan, e.KaynakSehir, e.KaynakTarih, e.KaynakBilet
    FROM #Etkinlik e
    INNER JOIN dbo.Mekanlar m ON m.MekanAdi = e.Mekan AND m.Sehir = e.Sehir
    INNER JOIN dbo.Etkinlikler x ON x.EtkinlikAd = e.Ad AND x.MekanID = m.MekanID AND x.BaslangicTarihi = e.Baslangic;
    IF @@ROWCOUNT <> (SELECT COUNT(*) FROM #Etkinlik)
        THROW 50001, N'Simülasyon etkinliklerinin bir kısmı eklenemedi. Önce 12_gecmis_gosterimler.sql çalışmış olmalı.', 1;

    INSERT INTO dbo.BiletBolumleri (EtkinlikID, BolumAdi, KoltukluMu, BirimFiyat, ToplamKontenjan, KalanKontenjan)
    SELECT s.EtkinlikID, b.Ad, b.KoltukluMu, b.Fiyat, b.Kontenjan, b.Kontenjan
    FROM #Bolum b
    INNER JOIN dbo.SimulasyonEtkinlikleri s ON s.KaynakNo = b.Etkinlik
    ORDER BY s.EtkinlikID, b.KoltukluMu DESC, b.Ad;

    /* Satışlar: yan yana 2-4 bilet aynı müşterinindir. "Zar", bu bilet grubuna düşen sabit rastgele sayıdır;
       ön sıralar biraz daha erken dolar. */
    WITH Sayi AS (SELECT TOP (1000) CAST(ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS INT) AS i FROM sys.all_objects),
    Yer AS (
        SELECT e.EtkinlikID, bb.BolumID, e.BaslangicTarihi, bb.BirimFiyat, b.Satilan, b.Kontenjan, k.KoltukID,
               ISNULL(TRY_CAST(k.SiraNo AS INT), 0) AS Sira, ISNULL(k.KoltukNo, n.i) AS No,
               CONCAT(b.Etkinlik, '|', b.Ad, '|', k.SiraNo, '|', (ISNULL(k.KoltukNo, n.i) - 1) / (2 + b.Etkinlik % 3)) AS Grup
        FROM #Bolum b
        INNER JOIN dbo.SimulasyonEtkinlikleri s ON s.KaynakNo = b.Etkinlik
        INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = s.EtkinlikID
        INNER JOIN dbo.BiletBolumleri bb ON bb.EtkinlikID = e.EtkinlikID AND bb.BolumAdi = b.Ad
        LEFT JOIN dbo.Koltuklar k ON b.KoltukluMu = 1 AND k.MekanID = e.MekanID AND b.Ad LIKE k.BlokAd + N' %'
        LEFT JOIN Sayi n ON b.KoltukluMu = 0 AND n.i <= b.Satilan
        WHERE b.Satilan > 0
    ), Sirali AS (
        SELECT y.*, z.Zar, ROW_NUMBER() OVER (PARTITION BY y.BolumID ORDER BY y.Sira * 40 + z.Zar % 1000, y.Sira, y.No) AS Kacinci
        FROM Yer y
        CROSS APPLY (SELECT CAST(CAST(HASHBYTES('MD5', y.Grup) AS BINARY(4)) AS BIGINT) AS Zar) z
    )
    SELECT s.EtkinlikID, s.BolumID, s.KoltukID, s.BirimFiyat, s.Zar, s.BaslangicTarihi, u.KullaniciID,
           DATEADD(MINUTE, -(s.Zar / 7 % (75 * 24 * 60)), CASE WHEN s.BaslangicTarihi < @Simdi THEN DATEADD(HOUR, -2, s.BaslangicTarihi) ELSE @Simdi END) AS SatisTarihi,
           CASE WHEN s.Satilan < s.Kontenjan AND s.Zar / 13 % 30 = 0 THEN N'IPTAL' ELSE N'AKTIF' END AS Durum
    INTO #Satis
    FROM Sirali s
    INNER JOIN #Kisi k ON k.OrganizatorMu = 0 AND k.No = s.Zar / 1000 % (SELECT COUNT(*) FROM #Kisi WHERE OrganizatorMu = 0)
    INNER JOIN dbo.Kullanicilar u ON u.Eposta = CONCAT('sim-', FORMAT(k.No + 1, '000'), '@example.com')
    WHERE s.Kacinci <= s.Satilan;

    INSERT INTO dbo.Biletler (EtkinlikID, BolumID, KullaniciID, KoltukID, SatisFiyati, SatisTarihi, Durum, KullanimTarihi)
    SELECT EtkinlikID, BolumID, KullaniciID, KoltukID, BirimFiyat, SatisTarihi, Durum,
           CASE WHEN Durum = N'AKTIF' AND BaslangicTarihi < @Simdi AND Zar / 11 % 12 > 0 THEN DATEADD(MINUTE, -(Zar % 40), BaslangicTarihi) END
    FROM #Satis
    ORDER BY SatisTarihi, EtkinlikID, KoltukID;

    INSERT INTO dbo.Odemeler (BiletID, Tutar, OdemeYontemi, OdemeDurumu, OdemeTarihi)
    SELECT b.BiletID, b.SatisFiyati,
           CASE WHEN b.KullaniciID % 10 < 7 THEN N'KREDI_KARTI' WHEN b.KullaniciID % 10 < 9 THEN N'BANKA_KARTI' ELSE N'HAVALE' END,
           CASE b.Durum WHEN N'IPTAL' THEN N'IADE_EDILDI' ELSE N'TAMAMLANDI' END, b.SatisTarihi
    FROM dbo.Biletler b
    INNER JOIN dbo.SimulasyonEtkinlikleri s ON s.EtkinlikID = b.EtkinlikID
    ORDER BY b.BiletID;

    COMMIT TRANSACTION;
END;
DROP TABLE IF EXISTS #Mekan, #Sira, #Kisi, #Etkinlik, #Bolum, #Satis;
GO
