USE EtkinlikBiletDB;
SET QUOTED_IDENTIFIER ON;

SELECT
    e.EtkinlikID,
    e.EtkinlikAd,
    ek.KategoriAd,
    m.MekanAdi,
    m.Sehir,
    u.AdSoyad AS Organizator,
    e.SatisTipi,
    e.BaslangicTarihi,
    e.Durum
FROM dbo.Etkinlikler e
INNER JOIN dbo.EtkinlikKategorileri ek ON ek.KategoriID = e.KategoriID
INNER JOIN dbo.Mekanlar m              ON m.MekanID    = e.MekanID
INNER JOIN dbo.Kullanicilar u          ON u.KullaniciID = e.OrganizatorID
ORDER BY e.BaslangicTarihi;

SELECT
    k.KoltukID,
    k.BlokAd,
    k.SiraNo,
    k.KoltukNo
FROM dbo.Etkinlikler e
INNER JOIN dbo.Koltuklar k ON k.MekanID = e.MekanID
LEFT JOIN dbo.Biletler b
    ON b.EtkinlikID = e.EtkinlikID
   AND b.KoltukID   = k.KoltukID
   AND b.Durum     <> N'IPTAL'
WHERE e.EtkinlikID = 1
  AND b.BiletID IS NULL
ORDER BY k.BlokAd, k.SiraNo, k.KoltukNo;

SELECT
    e.EtkinlikID,
    e.EtkinlikAd,
    m.MekanAdi,
    m.Sehir,
    e.BaslangicTarihi
FROM dbo.Etkinlikler e
INNER JOIN dbo.Mekanlar m ON m.MekanID = e.MekanID
LEFT JOIN dbo.Biletler b
    ON b.EtkinlikID = e.EtkinlikID
   AND b.Durum      = N'AKTIF'
WHERE b.BiletID IS NULL;

SELECT
    ek.KategoriID,
    ek.KategoriAd,
    COUNT(DISTINCT e.EtkinlikID) AS EtkinlikSayisi,
    COUNT(b.BiletID)             AS AktifBiletSayisi,
    ISNULL(SUM(b.SatisFiyati), 0.00) AS KategoriToplamCiro
FROM dbo.EtkinlikKategorileri ek
LEFT JOIN dbo.Etkinlikler e ON e.KategoriID = ek.KategoriID
LEFT JOIN dbo.Biletler b    ON b.EtkinlikID = e.EtkinlikID AND b.Durum = N'AKTIF'
GROUP BY ek.KategoriID, ek.KategoriAd
ORDER BY KategoriToplamCiro DESC;

SELECT
    e.EtkinlikID,
    e.EtkinlikAd,
    COUNT(b.BiletID)   AS SatilanAktifBilet,
    SUM(b.SatisFiyati) AS EtkinlikCirosu
FROM dbo.Etkinlikler e
INNER JOIN dbo.Biletler b ON b.EtkinlikID = e.EtkinlikID
WHERE b.Durum = N'AKTIF'
GROUP BY e.EtkinlikID, e.EtkinlikAd
HAVING SUM(b.SatisFiyati) > 1500.00
ORDER BY EtkinlikCirosu DESC;

SELECT
    b.BiletID,
    u.AdSoyad AS MusteriAdSoyad,
    e.EtkinlikAd,
    bb.BolumAdi,
    b.SatisFiyati,
    CAST((SELECT AVG(SatisFiyati) FROM dbo.Biletler WHERE Durum = N'AKTIF') AS DECIMAL(10,2)) AS SistemOrtalamaFiyat
FROM dbo.Biletler b
INNER JOIN dbo.Kullanicilar u    ON u.KullaniciID = b.KullaniciID
INNER JOIN dbo.Etkinlikler e     ON e.EtkinlikID  = b.EtkinlikID
INNER JOIN dbo.BiletBolumleri bb ON bb.BolumID    = b.BolumID
WHERE b.Durum = N'AKTIF'
  AND b.SatisFiyati > (
      SELECT AVG(b2.SatisFiyati)
      FROM dbo.Biletler b2
      WHERE b2.Durum = N'AKTIF'
  )
ORDER BY b.SatisFiyati DESC;

SELECT
    b.BiletID,
    b.BiletKodu,
    u.AdSoyad AS Musteri,
    e.EtkinlikAd,
    bb.BolumAdi,
    ISNULL(k.BlokAd + N' Sıra:' + k.SiraNo + N' No:' + CAST(k.KoltukNo AS NVARCHAR(10)), N'Kontenjan (Ayakta)') AS KoltukBilgisi,
    b.Durum AS BiletDurumu,
    o.Tutar,
    o.OdemeYontemi,
    o.OdemeDurumu,
    o.OdemeTarihi
FROM dbo.Biletler b
INNER JOIN dbo.Odemeler o        ON o.BiletID     = b.BiletID
INNER JOIN dbo.Kullanicilar u    ON u.KullaniciID = b.KullaniciID
INNER JOIN dbo.Etkinlikler e     ON e.EtkinlikID  = b.EtkinlikID
INNER JOIN dbo.BiletBolumleri bb ON bb.BolumID    = b.BolumID
LEFT JOIN dbo.Koltuklar k        ON k.KoltukID    = b.KoltukID
ORDER BY b.BiletID;

SELECT
    EtkinlikID,
    EtkinlikAd,
    KategoriAd,
    MekanAdi,
    SatisTipi,
    ToplamKontenjan,
    KalanKontenjan,
    SatilanBiletAdedi,
    IptalBiletAdedi,
    DolulukOraniYuzde,
    ToplamCiro
FROM dbo.vw_EtkinlikRaporu
ORDER BY ToplamCiro DESC, EtkinlikID ASC;

SELECT
    e.EtkinlikAd,
    bb.BolumID,
    bb.BolumAdi,
    CASE WHEN bb.KoltukluMu = 1 THEN N'Numaralı Koltuk' ELSE N'Kontenjanlı Ayakta' END AS BolumTipi,
    bb.BirimFiyat,
    bb.ToplamKontenjan,
    bb.KalanKontenjan,
    CASE
        WHEN bb.KalanKontenjan = 0 THEN N'TÜKENDİ'
        WHEN bb.KalanKontenjan <= 2 THEN N'SON BİLETLER (KRİTİK)'
        WHEN CAST(bb.KalanKontenjan AS DECIMAL(10,2)) / bb.ToplamKontenjan < 0.25 THEN N'HIZLA TÜKENİYOR'
        ELSE N'SATIŞTA'
    END AS KontenjanDurumu
FROM dbo.BiletBolumleri bb
INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = bb.EtkinlikID
ORDER BY bb.KalanKontenjan ASC, e.EtkinlikID ASC;

BEGIN TRY
    EXEC dbo.sp_BiletSatinAl
        @EtkinlikID   = 1,
        @BolumID      = 1,
        @KullaniciID  = 5,
        @KoltukID     = 1,
        @OdemeYontemi = N'KREDI_KARTI';
END TRY
BEGIN CATCH
    SELECT
        ERROR_NUMBER()  AS HataKodu,
        ERROR_MESSAGE() AS YakalananIsKuraliHatasi;
END CATCH;

BEGIN TRY
    EXEC dbo.sp_BiletSatinAl
        @EtkinlikID   = 1,
        @BolumID      = 1,
        @KullaniciID  = 5,
        @KoltukID     = 17,
        @OdemeYontemi = N'KREDI_KARTI';
END TRY
BEGIN CATCH
    SELECT
        ERROR_NUMBER()  AS HataKodu,
        ERROR_MESSAGE() AS YakalananBlokUyumsuzlukHatasi;
END CATCH;
