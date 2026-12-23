USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

/* =========================================================
   08_etkinlik_icerigi.sql
   Örnek etkinliklerin açıklaması, sanatçıları, yaş sınırı ve kapı
   açılışı; içerik değişikliklerini kaydeden tetikleyici.
   07 betiğinden sonra çalıştırılır.
   Tekrar çalıştırılabilir (idempotent), dolu alanlara dokunmaz.

   Süre ayrı bir sütun değildir: başlangıç ve bitişten hesaplanır.
   Kapı açılışı, başlangıçtan kaç dakika önce olduğu ile saklanır;
   böylece etkinliğin tarihi değişince kendiliğinden kayar.
   Fotoğrafın kendisi app/static/uploads/events klasöründedir,
   tabloda yalnızca dosya adı durur.
   ========================================================= */

/* Örnek etkinliklerin içerikleri (yalnızca hiç içerik girilmemişse) */
UPDATE e
SET e.Aciklama       = v.Aciklama,
    e.Sanatcilar     = v.Sanatcilar,
    e.YasSiniri      = v.YasSiniri,
    e.KapiOnceDakika = v.KapiOnceDakika
FROM dbo.Etkinlikler e
INNER JOIN (VALUES
    (N'Mor ve Ötesi Senfonik Konser', N'Mor ve Ötesi ve senfoni orkestrası', 7, 60,
     N'Mor ve Ötesi şarkıları bu gece senfoni orkestrası düzenlemeleriyle çalınıyor.' + NCHAR(10) + NCHAR(10)
     + N'Tribün ve protokol bölümleri numaralı koltukludur, sahne önü ayaktadır.'),
    (N'Hamlet Tiyatro Gösterisi', N'Yazan: William Shakespeare', 13, 30,
     N'Danimarka Prensi Hamlet, babasının ölümünün ardındaki gerçeği arar. Shakespeare''in en çok sahnelenen oyunlarından biri.' + NCHAR(10) + NCHAR(10)
     + N'Oyun başladıktan sonra salona seyirci alınmaz.'),
    (N'İstanbul Yaz Müzik Festivali', N'Gün boyu farklı sanatçılar', 13, 120,
     N'Öğleden sonra başlayıp gece yarısına kadar süren açık hava müzik festivali.' + NCHAR(10) + NCHAR(10)
     + N'Bütün biletler ayaktadır. Sahne Önü VIP ayrı girişten alınır.'),
    (N'Cem Yılmaz Stand-Up Özel', N'Cem Yılmaz', 16, 60,
     N'Cem Yılmaz tek kişilik gösterisiyle sahnede. Bütün koltuklar numaralıdır.'),
    (N'Yapay Zeka ve Ağ Zirvesi', N'Akademi ve sektörden konuşmacılar', 0, 60,
     N'Yapay zeka ve ağ teknolojileri üzerine tam gün süren konferans. Program sunumlar ve soru-cevap bölümlerinden oluşur.' + NCHAR(10) + NCHAR(10)
     + N'Balkon bölümü öğrencilere ayrılmıştır, girişte öğrenci kimliği istenir.'),
    (N'Tarkan İzmir Açıkhava Konseri', N'Tarkan', 7, 90,
     N'Tarkan İzmir''de açık havada sahne alıyor. Tribün numaralı koltukludur, çim alan ayaktadır.'),
    (N'Kuğu Gölü Bale ve Senfoni', N'Müzik: Pyotr İlyiç Çaykovski', 7, 45,
     N'Çaykovski''nin ünlü balesi, antik tiyatroda canlı orkestra eşliğinde sahneleniyor.' + NCHAR(10) + NCHAR(10)
     + N'Gösteri açık havadadır, yanınızda ince bir ceket bulundurmanızı öneririz.'),
    (N'Bursa Gençlik Rock Festivali', N'Yerel ve konuk rock grupları', 13, 60,
     N'Akşamüstü başlayan rock festivali. Ana salon numaralı koltukludur, avlu ayaktadır.'),
    (N'Valorant Türkiye Büyük Finali', N'Finale kalan iki takım', 13, 60,
     N'Sezonun final maçı büyük ekranda ve canlı anlatımla izlendi.'),
    (N'Kış Caz Akşamları Özel', N'Caz topluluğu', 0, 45,
     N'Kış bahçesinde sakin bir caz akşamı. Biletler genel giriştir, numaralı koltuk yoktur.')
) v (EtkinlikAd, Sanatcilar, YasSiniri, KapiOnceDakika, Aciklama) ON v.EtkinlikAd = e.EtkinlikAd
WHERE e.Aciklama IS NULL AND e.Sanatcilar IS NULL AND e.YasSiniri IS NULL AND e.KapiOnceDakika IS NULL;
GO

/* İçerik değişikliklerini işlem geçmişine yazar. Uzun metinlerin kendisi kopyalanmaz. */
CREATE OR ALTER TRIGGER dbo.trg_Etkinlikler_IcerikGecmisi
ON dbo.Etkinlikler
AFTER UPDATE
AS
BEGIN
    SET NOCOUNT ON;

    INSERT INTO dbo.IslemGecmisi (TabloAdi, KayitID, Islem, EskiDeger, YeniDeger, YapanKullaniciID)
    SELECT N'Etkinlikler', i.EtkinlikID, x.Islem, x.Eski, x.Yeni,
           TRY_CONVERT(INT, SESSION_CONTEXT(N'KullaniciID'))
    FROM inserted i
    INNER JOIN deleted d ON d.EtkinlikID = i.EtkinlikID
    CROSS APPLY (VALUES
        (N'ACIKLAMA',   CASE WHEN ISNULL(d.Aciklama, N'') <> ISNULL(i.Aciklama, N'') COLLATE Latin1_General_BIN2 THEN 1 END,
            CAST(NULL AS NVARCHAR(200)), CAST(NULL AS NVARCHAR(200))),
        (N'SANATCILAR', CASE WHEN ISNULL(d.Sanatcilar, N'') <> ISNULL(i.Sanatcilar, N'') COLLATE Latin1_General_BIN2 THEN 1 END,
            d.Sanatcilar, i.Sanatcilar),
        (N'YAS_SINIRI', CASE WHEN ISNULL(d.YasSiniri, 255) <> ISNULL(i.YasSiniri, 255) THEN 1 END,
            CAST(d.YasSiniri AS NVARCHAR(10)), CAST(i.YasSiniri AS NVARCHAR(10))),
        (N'KAPI',       CASE WHEN ISNULL(d.KapiOnceDakika, -1) <> ISNULL(i.KapiOnceDakika, -1) THEN 1 END,
            CAST(d.KapiOnceDakika AS NVARCHAR(10)) + N' dk önce', CAST(i.KapiOnceDakika AS NVARCHAR(10)) + N' dk önce'),
        (N'GORSEL',     CASE WHEN ISNULL(d.GorselDosya, N'') <> ISNULL(i.GorselDosya, N'') THEN 1 END, NULL, NULL)
    ) x (Islem, Degisti, Eski, Yeni)
    WHERE x.Degisti = 1;
END;
GO
