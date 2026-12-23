USE EtkinlikDB;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;

/* Etkinlik tarihleri kurulum gününe göre hesaplanır; böylece örnek etkinlikler her zaman ileri tarihlidir. */
DECLARE @Bugun DATETIME2 = CAST(CAST(SYSDATETIME() AS DATE) AS DATETIME2);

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
    (N'Mehmet Arslan', 'mehmet.arslan@eposta.com.tr',        N'05352002002', N'085f61772fbab093762c69d8c9140029e568b01854ccd169dfbb7528744f9187', 3),
    (N'Elif Şahin',    'elif.sahin@eposta.com.tr',           N'05352002003', N'5e884898da28047151d0e56f8dc6292773603d0d6aabbdd62a11ef721d1542d8', 3),
    (N'Caner Aydın',   'caner.aydin@eposta.com.tr',          N'05352002004', N'6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b', 3),
    (N'Selin Karaca',  'selin.karaca@egeorganizasyon.com.tr',N'05321001004', N'd4735e3a265e16eee03f59718b9b5d03019c07d8b6c51f90da3a666eec13ab35', 2),
    (N'Kaan Yıldız',   'kaan.yildiz@arenaetkinlik.com.tr',   N'05321001005', N'4e07408562bedb8b60ce05c1decfe3ad16b72230967de01f640b7e4729b49fce', 2),
    (N'Deniz Aksoy',   'deniz.aksoy@eposta.com.tr',          N'05352002005', N'4b227777d4dd1fc61c6f884f48641d02b4d121d3fd328cb08b5531fcacdabf8a', 3),
    (N'Mert Koç',      'mert.koc@eposta.com.tr',             N'05352002006', N'ef2d127de37b942baad06145e54b0c619a1f22327b2ebbcfbec78f5564afe39d', 3),
    (N'İrem Yılmaz',   'irem.yilmaz@eposta.com.tr',          N'05352002007', N'e7f6c011776e8db7cd330b54174fd76f7d0216b612387a5ffcfb81e6f0919683', 3),
    (N'Kerem Doğan',   'kerem.dogan@eposta.com.tr',          N'05352002008', N'7902699be42c8a8e46fbbb4501726517e86b22c56a189f7625a6da49081b2451', 3),
    (N'Sude Kılıç',    'sude.kilic@eposta.com.tr',           N'05352002009', N'2c624232cdd221771294dfbb310aca000a0df6ac8b66b696d90ef06fdefb64a3', 3),
    (N'Emre Polat',    'emre.polat@eposta.com.tr',           N'05352002010', N'19581e27de7ced00ff1ce50b2047e7a567c76b1cbaebabe5ef03f7c3017bb5b7', 3);

INSERT INTO dbo.Mekanlar (MekanAdi, Sehir, Adres, Kapasite)
VALUES
    (N'Zorlu PSM Turkcell Sahnesi', N'İstanbul', N'Levazım Mah. Koru Sok. No:2 Beşiktaş/İstanbul',     2200),
    (N'KüçükÇiftlik Park',          N'İstanbul', N'Harbiye Mah. Kadırgalar Cad. No:4 Şişli/İstanbul', 17000),
    (N'ATO Congresium Ankara',      N'Ankara',   N'Söğütözü Cad. No:1/A Çankaya/Ankara',               3100),
    (N'İzmir Kültürpark Açıkhava',  N'İzmir',    N'Mimar Sinan Mah. Kültürpark İçi Konak/İzmir',       4000),
    (N'Merinos AKKM Osmangazi',     N'Bursa',    N'Santral Garaj Mah. Merinos Parkı Osmangazi/Bursa',  1650),
    (N'Aspendos Antik Tiyatro',     N'Antalya',  N'Sarıabalı Mah. Aspendos Yolu Serik/Antalya',        8500);

