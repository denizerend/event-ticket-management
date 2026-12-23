USE EtkinlikDB;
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
    DECLARE @Baslangic      DATETIME2;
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
            @EtkinlikDurum = e.Durum,
            @Baslangic     = e.BaslangicTarihi
        FROM dbo.Etkinlikler e WITH (ROWLOCK, HOLDLOCK)
        WHERE e.EtkinlikID = @EtkinlikID;

        IF @MekanID IS NULL OR @EtkinlikDurum <> N'AKTIF'
            THROW 50002, N'Etkinlik bulunamadı veya satışa aktif değil!', 1;

        IF @Baslangic <= SYSDATETIME()
            THROW 50011, N'Başlamış veya sona ermiş etkinlik için bilet satılamaz!', 1;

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
                  AND (@BolumAdi = k.BlokAd OR @BolumAdi LIKE k.BlokAd + N' %')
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

        DECLARE @Baslangic      DATETIME2;
        DECLARE @KullanimTarihi DATETIME2;

        SELECT
            @Baslangic      = e.BaslangicTarihi,
            @KullanimTarihi = b.KullanimTarihi
        FROM dbo.Biletler b WITH (UPDLOCK, ROWLOCK)
        INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = b.EtkinlikID
        WHERE b.BiletID = @BiletID
          AND b.Durum   = N'AKTIF';

        IF @Baslangic IS NULL
            THROW 50010, N'İptal edilecek aktif bilet bulunamadı veya bilet zaten iptal edilmiş!', 1;

        IF @KullanimTarihi IS NOT NULL
            THROW 50012, N'Kapıda kullanılmış bilet iptal edilemez!', 1;

        IF @Baslangic <= SYSDATETIME()
            THROW 50013, N'Başlamış veya sona ermiş etkinliğin bileti iptal edilemez!', 1;

        UPDATE dbo.Biletler
        SET Durum = N'IPTAL'
        WHERE BiletID = @BiletID;

        UPDATE dbo.Odemeler
        SET OdemeDurumu = N'IADE_EDILDI'
        WHERE BiletID = @BiletID;

        /* Bilet kampanya koduyla alındıysa kullanım hakkı iade edilir. */
        IF OBJECT_ID(N'dbo.KampanyaKullanimlari', N'U') IS NOT NULL
            UPDATE k
            SET k.KullanimSayisi = k.KullanimSayisi - 1
            FROM dbo.Kampanyalar k
            INNER JOIN dbo.KampanyaKullanimlari kk ON kk.KampanyaID = k.KampanyaID
            WHERE kk.BiletID = @BiletID
              AND k.KullanimSayisi > 0;

        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH;
END;
GO

/* Etkinlik iptali: tüm aktif biletleri iptal eder ve ödemelerini tek transaction içinde iade eder. */
CREATE OR ALTER PROCEDURE dbo.sp_EtkinlikIptal
    @EtkinlikID INT
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @Durum   NVARCHAR(20);
    DECLARE @Bitis   DATETIME2;
    DECLARE @Biletler TABLE (BiletID INT PRIMARY KEY);

    BEGIN TRY
        BEGIN TRANSACTION;

        SELECT @Durum = Durum, @Bitis = BitisTarihi
        FROM dbo.Etkinlikler WITH (UPDLOCK, HOLDLOCK)
        WHERE EtkinlikID = @EtkinlikID;

        IF @Durum IS NULL
            THROW 50030, N'İptal edilecek etkinlik bulunamadı!', 1;

        IF @Durum = N'BITTI' OR @Bitis < SYSDATETIME()
            THROW 50031, N'Sona ermiş etkinlik iptal edilemez!', 1;

        UPDATE dbo.Etkinlikler
        SET Durum = N'IPTAL'
        WHERE EtkinlikID = @EtkinlikID;

        INSERT INTO @Biletler (BiletID)
        SELECT BiletID
        FROM dbo.Biletler WITH (UPDLOCK, HOLDLOCK)
        WHERE EtkinlikID = @EtkinlikID
          AND Durum = N'AKTIF';

        UPDATE b
        SET b.Durum = N'IPTAL'
        FROM dbo.Biletler b
        INNER JOIN @Biletler x ON x.BiletID = b.BiletID;

        UPDATE o
        SET o.OdemeDurumu = N'IADE_EDILDI'
        FROM dbo.Odemeler o
        INNER JOIN @Biletler x ON x.BiletID = o.BiletID;

        IF OBJECT_ID(N'dbo.KampanyaKullanimlari', N'U') IS NOT NULL
            UPDATE k
            SET k.KullanimSayisi = CASE WHEN k.KullanimSayisi > d.Adet THEN k.KullanimSayisi - d.Adet ELSE 0 END
            FROM dbo.Kampanyalar k
            INNER JOIN (
                SELECT kk.KampanyaID, COUNT(*) AS Adet
                FROM dbo.KampanyaKullanimlari kk
                INNER JOIN @Biletler x ON x.BiletID = kk.BiletID
                GROUP BY kk.KampanyaID
            ) d ON d.KampanyaID = k.KampanyaID;

        COMMIT TRANSACTION;

        SELECT COUNT(*) AS IadeEdilenBilet FROM @Biletler;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH;
END;
GO

/* Kapı girişi: her bilet yalnızca bir kez kullanılabilir. */
CREATE OR ALTER PROCEDURE dbo.sp_BiletKullan
    @BiletID INT
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @BiletDurum     NVARCHAR(20);
    DECLARE @KullanimTarihi DATETIME2;
    DECLARE @EtkinlikDurum  NVARCHAR(20);
    DECLARE @Bitis          DATETIME2;

    BEGIN TRY
        BEGIN TRANSACTION;

        SELECT
            @BiletDurum     = b.Durum,
            @KullanimTarihi = b.KullanimTarihi,
            @EtkinlikDurum  = e.Durum,
            @Bitis          = e.BitisTarihi
        FROM dbo.Biletler b WITH (UPDLOCK, ROWLOCK)
        INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = b.EtkinlikID
        WHERE b.BiletID = @BiletID;

        IF @BiletDurum IS NULL
            THROW 50040, N'Bilet bulunamadı!', 1;

        IF @BiletDurum <> N'AKTIF'
            THROW 50041, N'İptal edilmiş biletle giriş yapılamaz!', 1;

        IF @KullanimTarihi IS NOT NULL
            THROW 50042, N'Bu bilet daha önce kullanılmış!', 1;

        IF @EtkinlikDurum <> N'AKTIF' OR @Bitis < SYSDATETIME()
            THROW 50043, N'Etkinlik aktif değil veya sona ermiş!', 1;

        UPDATE dbo.Biletler
        SET KullanimTarihi = SYSDATETIME()
        WHERE BiletID = @BiletID;

        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH;
END;
GO
