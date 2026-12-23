USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

/* =========================================================
   06_yonetim_ve_bildirim.sql
   İşlem geçmişi (audit log), bekleme listesi ve bildirimlerin
   tetikleyicileri ve yordamı.
   01 -> 02 -> 03 -> 05 betiklerinden sonra çalıştırılır.
   Tekrar çalıştırılabilir (idempotent), mevcut verileri silmez.
   ========================================================= */
GO

/* ---------- İşlem geçmişi tetikleyicileri ----------
   İşlemi yapan kişi, uygulamanın bağlantıya yazdığı SESSION_CONTEXT(N'KullaniciID')
   değerinden okunur. SSMS'ten yapılan değişikliklerde bu alan NULL kalır. */

CREATE OR ALTER TRIGGER dbo.trg_Etkinlikler_IslemGecmisi
ON dbo.Etkinlikler
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;

    INSERT INTO dbo.IslemGecmisi (TabloAdi, KayitID, Islem, EskiDeger, YeniDeger, YapanKullaniciID)
    SELECT N'Etkinlikler', i.EtkinlikID, x.Islem, x.Eski, x.Yeni,
           TRY_CONVERT(INT, SESSION_CONTEXT(N'KullaniciID'))
    FROM inserted i
    LEFT JOIN deleted d ON d.EtkinlikID = i.EtkinlikID
    CROSS APPLY (VALUES
        (N'EKLENDI',   CASE WHEN d.EtkinlikID IS NULL THEN 1 END, CAST(NULL AS NVARCHAR(200)), CAST(i.EtkinlikAd AS NVARCHAR(200))),
        (N'AD',        CASE WHEN d.EtkinlikAd <> i.EtkinlikAd COLLATE Latin1_General_BIN2 THEN 1 END, d.EtkinlikAd, i.EtkinlikAd),
        (N'KATEGORI',  CASE WHEN d.KategoriID <> i.KategoriID THEN 1 END,
            (SELECT KategoriAd FROM dbo.EtkinlikKategorileri WHERE KategoriID = d.KategoriID),
            (SELECT KategoriAd FROM dbo.EtkinlikKategorileri WHERE KategoriID = i.KategoriID)),
        (N'BASLANGIC', CASE WHEN d.BaslangicTarihi <> i.BaslangicTarihi THEN 1 END,
            CONVERT(NVARCHAR(16), d.BaslangicTarihi, 120), CONVERT(NVARCHAR(16), i.BaslangicTarihi, 120)),
        (N'BITIS',     CASE WHEN d.BitisTarihi <> i.BitisTarihi THEN 1 END,
            CONVERT(NVARCHAR(16), d.BitisTarihi, 120), CONVERT(NVARCHAR(16), i.BitisTarihi, 120)),
        (N'DURUM',     CASE WHEN d.Durum <> i.Durum THEN 1 END, d.Durum, i.Durum)
    ) x (Islem, Degisti, Eski, Yeni)
    WHERE x.Degisti = 1;
END;
GO

CREATE OR ALTER TRIGGER dbo.trg_BiletBolumleri_IslemGecmisi
ON dbo.BiletBolumleri
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;

    /* Her bilet satışında değişen KalanKontenjan bilinçli olarak kaydedilmez. */
    IF NOT (UPDATE(BolumAdi) OR UPDATE(BirimFiyat) OR UPDATE(ToplamKontenjan))
        RETURN;

    INSERT INTO dbo.IslemGecmisi (TabloAdi, KayitID, Islem, EskiDeger, YeniDeger, YapanKullaniciID)
    SELECT N'BiletBolumleri', i.BolumID, x.Islem, x.Eski, x.Yeni,
           TRY_CONVERT(INT, SESSION_CONTEXT(N'KullaniciID'))
    FROM inserted i
    LEFT JOIN deleted d ON d.BolumID = i.BolumID
    CROSS APPLY (VALUES
        (N'EKLENDI',   CASE WHEN d.BolumID IS NULL THEN 1 END, CAST(NULL AS NVARCHAR(200)), CAST(i.BolumAdi AS NVARCHAR(200))),
        (N'AD',        CASE WHEN d.BolumAdi <> i.BolumAdi COLLATE Latin1_General_BIN2 THEN 1 END, d.BolumAdi, i.BolumAdi),
        (N'FIYAT',     CASE WHEN d.BirimFiyat <> i.BirimFiyat THEN 1 END,
            CONVERT(NVARCHAR(20), d.BirimFiyat), CONVERT(NVARCHAR(20), i.BirimFiyat)),
        (N'KONTENJAN', CASE WHEN d.ToplamKontenjan <> i.ToplamKontenjan THEN 1 END,
            CONVERT(NVARCHAR(20), d.ToplamKontenjan), CONVERT(NVARCHAR(20), i.ToplamKontenjan))
    ) x (Islem, Degisti, Eski, Yeni)
    WHERE x.Degisti = 1;