INSERT INTO dbo.Koltuklar (MekanID, BlokAd, SiraNo, KoltukNo)
VALUES
    (1, N'A Blok',    N'1', 1), (1, N'A Blok',    N'1', 2), (1, N'A Blok',    N'1', 3), (1, N'A Blok',    N'1', 4), (1, N'A Blok',    N'1', 5),
    (1, N'A Blok',    N'2', 1), (1, N'A Blok',    N'2', 2), (1, N'A Blok',    N'2', 3), (1, N'A Blok',    N'2', 4), (1, N'A Blok',    N'2', 5),
    (1, N'A Blok',    N'3', 1), (1, N'A Blok',    N'3', 2), (1, N'A Blok',    N'3', 3), (1, N'A Blok',    N'3', 4), (1, N'A Blok',    N'3', 5),
    (1, N'VIP Blok',  N'1', 1), (1, N'VIP Blok',  N'1', 2), (1, N'VIP Blok',  N'1', 3), (1, N'VIP Blok',  N'1', 4), (1, N'VIP Blok',  N'1', 5),
    (3, N'Salon A',   N'1', 1), (3, N'Salon A',   N'1', 2), (3, N'Salon A',   N'1', 3), (3, N'Salon A',   N'1', 4), (3, N'Salon A',   N'1', 5),
    (3, N'Salon A',   N'2', 1), (3, N'Salon A',   N'2', 2), (3, N'Salon A',   N'2', 3), (3, N'Salon A',   N'2', 4), (3, N'Salon A',   N'2', 5),
    (3, N'Balkon',    N'1', 1), (3, N'Balkon',    N'1', 2), (3, N'Balkon',    N'1', 3), (3, N'Balkon',    N'1', 4), (3, N'Balkon',    N'1', 5),
    (3, N'Balkon',    N'2', 1), (3, N'Balkon',    N'2', 2), (3, N'Balkon',    N'2', 3), (3, N'Balkon',    N'2', 4), (3, N'Balkon',    N'2', 5),
    (4, N'Tribün A',  N'1', 1), (4, N'Tribün A',  N'1', 2), (4, N'Tribün A',  N'1', 3), (4, N'Tribün A',  N'1', 4), (4, N'Tribün A',  N'1', 5),
    (4, N'Tribün A',  N'2', 1), (4, N'Tribün A',  N'2', 2), (4, N'Tribün A',  N'2', 3), (4, N'Tribün A',  N'2', 4), (4, N'Tribün A',  N'2', 5),
    (4, N'Tribün A',  N'3', 1), (4, N'Tribün A',  N'3', 2), (4, N'Tribün A',  N'3', 3), (4, N'Tribün A',  N'3', 4), (4, N'Tribün A',  N'3', 5),
    (5, N'Ana Salon', N'1', 1), (5, N'Ana Salon', N'1', 2), (5, N'Ana Salon', N'1', 3), (5, N'Ana Salon', N'1', 4), (5, N'Ana Salon', N'1', 5),
    (5, N'Ana Salon', N'2', 1), (5, N'Ana Salon', N'2', 2), (5, N'Ana Salon', N'2', 3), (5, N'Ana Salon', N'2', 4), (5, N'Ana Salon', N'2', 5),
    (6, N'Protokol',  N'1', 1), (6, N'Protokol',  N'1', 2), (6, N'Protokol',  N'1', 3), (6, N'Protokol',  N'1', 4), (6, N'Protokol',  N'1', 5),
    (6, N'Protokol',  N'2', 1), (6, N'Protokol',  N'2', 2), (6, N'Protokol',  N'2', 3), (6, N'Protokol',  N'2', 4), (6, N'Protokol',  N'2', 5);

INSERT INTO dbo.EtkinlikKategorileri (KategoriAd)
VALUES
    (N'Konser'),
    (N'Tiyatro'),
    (N'Festival'),
    (N'Stand-Up'),
    (N'Teknoloji Zirvesi'),
    (N'Klasik Müzik ve Opera'),
    (N'E-Spor Turnuvası');

INSERT INTO dbo.Etkinlikler
    (EtkinlikAd, KategoriID, MekanID, OrganizatorID, BaslangicTarihi, BitisTarihi, SatisTipi, Durum)
