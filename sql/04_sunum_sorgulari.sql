USE EtkinlikBiletDB;
GO

SET QUOTED_IDENTIFIER ON;
GO

/* ============================================================================
   ETKİNLİK VE BİLET SATIŞ / KONTENJAN YÖNETİM SİSTEMİ
   04_sunum_sorgulari.sql — Sözlü Sunum ve Ders Savunması Sorgu Rehberi
   Not: Bu dosyadaki ilk 9 sorgu tamamen salt-okunur (SELECT) sorgulardır;
   10. bölümdeki işlem (SP/Trigger) demoları ise ROLLBACK veya TRY/CATCH ile
   veritabanı başlangıç verilerini bozmadan güvenle çalıştırılabilir.
============================================================================ */

/* ----------------------------------------------------------------------------
   SORGU 1: 4 Tablolu INNER JOIN
   Konu: Etkinlikleri kategorisi, mekanı ve organizatör kullanıcı bilgisiyle
   birlikte listeleme.
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 2: LEFT JOIN + IS NULL ile Boş Koltukları Bulma
   Konu: Etkinlik 1'de (Mor ve Ötesi Senfonik Konser - Zorlu PSM) henüz aktif
   satışı bulunmayan BOŞ koltukların listesi.
   Önemli Savunma Noktası: KoltukID = 3 daha önce satılıp Durum = N'IPTAL'
   olduğu için JOIN koşulundaki (b.Durum <> N'IPTAL') sayesinde tekrar boş
   koltuklar arasında listelenir!
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 3: LEFT JOIN + IS NULL ile Hiç Bilet Satılmamış Etkinlikleri Bulma
   Konu: INNER JOIN kullanılsaydı hiç bileti olmayan etkinlikler sonuçtan
   düşerdi; LEFT JOIN + WHERE b.BiletID IS NULL ile henüz aktif satışı olmayan
   "Yapay Zeka ve Ağ Zirvesi" etkinliği yakalanır.
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 4: GROUP BY + COUNT + SUM (Kategori Bazında Satış ve Ciro Analizi)
   Konu: Tüm kategorileri (satışı olmayanlar dahil) aktif bilet adedi ve
   toplam ciroya göre özetleme.
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 5: GROUP BY + HAVING (WHERE ile HAVING Arasındaki Fark)
   Konu: WHERE satırları gruplamadan ÖNCE filtreler (b.Durum = N'AKTIF'),
   HAVING ise gruplama ve toplama fonksiyonlarından SONRA filtreler
   (Toplam cirosu 1500 TL üzerinde olan etkinlikler).
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 6: SUBQUERY (Alt Sorgu)
   Konu: Sistemdeki ortalama aktif bilet satış fiyatının üzerinde fiyata
   bilet satın alan müşterileri listeleme.
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 7: 1:1 İlişki (Biletler <-> Odemeler) ve İade Takip Raporu
   Konu: Odemeler.BiletID üzerindeki UNIQUE + FOREIGN KEY kısıtı ile kurulan
   bire-bir ilişki üzerinden tüm ödeme ve iade hareketlerini görüntüleme.
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 8: Raporlama Görünümü (VIEW) Kullanımı
   Konu: Kartezyen çarpım (fan-out) hatasını önleyen CTE tabanlı
   dbo.vw_EtkinlikRaporu görünümünden ciro sıralı özet çekme.
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 9: CASE WHEN ile Bölüm Bazında Hibrit Satış Tipi ve Kontenjan Alarm Analizi
   Konu: Numaralı / Kontenjanlı bölümleri ve kritik kontenjan seviyesini
   koşullu ifadelerle sınıflandırma.
---------------------------------------------------------------------------- */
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
GO

/* ----------------------------------------------------------------------------
   SORGU 10: Stored Procedure, Trigger ve Kısıtların Güvenli TRY/CATCH Demoları
   Not: İlk iki demo zaten iş kuralı hatası fırlatarak işlemi engeller.
   Üçüncü demo ise örnek satış + iptal döngüsünü yorum satırı içinde gösterir.
---------------------------------------------------------------------------- */

-- Demo 10A: Aynı etkinlikte zaten satılmış aktif bir koltuğu (Etkinlik 1, KoltukID = 1) tekrar alma denemesi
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
GO

-- Demo 10B: Yanlış bloktan koltuk seçme denemesi (A Blok bölümüne VIP Blok KoltukID = 17 gönderme)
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
GO

/*
-- Demo 10C (İsteğe Bağlı Canlı Gösterim): İptal edilmiş KoltukID = 3'ü satın alıp tekrar iptal etme:
EXEC dbo.sp_BiletSatinAl @EtkinlikID = 1, @BolumID = 1, @KullaniciID = 4, @KoltukID = 3, @OdemeYontemi = N'BANKA_KARTI';
-- Yeni oluşan BiletID değerini kullanarak iptal ve kontenjan iadesi:
-- EXEC dbo.sp_BiletIptal @BiletID = 10;
*/