END;
GO

CREATE OR ALTER TRIGGER dbo.trg_Biletler_IslemGecmisi
ON dbo.Biletler
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;

    INSERT INTO dbo.IslemGecmisi (TabloAdi, KayitID, Islem, EskiDeger, YeniDeger, YapanKullaniciID)
    SELECT N'Biletler', i.BiletID, x.Islem, x.Eski, x.Yeni,
           TRY_CONVERT(INT, SESSION_CONTEXT(N'KullaniciID'))
    FROM inserted i
    LEFT JOIN deleted d ON d.BiletID = i.BiletID
    CROSS APPLY (VALUES
        (N'SATIS',    CASE WHEN d.BiletID IS NULL THEN 1 END, CAST(NULL AS NVARCHAR(200)), CONVERT(NVARCHAR(200), i.SatisFiyati)),
        (N'INDIRIM',  CASE WHEN d.SatisFiyati <> i.SatisFiyati THEN 1 END,
            CONVERT(NVARCHAR(20), d.SatisFiyati), CONVERT(NVARCHAR(20), i.SatisFiyati)),
        (N'DURUM',    CASE WHEN d.Durum <> i.Durum THEN 1 END, d.Durum, i.Durum),
        (N'TRANSFER', CASE WHEN d.KullaniciID <> i.KullaniciID THEN 1 END,
            (SELECT AdSoyad FROM dbo.Kullanicilar WHERE KullaniciID = d.KullaniciID),
            (SELECT AdSoyad FROM dbo.Kullanicilar WHERE KullaniciID = i.KullaniciID)),
        (N'GIRIS',    CASE WHEN d.BiletID IS NOT NULL AND d.KullanimTarihi IS NULL AND i.KullanimTarihi IS NOT NULL THEN 1 END,
            NULL, CONVERT(NVARCHAR(16), i.KullanimTarihi, 120))
    ) x (Islem, Degisti, Eski, Yeni)
    WHERE x.Degisti = 1;
END;
GO

CREATE OR ALTER TRIGGER dbo.trg_Kullanicilar_IslemGecmisi
ON dbo.Kullanicilar
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @Yapan INT = TRY_CONVERT(INT, SESSION_CONTEXT(N'KullaniciID'));

    /* Şifre özeti, e-posta ve telefon değerleri günlüğe yazılmaz; yalnızca değiştikleri kaydedilir. */
    INSERT INTO dbo.IslemGecmisi (TabloAdi, KayitID, Islem, EskiDeger, YeniDeger, YapanKullaniciID)
    SELECT N'Kullanicilar', i.KullaniciID, x.Islem, x.Eski, x.Yeni, @Yapan
    FROM inserted i
    LEFT JOIN deleted d ON d.KullaniciID = i.KullaniciID
    CROSS APPLY (VALUES
        (N'KAYIT',   CASE WHEN d.KullaniciID IS NULL THEN 1 END, CAST(NULL AS NVARCHAR(200)), CAST(i.AdSoyad AS NVARCHAR(200))),
        (N'AD',      CASE WHEN d.AdSoyad <> i.AdSoyad COLLATE Latin1_General_BIN2 THEN 1 END, d.AdSoyad, i.AdSoyad),
        (N'EPOSTA',  CASE WHEN d.Eposta <> i.Eposta THEN 1 END, NULL, NULL),
        (N'TELEFON', CASE WHEN d.Tel <> i.Tel THEN 1 END, NULL, NULL),
        /* Girişte yapılan otomatik özet yükseltmesinde oturum sahibi yoktur, şifre değişikliği sayılmaz. */
        (N'SIFRE',   CASE WHEN d.SifreHash <> i.SifreHash AND @Yapan IS NOT NULL THEN 1 END, NULL, NULL),
        (N'ROL',     CASE WHEN d.RolID <> i.RolID THEN 1 END,
            (SELECT RolAdi FROM dbo.Roller WHERE RolID = d.RolID),
            (SELECT RolAdi FROM dbo.Roller WHERE RolID = i.RolID))
    ) x (Islem, Degisti, Eski, Yeni)
    WHERE x.Degisti = 1;