VALUES
    (N'Mor ve Ötesi Senfonik Konser',  1, 1, 2, DATEADD(MINUTE, 1260, DATEADD(DAY, 25, @Bugun)), DATEADD(MINUTE, 1425, DATEADD(DAY, 25, @Bugun)), N'KARMA',     N'AKTIF'),
    (N'Hamlet Tiyatro Gösterisi',      2, 1, 2, DATEADD(MINUTE, 1230, DATEADD(DAY, 43, @Bugun)), DATEADD(MINUTE, 1380, DATEADD(DAY, 43, @Bugun)), N'NUMARALI',  N'AKTIF'),
    (N'İstanbul Yaz Müzik Festivali',  3, 2, 3, DATEADD(MINUTE, 900, DATEADD(DAY, 60, @Bugun)), DATEADD(MINUTE, 1439, DATEADD(DAY, 60, @Bugun)), N'KONTENJAN', N'AKTIF'),
    (N'Cem Yılmaz Stand-Up Özel',      4, 3, 3, DATEADD(MINUTE, 1260, DATEADD(DAY, 81, @Bugun)), DATEADD(MINUTE, 1395, DATEADD(DAY, 81, @Bugun)), N'NUMARALI',  N'AKTIF'),
    (N'Yapay Zeka ve Ağ Zirvesi',      5, 3, 2, DATEADD(MINUTE, 570, DATEADD(DAY, 102, @Bugun)), DATEADD(MINUTE, 1050, DATEADD(DAY, 102, @Bugun)), N'NUMARALI',  N'AKTIF'),
    (N'Tarkan İzmir Açıkhava Konseri', 1, 4, 8, DATEADD(MINUTE, 1260, DATEADD(DAY, 88, @Bugun)), DATEADD(MINUTE, 1430, DATEADD(DAY, 88, @Bugun)), N'KARMA',     N'AKTIF'),
    (N'Kuğu Gölü Bale ve Senfoni',     6, 6, 8, DATEADD(MINUTE, 1230, DATEADD(DAY, 95, @Bugun)), DATEADD(MINUTE, 1380, DATEADD(DAY, 95, @Bugun)), N'NUMARALI',  N'AKTIF'),
    (N'Bursa Gençlik Rock Festivali',  3, 5, 9, DATEADD(MINUTE, 1020, DATEADD(DAY, 109, @Bugun)), DATEADD(MINUTE, 1410, DATEADD(DAY, 109, @Bugun)), N'KARMA',     N'AKTIF'),
    (N'Valorant Türkiye Büyük Finali', 7, 3, 9, '2026-05-15 14:00:00', '2026-05-15 21:00:00', N'NUMARALI',  N'BITTI'),
    (N'Kış Caz Akşamları Özel',        1, 5, 8, DATEADD(MINUTE, 1200, DATEADD(DAY, 144, @Bugun)), DATEADD(MINUTE, 1350, DATEADD(DAY, 144, @Bugun)), N'KONTENJAN', N'IPTAL');

INSERT INTO dbo.BiletBolumleri
    (EtkinlikID, BolumAdi, KoltukluMu, BirimFiyat, ToplamKontenjan, KalanKontenjan)
VALUES
    (1,  N'A Blok Tribün',          1, 1250.00,  15,  10),
    (1,  N'VIP Blok Protokol',      1, 2500.00,   5,   3),
    (1,  N'Sahne Önü Ayakta',       0,  850.00,  50,  47),
    (2,  N'A Blok Salon',           1,  600.00,  15,  12),
    (2,  N'VIP Blok Loca',          1, 1100.00,   5,   4),
    (3,  N'Genel Giriş',            0,  750.00, 200, 197),
    (3,  N'Sahne Önü VIP',          0, 1500.00,  40,  39),
    (3,  N'Backstage Meet & Greet', 0, 3500.00,   2,   1),
    (4,  N'Salon A Numaralı',       1, 1800.00,  10,   7),
    (5,  N'Salon A Konferans',      1,  500.00,  10,  10),
    (4,  N'Balkon Ön Sıra',         1, 1350.00,  10,   9),
    (6,  N'Tribün A Numaralı',      1, 1600.00,  15,  12),
    (6,  N'Çim Alan Ayakta',        0,  950.00, 120, 118),
    (7,  N'Protokol Antik Sahne',   1, 2200.00,  10,   0),
    (8,  N'Ana Salon Numaralı',     1,  900.00,  10,   8),
    (8,  N'Avlu Ayakta Genel',      0,  550.00,  80,  78),
    (9,  N'Salon A Arena',          1,  450.00,  10,   8),
    (9,  N'Balkon Seyirci',         1,  300.00,  10,   9),
    (10, N'Kış Bahçesi Genel',      0,  700.00,  60,  60),
    (5,  N'Balkon Öğrenci',         1,  250.00,  10,  10);

INSERT INTO dbo.Biletler
    (EtkinlikID, BolumID, KullaniciID, KoltukID, SatisFiyati, SatisTarihi, Durum)
