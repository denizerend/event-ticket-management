USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

/* =========================================================
   07_koltuk_tutma.sql
   Koltuk seçen kullanıcıya koltuğu 10 dakika ayırır.
   06 betiğinden sonra çalıştırılır. Tekrar çalıştırılabilir
   (idempotent), mevcut verileri silmez.
   ========================================================= */
GO

/* Süresi dolan kayıt yok sayılır, sıradaki tutma isteğinde silinir.
   Aynı alışverişteki koltukların süresi ilk koltukla başlar: koltuk ekleyerek süre uzatılamaz. */
CREATE OR ALTER PROCEDURE dbo.sp_KoltukTut
    @EtkinlikID  INT,
    @BolumID     INT,
    @KoltukID    INT,
    @KullaniciID INT,
    @Dakika      INT = 10
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @MekanID  INT;
    DECLARE @BolumAdi NVARCHAR(60);
    DECLARE @Bitis    DATETIME2;

    BEGIN TRY
        BEGIN TRANSACTION;

        /* sp_BiletSatinAl ile aynı satır kilitlenir: satış ve tutma aynı anda ilerleyemez. */
        SELECT @BolumAdi = bb.BolumAdi
        FROM dbo.BiletBolumleri bb WITH (UPDLOCK, ROWLOCK)
        WHERE bb.BolumID = @BolumID
          AND bb.EtkinlikID = @EtkinlikID
          AND bb.KoltukluMu = 1;

        SELECT @MekanID = e.MekanID
        FROM dbo.Etkinlikler e
        WHERE e.EtkinlikID = @EtkinlikID
          AND e.Durum = N'AKTIF'
          AND e.BaslangicTarihi > SYSDATETIME();

        IF @BolumAdi IS NULL OR @MekanID IS NULL OR NOT EXISTS (
            SELECT 1
            FROM dbo.Koltuklar k
            WHERE k.KoltukID = @KoltukID
              AND k.MekanID  = @MekanID
              AND (@BolumAdi = k.BlokAd OR @BolumAdi LIKE k.BlokAd + N' %')
        )
            THROW 50060, N'Bu koltuk şu anda satışta değil.', 1;

        IF EXISTS (
            SELECT 1 FROM dbo.Biletler
            WHERE EtkinlikID = @EtkinlikID AND KoltukID = @KoltukID AND Durum <> N'IPTAL'
        )
            THROW 50061, N'Bu koltuk az önce satıldı. Lütfen başka bir koltuk seçin.', 1;

        IF EXISTS (
            SELECT 1 FROM dbo.KoltukTutmalari
            WHERE EtkinlikID = @EtkinlikID AND KoltukID = @KoltukID
              AND KullaniciID <> @KullaniciID AND BitisTarihi > SYSDATETIME()
        )
            THROW 50062, N'Bu koltuğu şu anda başka biri alıyor. Lütfen başka bir koltuk seçin.', 1;

        DELETE FROM dbo.KoltukTutmalari
        WHERE BolumID = @BolumID AND BitisTarihi <= SYSDATETIME();

        /* Kullanıcı aynı anda tek etkinlikten alışveriş yapar, bölümler karışık olabilir. */
        DELETE FROM dbo.KoltukTutmalari
        WHERE KullaniciID = @KullaniciID
          AND (EtkinlikID <> @EtkinlikID OR BitisTarihi <= SYSDATETIME());

        SELECT @Bitis = MIN(BitisTarihi)
        FROM dbo.KoltukTutmalari
        WHERE KullaniciID = @KullaniciID;

        SET @Bitis = ISNULL(@Bitis, DATEADD(MINUTE, @Dakika, SYSDATETIME()));

        IF NOT EXISTS (
            SELECT 1 FROM dbo.KoltukTutmalari
            WHERE EtkinlikID = @EtkinlikID AND KoltukID = @KoltukID
        )
        BEGIN
            IF (SELECT COUNT(*) FROM dbo.KoltukTutmalari WHERE KullaniciID = @KullaniciID) >= 10
                THROW 50063, N'Tek işlemde en fazla 10 koltuk seçebilirsiniz.', 1;

            INSERT INTO dbo.KoltukTutmalari (EtkinlikID, BolumID, KoltukID, KullaniciID, BitisTarihi)
            VALUES (@EtkinlikID, @BolumID, @KoltukID, @KullaniciID, @Bitis);
        END;

        COMMIT TRANSACTION;

        SELECT DATEDIFF(SECOND, SYSDATETIME(), @Bitis) AS KalanSaniye;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH;
END;
GO

/* Başkasının tuttuğu koltuk hangi yoldan denenirse denensin satılamaz.
   Alıcı, işlemi yapan kullanıcıdır (yönetici müşteri adına alabilir). */
CREATE OR ALTER TRIGGER dbo.trg_Biletler_KoltukTutma
ON dbo.Biletler
AFTER INSERT
AS
BEGIN
    SET NOCOUNT ON;

    IF EXISTS (
        SELECT 1
        FROM inserted i
        INNER JOIN dbo.KoltukTutmalari t ON t.EtkinlikID = i.EtkinlikID AND t.KoltukID = i.KoltukID
        WHERE t.BitisTarihi > SYSDATETIME()
          AND t.KullaniciID <> COALESCE(TRY_CONVERT(INT, SESSION_CONTEXT(N'KullaniciID')), i.KullaniciID)
    )
        THROW 50062, N'Bu koltuğu şu anda başka biri alıyor. Lütfen başka bir koltuk seçin.', 1;

    DELETE t
    FROM dbo.KoltukTutmalari t
    INNER JOIN inserted i ON i.EtkinlikID = t.EtkinlikID AND i.KoltukID = t.KoltukID;
END;
GO