END;
GO

/* ---------- Bekleme listesi ve bildirim tetikleyicileri ---------- */

/* Yer açıldığında (iptal, kontenjan artışı veya yeni bölüm) açılan yer kadar kişiye sırayla haber verir. */
CREATE OR ALTER TRIGGER dbo.trg_BiletBolumleri_BeklemeBildir
ON dbo.BiletBolumleri
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @Acilan TABLE (EtkinlikID INT PRIMARY KEY, Adet INT NOT NULL);
    DECLARE @Haber  TABLE (EtkinlikID INT NOT NULL, KullaniciID INT NOT NULL);

    INSERT INTO @Acilan (EtkinlikID, Adet)
    SELECT i.EtkinlikID, SUM(i.KalanKontenjan - ISNULL(d.KalanKontenjan, 0))
    FROM inserted i
    LEFT JOIN deleted d ON d.BolumID = i.BolumID
    INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = i.EtkinlikID
    WHERE e.Durum = N'AKTIF'
      AND e.BaslangicTarihi > SYSDATETIME()
    GROUP BY i.EtkinlikID
    HAVING SUM(i.KalanKontenjan - ISNULL(d.KalanKontenjan, 0)) > 0;

    IF NOT EXISTS (SELECT 1 FROM @Acilan)
        RETURN;

    ;WITH Sira AS (
        SELECT
            bl.EtkinlikID, bl.KullaniciID, bl.Durum, bl.BildirimTarihi,
            ROW_NUMBER() OVER (PARTITION BY bl.EtkinlikID ORDER BY bl.BeklemeID) AS SiraNo
        FROM dbo.BeklemeListesi bl WITH (UPDLOCK, HOLDLOCK)
        WHERE bl.Durum = N'BEKLIYOR'
    )
    UPDATE s
    SET s.Durum = N'BILDIRILDI',
        s.BildirimTarihi = SYSDATETIME()
    OUTPUT inserted.EtkinlikID, inserted.KullaniciID INTO @Haber (EtkinlikID, KullaniciID)
    FROM Sira s
    INNER JOIN @Acilan a ON a.EtkinlikID = s.EtkinlikID
    WHERE s.SiraNo <= a.Adet;

    INSERT INTO dbo.Bildirimler (KullaniciID, EtkinlikID, Baslik, Mesaj)
    SELECT h.KullaniciID, h.EtkinlikID, N'Beklediğiniz etkinlikte yer açıldı',
           e.EtkinlikAd + N' için bilet yeniden satışta. Yer sizin için ayrılmaz, ilk alan kazanır.'
    FROM @Haber h
    INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = h.EtkinlikID;
END;
GO

/* Bilet alan kişi bekleme listesinden düşer. */
CREATE OR ALTER TRIGGER dbo.trg_Biletler_BeklemeKapat
ON dbo.Biletler
AFTER INSERT
AS
BEGIN
    SET NOCOUNT ON;

    UPDATE bl
    SET bl.Durum = N'SATIN_ALDI'
    FROM dbo.BeklemeListesi bl
    WHERE bl.Durum IN (N'BEKLIYOR', N'BILDIRILDI')
      AND EXISTS (
          SELECT 1 FROM inserted i
          WHERE i.EtkinlikID = bl.EtkinlikID AND i.KullaniciID = bl.KullaniciID AND i.Durum = N'AKTIF'
      );
END;
GO

