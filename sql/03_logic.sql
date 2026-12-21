USE EtkinlikBiletDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

CREATE OR ALTER TRIGGER dbo.trg_BiletEklendi_KontenjanDus
ON dbo.Biletler
AFTER INSERT
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT EXISTS (SELECT 1 FROM inserted WHERE Durum = N'AKTIF')
        RETURN;

    ;WITH YeniAktifBiletler AS (
        SELECT
            BolumID,
            COUNT(*) AS EklenenAdet
        FROM inserted
        WHERE Durum = N'AKTIF'
        GROUP BY BolumID
    )
    UPDATE bb
    SET bb.KalanKontenjan = bb.KalanKontenjan - y.EklenenAdet
    FROM dbo.BiletBolumleri bb
    INNER JOIN YeniAktifBiletler y ON y.BolumID = bb.BolumID;
END;
GO

CREATE OR ALTER TRIGGER dbo.trg_BiletDurum_KontenjanGuncelle
ON dbo.Biletler
AFTER UPDATE
AS
BEGIN
    SET NOCOUNT ON;

    IF NOT UPDATE(Durum)
        RETURN;

    ;WITH DurumDegisim AS (
        SELECT
            i.BolumID,
            SUM(
                CASE
                    WHEN d.Durum = N'AKTIF' AND i.Durum = N'IPTAL' THEN  1
                    WHEN d.Durum = N'IPTAL' AND i.Durum = N'AKTIF' THEN -1
                    ELSE 0
                END
            ) AS KontenjanFarki
        FROM inserted i
        INNER JOIN deleted d ON d.BiletID = i.BiletID
        GROUP BY i.BolumID
        HAVING SUM(
            CASE
                WHEN d.Durum = N'AKTIF' AND i.Durum = N'IPTAL' THEN  1
                WHEN d.Durum = N'IPTAL' AND i.Durum = N'AKTIF' THEN -1
                ELSE 0
            END
        ) <> 0
    )
    UPDATE bb
    SET bb.KalanKontenjan = bb.KalanKontenjan + dd.KontenjanFarki
    FROM dbo.BiletBolumleri bb
    INNER JOIN DurumDegisim dd ON dd.BolumID = bb.BolumID;
END;
GO

CREATE OR ALTER PROCEDURE dbo.sp_BiletSatinAl
    @EtkinlikID   INT,
    @BolumID      INT,
    @KullaniciID  INT,
    @KoltukID     INT = NULL,
    @OdemeYontemi NVARCHAR(30) = N'KREDI_KARTI'
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @MekanID        INT;
    DECLARE @EtkinlikDurum  NVARCHAR(20);
    DECLARE @KoltukluMu     BIT;
    DECLARE @BirimFiyat     DECIMAL(10,2);
    DECLARE @KalanKontenjan INT;
    DECLARE @BolumAdi       NVARCHAR(60);
    DECLARE @YeniBiletID    INT;

    BEGIN TRY
        BEGIN TRANSACTION;

        IF NOT EXISTS (SELECT 1 FROM dbo.Kullanicilar WHERE KullaniciID = @KullaniciID)
            THROW 50001, N'Belirtilen kullanıcı bulunamadı!', 1;

        SELECT
            @MekanID       = e.MekanID,
            @EtkinlikDurum = e.Durum
        FROM dbo.Etkinlikler e
        WHERE e.EtkinlikID = @EtkinlikID;

        IF @MekanID IS NULL OR @EtkinlikDurum <> N'AKTIF'
            THROW 50002, N'Etkinlik bulunamadı veya satışa aktif değil!', 1;

        IF @OdemeYontemi IS NULL OR @OdemeYontemi NOT IN (N'KREDI_KARTI', N'BANKA_KARTI', N'HAVALE')
            THROW 50008, N'Geçersiz ödeme yöntemi! (KREDI_KARTI, BANKA_KARTI veya HAVALE olmalıdır)', 1;

        SELECT
            @KoltukluMu     = bb.KoltukluMu,
            @BirimFiyat     = bb.BirimFiyat,
            @KalanKontenjan = bb.KalanKontenjan,
            @BolumAdi       = bb.BolumAdi
        FROM dbo.BiletBolumleri bb WITH (UPDLOCK, ROWLOCK)
        WHERE bb.BolumID = @BolumID
          AND bb.EtkinlikID = @EtkinlikID;

        IF @KoltukluMu IS NULL
            THROW 50009, N'Seçilen bilet bölümü bulunamadı veya bu etkinliğe ait değil!', 1;

        IF @KalanKontenjan <= 0
            THROW 50003, N'Seçilen bilet bölümünde kontenjan kalmamıştır!', 1;

        IF @KoltukluMu = 1 AND @KoltukID IS NULL
            THROW 50004, N'Numaralı bölüm için koltuk seçimi zorunludur!', 1;

        IF @KoltukluMu = 0 AND @KoltukID IS NOT NULL
            THROW 50005, N'Kontenjanlı (ayakta) bölümde koltuk seçilemez!', 1;

        IF @KoltukluMu = 1
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM dbo.Koltuklar k
                WHERE k.KoltukID = @KoltukID
                  AND k.MekanID  = @MekanID
                  AND @BolumAdi LIKE k.BlokAd + N'%'
            )
                THROW 50006, N'Seçilen koltuk bu mekan veya bilet bölümü ile uyumlu değildir!', 1;

            IF EXISTS (
                SELECT 1
                FROM dbo.Biletler b WITH (UPDLOCK, HOLDLOCK)
                WHERE b.EtkinlikID = @EtkinlikID
                  AND b.KoltukID   = @KoltukID
                  AND b.Durum     <> N'IPTAL'
            )
                THROW 50007, N'Seçilen koltuk bu etkinlik için zaten satılmıştır!', 1;
        END;

        INSERT INTO dbo.Biletler (
            EtkinlikID,
            BolumID,
            KullaniciID,
            KoltukID,
            SatisFiyati,
            Durum
        )
        VALUES (
            @EtkinlikID,
            @BolumID,
            @KullaniciID,
            @KoltukID,
            @BirimFiyat,
            N'AKTIF'
        );

        SET @YeniBiletID = CAST(SCOPE_IDENTITY() AS INT);

        INSERT INTO dbo.Odemeler (
            BiletID,
            Tutar,
            OdemeYontemi,
            OdemeDurumu
        )
        VALUES (
            @YeniBiletID,
            @BirimFiyat,
            @OdemeYontemi,
            N'TAMAMLANDI'
        );

        COMMIT TRANSACTION;

        SELECT
            BiletID,
            BiletKodu,
            EtkinlikID,
            BolumID,
            KoltukID,
            SatisFiyati,
            SatisTarihi,
            Durum
        FROM dbo.Biletler
        WHERE BiletID = @YeniBiletID;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH;
END;
GO

CREATE OR ALTER PROCEDURE dbo.sp_BiletIptal
    @BiletID INT
AS
BEGIN
    SET NOCOUNT ON;

    BEGIN TRY
        BEGIN TRANSACTION;

        IF NOT EXISTS (
            SELECT 1
            FROM dbo.Biletler WITH (UPDLOCK, ROWLOCK)
            WHERE BiletID = @BiletID
              AND Durum   = N'AKTIF'
        )
            THROW 50010, N'İptal edilecek aktif bilet bulunamadı veya bilet zaten iptal edilmiş!', 1;

        UPDATE dbo.Biletler
        SET Durum = N'IPTAL'
        WHERE BiletID = @BiletID;

        UPDATE dbo.Odemeler
        SET OdemeDurumu = N'IADE_EDILDI'
        WHERE BiletID = @BiletID;

        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH;
END;