VALUES
    (1, 1,  4,    1, 1250.00, '2026-06-01 14:15:00', N'AKTIF'),
    (1, 1,  5,    2, 1250.00, '2026-06-01 14:20:00', N'AKTIF'),
    (1, 1,  6,    3, 1250.00, '2026-06-02 11:05:00', N'IPTAL'),
    (1, 2,  7,   16, 2500.00, '2026-06-03 18:30:00', N'AKTIF'),
    (1, 3,  4, NULL,  850.00, '2026-06-04 09:45:00', N'AKTIF'),
    (2, 4,  5,    1,  600.00, '2026-06-05 16:10:00', N'AKTIF'),
    (3, 6,  6, NULL,  750.00, '2026-06-06 12:00:00', N'AKTIF'),
    (3, 8,  7, NULL, 3500.00, '2026-06-06 12:30:00', N'AKTIF'),
    (4, 9,  4,   21, 1800.00, '2026-06-07 20:00:00', N'AKTIF'),
    (1, 1, 10,    4, 1250.00, '2026-06-08 10:15:00', N'AKTIF'),
    (1, 1, 11,    5, 1250.00, '2026-06-08 10:25:00', N'AKTIF'),
    (1, 1, 12,    6, 1250.00, '2026-06-08 11:40:00', N'AKTIF'),
    (1, 2, 13,   17, 2500.00, '2026-06-09 13:10:00', N'AKTIF'),
    (1, 3, 14, NULL,  850.00, '2026-06-09 15:20:00', N'AKTIF'),
    (1, 3, 15, NULL,  850.00, '2026-06-10 09:05:00', N'AKTIF'),
    (2, 4, 10,    2,  600.00, '2026-06-10 14:50:00', N'AKTIF'),
    (2, 4, 11,    6,  600.00, '2026-06-11 11:30:00', N'AKTIF'),
    (2, 5, 12,   18, 1100.00, '2026-06-11 17:45:00', N'AKTIF'),
    (3, 6, 13, NULL,  750.00, '2026-06-12 10:00:00', N'AKTIF'),
    (3, 6, 14, NULL,  750.00, '2026-06-12 10:12:00', N'AKTIF'),
    (3, 7, 15, NULL, 1500.00, '2026-06-12 18:22:00', N'AKTIF'),
    (4, 9,  5,   22, 1800.00, '2026-06-13 12:15:00', N'AKTIF'),
    (4, 9,  6,   23, 1800.00, '2026-06-13 12:20:00', N'AKTIF'),
    (4, 9,  7,   24, 1800.00, '2026-06-13 12:45:00', N'IPTAL'),
    (4, 11, 10,  31, 1350.00, '2026-06-14 09:30:00', N'AKTIF'),
    (6, 12, 11,  41, 1600.00, '2026-06-14 14:10:00', N'AKTIF'),
    (6, 12, 12,  42, 1600.00, '2026-06-14 14:15:00', N'AKTIF'),
    (6, 12, 13,  43, 1600.00, '2026-06-15 11:00:00', N'AKTIF'),
    (6, 12, 14,  44, 1600.00, '2026-06-15 11:25:00', N'IPTAL'),
    (6, 13, 15, NULL, 950.00, '2026-06-15 16:40:00', N'AKTIF'),
    (6, 13,  4, NULL, 950.00, '2026-06-16 10:05:00', N'AKTIF'),
    (7, 14,  5,  66, 2200.00, '2026-06-16 13:50:00', N'AKTIF'),
    (7, 14,  6,  67, 2200.00, '2026-06-16 14:00:00', N'AKTIF'),
    (7, 14, 10,  68, 2200.00, '2026-06-17 09:15:00', N'AKTIF'),
    (8, 15, 11,  56,  900.00, '2026-06-17 15:20:00', N'AKTIF'),
    (8, 15, 12,  57,  900.00, '2026-06-17 15:30:00', N'AKTIF'),
    (8, 16, 13, NULL, 550.00, '2026-06-18 11:10:00', N'AKTIF'),
    (8, 16, 14, NULL, 550.00, '2026-06-18 11:25:00', N'AKTIF'),
    (8, 16, 15, NULL, 550.00, '2026-06-18 11:40:00', N'IPTAL'),
    (9, 17,  4,  25,  450.00, '2026-05-01 18:00:00', N'AKTIF'),
    (9, 17,  7,  26,  450.00, '2026-05-02 19:15:00', N'AKTIF'),
    (9, 18, 11,  32,  300.00, '2026-05-03 20:30:00', N'AKTIF'),
    (7, 14, 11,  69, 2200.00, '2026-06-18 14:00:00', N'AKTIF'),
    (7, 14, 12,  70, 2200.00, '2026-06-18 14:10:00', N'AKTIF'),
    (7, 14, 13,  71, 2200.00, '2026-06-18 14:20:00', N'AKTIF'),
    (7, 14, 14,  72, 2200.00, '2026-06-18 14:30:00', N'AKTIF'),
    (7, 14, 15,  73, 2200.00, '2026-06-18 14:40:00', N'AKTIF'),
    (7, 14,  4,  74, 2200.00, '2026-06-18 14:50:00', N'AKTIF'),
    (7, 14,  7,  75, 2200.00, '2026-06-18 15:00:00', N'AKTIF');