/* Etkinlik tarihi değişirse veya etkinlik iptal edilirse bilet sahiplerine haber verir. */
CREATE OR ALTER TRIGGER dbo.trg_Etkinlikler_Bildirim
ON dbo.Etkinlikler
AFTER UPDATE
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT (UPDATE(Durum) OR UPDATE(BaslangicTarihi))
        RETURN;

    INSERT INTO dbo.Bildirimler (KullaniciID, EtkinlikID, Baslik, Mesaj)
    SELECT DISTINCT b.KullaniciID, i.EtkinlikID,
        CASE WHEN i.Durum = N'IPTAL' THEN N'Etkinlik iptal edildi' ELSE N'Etkinlik tarihi değişti' END,
        CASE WHEN i.Durum = N'IPTAL'
             THEN i.EtkinlikAd + N' iptal edildi. Biletiniz iptal edilip ücreti iade edildi.'
             ELSE i.EtkinlikAd + N' etkinliğinin yeni tarihi: '
                  + CONVERT(NVARCHAR(10), i.BaslangicTarihi, 104) + N' ' + CONVERT(NVARCHAR(5), i.BaslangicTarihi, 108)
        END
    FROM inserted i
    INNER JOIN deleted d       ON d.EtkinlikID = i.EtkinlikID
    INNER JOIN dbo.Biletler b  ON b.EtkinlikID = i.EtkinlikID AND b.Durum = N'AKTIF'
    WHERE (i.Durum = N'IPTAL' AND d.Durum <> N'IPTAL')
       OR (i.Durum = N'AKTIF' AND d.BaslangicTarihi <> i.BaslangicTarihi);

    UPDATE bl
    SET bl.Durum = N'KAPANDI'
    FROM dbo.BeklemeListesi bl
    INNER JOIN inserted i ON i.EtkinlikID = bl.EtkinlikID
    WHERE bl.Durum = N'BEKLIYOR'
      AND i.Durum <> N'AKTIF';
END;
GO

CREATE OR ALTER TRIGGER dbo.trg_BiletTransferleri_Bildirim
ON dbo.BiletTransferleri
AFTER INSERT
AS
BEGIN
    SET NOCOUNT ON;

    INSERT INTO dbo.Bildirimler (KullaniciID, EtkinlikID, Baslik, Mesaj)
    SELECT i.AliciKullaniciID, b.EtkinlikID, N'Size bir bilet gönderildi',
           u.AdSoyad + N' size ' + e.EtkinlikAd + N' biletini devretti. Biletlerim sayfasında görebilirsiniz.'
    FROM inserted i
    INNER JOIN dbo.Biletler b     ON b.BiletID = i.BiletID
    INNER JOIN dbo.Etkinlikler e  ON e.EtkinlikID = b.EtkinlikID
    INNER JOIN dbo.Kullanicilar u ON u.KullaniciID = i.GonderenKullaniciID;
END;
GO

CREATE OR ALTER PROCEDURE dbo.sp_BeklemeListesineKatil
    @EtkinlikID  INT,
    @KullaniciID INT
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @Durum     NVARCHAR(20);
    DECLARE @Baslangic DATETIME2;
    DECLARE @Kalan     INT;

    BEGIN TRY
        BEGIN TRANSACTION;

        SELECT @Durum = Durum, @Baslangic = BaslangicTarihi
        FROM dbo.Etkinlikler WITH (ROWLOCK, HOLDLOCK)
        WHERE EtkinlikID = @EtkinlikID;

        IF @Durum IS NULL OR @Durum <> N'AKTIF' OR @Baslangic <= SYSDATETIME()
            THROW 50050, N'Bu etkinlik satışta olmadığı için bekleme listesi kapalı!', 1;

        /* Kilit, listeye girerken aynı anda açılan yerin gözden kaçmasını engeller. */
        SELECT @Kalan = ISNULL(SUM(KalanKontenjan), 0)
        FROM dbo.BiletBolumleri WITH (HOLDLOCK)
        WHERE EtkinlikID = @EtkinlikID;

        IF @Kalan > 0
            THROW 50051, N'Bu etkinlikte hâlâ bilet var, doğrudan satın alabilirsiniz!', 1;

        IF EXISTS (
            SELECT 1 FROM dbo.BeklemeListesi WITH (UPDLOCK, HOLDLOCK)
            WHERE EtkinlikID = @EtkinlikID AND KullaniciID = @KullaniciID AND Durum = N'BEKLIYOR'
        )
            THROW 50052, N'Zaten bekleme listesindesiniz!', 1;

        INSERT INTO dbo.BeklemeListesi (EtkinlikID, KullaniciID)
        VALUES (@EtkinlikID, @KullaniciID);

        COMMIT TRANSACTION;

        SELECT COUNT(*) AS SiraNo
        FROM dbo.BeklemeListesi
        WHERE EtkinlikID = @EtkinlikID AND Durum = N'BEKLIYOR';
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH;
END;
GO
