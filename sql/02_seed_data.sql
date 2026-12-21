USE EtkinlikBiletDB;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;

INSERT INTO dbo.Roller (RolAdi)
VALUES
    (N'ADMIN'),
    (N'ORGANIZATOR'),
    (N'MUSTERI');

INSERT INTO dbo.Kullanicilar (AdSoyad, Eposta, Tel, SifreHash, RolID)
VALUES
    (N'Eren Kaya',     'eren.kaya@etkinlikbilet.com.tr',     N'05321001001', N'8c6976e5b5410415bde908bd4dee15dfb167a9c873fc4bb8a81f6f2ab448a918', 1),
    (N'Zeynep Demir',  'zeynep.demir@kultursanat.com.tr',    N'05321001002', N'2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824', 2),
    (N'Burak Öztürk',  'burak.ozturk@sahneorg.com.tr',       N'05321001003', N'486ea46224d1bb4fb680f34f7c9ad96a8f24ec88be73ea8e5a6c65260e9cb8a7', 2),
    (N'Ayşe Çelik',    'ayse.celik@eposta.com.tr',           N'05352002001', N'9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08', 3),
    (N'Mehmet Arslan', 'mehmet.arslan@eposta.com.tr',        N'05352002002', N'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 3),
    (N'Elif Şahin',    'elif.sahin@eposta.com.tr',           N'05352002003', N'5e884898da28047151d0e56f8dc6292773603d0d6aabbdd62a11ef721d1542d8', 3),
    (N'Caner Aydın',   'caner.aydin@eposta.com.tr',          N'05352002004', N'6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b', 3);

INSERT INTO dbo.Mekanlar (MekanAdi, Sehir, Adres, Kapasite)
VALUES
    (N'Zorlu PSM Turkcell Sahnesi', N'İstanbul', N'Levazım Mah. Koru Sok. No:2 Beşiktaş/İstanbul',     2200),
    (N'KüçükÇiftlik Park',          N'İstanbul', N'Harbiye Mah. Kadırgalar Cad. No:4 Şişli/İstanbul', 17000),
    (N'ATO Congresium Ankara',      N'Ankara',   N'Söğütözü Cad. No:1/A Çankaya/Ankara',               3100);

INSERT INTO dbo.Koltuklar (MekanID, BlokAd, SiraNo, KoltukNo)
VALUES
    (1, N'A Blok',   N'1', 1), (1, N'A Blok',   N'1', 2), (1, N'A Blok',   N'1', 3), (1, N'A Blok',   N'1', 4), (1, N'A Blok',   N'1', 5),
    (1, N'A Blok',   N'2', 1), (1, N'A Blok',   N'2', 2), (1, N'A Blok',   N'2', 3), (1, N'A Blok',   N'2', 4), (1, N'A Blok',   N'2', 5),
    (1, N'A Blok',   N'3', 1), (1, N'A Blok',   N'3', 2), (1, N'A Blok',   N'3', 3), (1, N'A Blok',   N'3', 4), (1, N'A Blok',   N'3', 5),
    (1, N'VIP Blok', N'1', 1), (1, N'VIP Blok', N'1', 2), (1, N'VIP Blok', N'1', 3), (1, N'VIP Blok', N'1', 4), (1, N'VIP Blok', N'1', 5),
    (3, N'Salon A',  N'1', 1), (3, N'Salon A',  N'1', 2), (3, N'Salon A',  N'1', 3), (3, N'Salon A',  N'1', 4), (3, N'Salon A',  N'1', 5),
    (3, N'Salon A',  N'2', 1), (3, N'Salon A',  N'2', 2), (3, N'Salon A',  N'2', 3), (3, N'Salon A',  N'2', 4), (3, N'Salon A',  N'2', 5);

INSERT INTO dbo.EtkinlikKategorileri (KategoriAd)
VALUES
    (N'Konser'),
    (N'Tiyatro'),
    (N'Festival'),
    (N'Stand-Up'),
    (N'Teknoloji Zirvesi');

INSERT INTO dbo.Etkinlikler
    (EtkinlikAd, KategoriID, MekanID, OrganizatorID, BaslangicTarihi, BitisTarihi, SatisTipi, Durum)
VALUES
    (N'Mor ve Ötesi Senfonik Konser', 1, 1, 2, '2026-07-18 21:00:00', '2026-07-18 23:45:00', N'KARMA',     N'AKTIF'),
    (N'Hamlet Tiyatro Gösterisi',     2, 1, 2, '2026-08-05 20:30:00', '2026-08-05 23:00:00', N'NUMARALI',  N'AKTIF'),
    (N'İstanbul Yaz Müzik Festivali', 3, 2, 3, '2026-08-22 15:00:00', '2026-08-22 23:59:00', N'KONTENJAN', N'AKTIF'),
    (N'Cem Yılmaz Stand-Up Özel',     4, 3, 3, '2026-09-12 21:00:00', '2026-09-12 23:15:00', N'NUMARALI',  N'AKTIF'),
    (N'Yapay Zeka ve Ağ Zirvesi',     5, 3, 2, '2026-10-03 09:30:00', '2026-10-03 17:30:00', N'NUMARALI',  N'AKTIF');

INSERT INTO dbo.BiletBolumleri
    (EtkinlikID, BolumAdi, KoltukluMu, BirimFiyat, ToplamKontenjan, KalanKontenjan)
VALUES
    (1, N'A Blok Tribün',          1, 1250.00,  15,  13),
    (1, N'VIP Blok Protokol',      1, 2500.00,   5,   4),
    (1, N'Sahne Önü Ayakta',       0,  850.00,  50,  49),
    (2, N'A Blok Salon',           1,  600.00,  15,  14),
    (2, N'VIP Blok Loca',          1, 1100.00,   5,   5),
    (3, N'Genel Giriş',            0,  750.00, 200, 199),
    (3, N'Sahne Önü VIP',          0, 1500.00,  40,  40),
    (3, N'Backstage Meet & Greet', 0, 3500.00,   2,   1),
    (4, N'Salon A Numaralı',       1, 1800.00,  10,   9),
    (5, N'Salon A Konferans',      1,  500.00,  10,  10);

INSERT INTO dbo.Biletler
    (EtkinlikID, BolumID, KullaniciID, KoltukID, SatisFiyati, SatisTarihi, Durum)
VALUES
    (1, 1, 4,  1, 1250.00, '2026-06-01 14:15:00', N'AKTIF'),
    (1, 1, 5,  2, 1250.00, '2026-06-01 14:20:00', N'AKTIF'),
    (1, 1, 6,  3, 1250.00, '2026-06-02 11:05:00', N'IPTAL'),
    (1, 2, 7, 16, 2500.00, '2026-06-03 18:30:00', N'AKTIF'),
    (1, 3, 4, NULL, 850.00, '2026-06-04 09:45:00', N'AKTIF'),
    (2, 4, 5,  1,  600.00, '2026-06-05 16:10:00', N'AKTIF'),
    (3, 6, 6, NULL,  750.00, '2026-06-06 12:00:00', N'AKTIF'),
    (3, 8, 7, NULL, 3500.00, '2026-06-06 12:30:00', N'AKTIF'),
    (4, 9, 4, 21, 1800.00, '2026-06-07 20:00:00', N'AKTIF');

INSERT INTO dbo.Odemeler
    (BiletID, Tutar, OdemeYontemi, OdemeDurumu, OdemeTarihi)
VALUES
    (1, 1250.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-01 14:15:02'),
    (2, 1250.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-01 14:20:03'),
    (3, 1250.00, N'KREDI_KARTI', N'IADE_EDILDI', '2026-06-02 15:40:00'),
    (4, 2500.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-03 18:30:02'),
    (5,  850.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-04 09:45:10'),
    (6,  600.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-05 16:10:02'),
    (7,  750.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-06 12:00:04'),
    (8, 3500.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-06 12:30:02'),
    (9, 1800.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-07 20:00:03');
GO

CREATE OR ALTER VIEW dbo.vw_EtkinlikRaporu
AS
WITH BolumOzet AS (
    SELECT
        bb.EtkinlikID,
        SUM(bb.ToplamKontenjan) AS ToplamKontenjan,
        SUM(bb.KalanKontenjan)  AS KalanKontenjan
    FROM dbo.BiletBolumleri bb
    GROUP BY bb.EtkinlikID
),
BiletOzet AS (
    SELECT
        b.EtkinlikID,
        SUM(CASE WHEN b.Durum = N'AKTIF' THEN 1 ELSE 0 END) AS SatilanBiletAdedi,
        SUM(CASE WHEN b.Durum = N'IPTAL' THEN 1 ELSE 0 END) AS IptalBiletAdedi,
        SUM(CASE WHEN b.Durum = N'AKTIF' THEN b.SatisFiyati ELSE CAST(0.00 AS DECIMAL(12,2)) END) AS ToplamCiro
    FROM dbo.Biletler b
    GROUP BY b.EtkinlikID
)
SELECT
    e.EtkinlikID,
    e.EtkinlikAd,
    ek.KategoriAd,
    m.MekanAdi,
    m.Sehir,
    u.AdSoyad AS OrganizatorAdSoyad,
    e.SatisTipi,
    e.BaslangicTarihi,
    e.Durum,
    ISNULL(bo.ToplamKontenjan, 0)   AS ToplamKontenjan,
    ISNULL(bo.KalanKontenjan, 0)    AS KalanKontenjan,
    ISNULL(bi.SatilanBiletAdedi, 0) AS SatilanBiletAdedi,
    ISNULL(bi.IptalBiletAdedi, 0)   AS IptalBiletAdedi,
    CAST(
        CASE
            WHEN ISNULL(bo.ToplamKontenjan, 0) > 0
            THEN (CAST(ISNULL(bi.SatilanBiletAdedi, 0) AS DECIMAL(10,2)) * 100.0)
                 / CAST(bo.ToplamKontenjan AS DECIMAL(10,2))
            ELSE 0.00
        END
        AS DECIMAL(5,2)
    ) AS DolulukOraniYuzde,
    CAST(ISNULL(bi.ToplamCiro, 0.00) AS DECIMAL(12,2)) AS ToplamCiro
FROM dbo.Etkinlikler e
INNER JOIN dbo.EtkinlikKategorileri ek ON ek.KategoriID = e.KategoriID
INNER JOIN dbo.Mekanlar m              ON m.MekanID = e.MekanID
INNER JOIN dbo.Kullanicilar u          ON u.KullaniciID = e.OrganizatorID
LEFT JOIN BolumOzet bo                 ON bo.EtkinlikID = e.EtkinlikID
LEFT JOIN BiletOzet bi                 ON bi.EtkinlikID = e.EtkinlikID;