INSERT INTO dbo.Odemeler
    (BiletID, Tutar, OdemeYontemi, OdemeDurumu, OdemeTarihi)
VALUES
    ( 1, 1250.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-01 14:15:02'),
    ( 2, 1250.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-01 14:20:03'),
    ( 3, 1250.00, N'KREDI_KARTI', N'IADE_EDILDI', '2026-06-02 15:40:00'),
    ( 4, 2500.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-03 18:30:02'),
    ( 5,  850.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-04 09:45:10'),
    ( 6,  600.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-05 16:10:02'),
    ( 7,  750.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-06 12:00:04'),
    ( 8, 3500.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-06 12:30:02'),
    ( 9, 1800.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-07 20:00:03'),
    (10, 1250.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-08 10:15:02'),
    (11, 1250.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-08 10:25:04'),
    (12, 1250.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-08 11:40:09'),
    (13, 2500.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-09 13:10:03'),
    (14,  850.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-09 15:20:02'),
    (15,  850.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-10 09:05:05'),
    (16,  600.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-10 14:50:02'),
    (17,  600.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-11 11:30:07'),
    (18, 1100.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-11 17:45:03'),
    (19,  750.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-12 10:00:02'),
    (20,  750.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-12 10:12:03'),
    (21, 1500.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-12 18:22:02'),
    (22, 1800.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-13 12:15:04'),
    (23, 1800.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-13 12:20:02'),
    (24, 1800.00, N'KREDI_KARTI', N'IADE_EDILDI', '2026-06-13 15:00:00'),
    (25, 1350.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-14 09:30:06'),
    (26, 1600.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-14 14:10:03'),
    (27, 1600.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-14 14:15:02'),
    (28, 1600.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-15 11:00:04'),
    (29, 1600.00, N'BANKA_KARTI', N'IADE_EDILDI', '2026-06-15 14:10:00'),
    (30,  950.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-15 16:40:05'),
    (31,  950.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-16 10:05:02'),
    (32, 2200.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-16 13:50:03'),
    (33, 2200.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-16 14:00:02'),
    (34, 2200.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-17 09:15:04'),
    (35,  900.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-17 15:20:03'),
    (36,  900.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-17 15:30:02'),
    (37,  550.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-18 11:10:08'),
    (38,  550.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-18 11:25:03'),
    (39,  550.00, N'BANKA_KARTI', N'IADE_EDILDI', '2026-06-18 14:00:00'),
    (40,  450.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-05-01 18:00:02'),
    (41,  450.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-05-02 19:15:03'),
    (42,  300.00, N'HAVALE',      N'TAMAMLANDI',  '2026-05-03 20:30:05'),
    (43, 2200.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-18 14:00:02'),
    (44, 2200.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-18 14:10:03'),
    (45, 2200.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-18 14:20:05'),
    (46, 2200.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-18 14:30:02'),
    (47, 2200.00, N'KREDI_KARTI', N'TAMAMLANDI',  '2026-06-18 14:40:04'),
    (48, 2200.00, N'BANKA_KARTI', N'TAMAMLANDI',  '2026-06-18 14:50:02'),
    (49, 2200.00, N'HAVALE',      N'TAMAMLANDI',  '2026-06-18 15:00:06');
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
    CASE
        WHEN e.Durum = N'AKTIF' AND e.BitisTarihi < SYSDATETIME() THEN N'BITTI'
        ELSE e.Durum
    END AS Durum,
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
