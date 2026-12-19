USE EtkinlikBiletDB;
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* ============================================================================
   ETKİNLİK VE BİLET SATIŞ / KONTENJAN YÖNETİM SİSTEMİ
   03_logic.sql — Tetikleyiciler (Triggers) ve Saklı Yordamlar (Stored Procedures)
   Not: dbo.Biletler tablosunda Filtered Unique Index (UX_Biletler_AktifKoltuk)
   bulunduğu için tüm batch'lerde SET QUOTED_IDENTIFIER ON zorunludur.
============================================================================ */

/* ----------------------------------------------------------------------------
   1. TRIGGER: dbo.trg_BiletEklendi_KontenjanDus
   Amaç: dbo.Biletler tablosuna AKTIF durumda yeni bilet(ler) eklendiğinde,
   ilgili BiletBolumleri.KalanKontenjan değerini küme tabanlı (multi-row safe)
   olarak otomatik düşürür. Kontenjan 0'ın altına inerse tablo üzerindeki
   CK_BiletBolumleri_KalanKontenjan kısıtı işlemi otomatik geri alır.
---------------------------------------------------------------------------- */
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

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* ----------------------------------------------------------------------------
   2. TRIGGER: dbo.trg_BiletDurum_KontenjanGuncelle
   Amaç: dbo.Biletler tablosunda Durum güncellendiğinde:
     - AKTIF -> IPTAL geçişinde KalanKontenjan değerini +1 artırır (iade).
     - IPTAL -> AKTIF geçişinde KalanKontenjan değerini -1 azaltır.
   Toplu (multi-row) UPDATE işlemlerine karşı tamamen güvenlidir.
---------------------------------------------------------------------------- */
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

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* ----------------------------------------------------------------------------
   3. STORED PROCEDURE: dbo.sp_BiletSatinAl
   Amaç: Tek bir atomik TRANSACTION içinde:
     - Kullanıcı, etkinlik durumu, bölüm aidiyeti ve kalan kontenjan kontrolü,
     - Hibrit satış kuralı kontrolü (KoltukluMu = 1 ise koltuk ve blok uyumu zorunlu;
       KoltukluMu = 0 ise koltuk seçilemez),
     - Aktif koltuk çakışma kontrolü,
     - Bilet kaydı oluşturma (Trigger kontenjanı otomatik 1 düşürür),
     - 1:1 Ödeme kaydı oluşturma
   işlemlerini yürütür; herhangi bir hatada ROLLBACK yaparak veri bütünlüğünü korur.
---------------------------------------------------------------------------- */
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

        -- 1) Kullanıcı doğrulaması
        IF NOT EXISTS (SELECT 1 FROM dbo.Kullanicilar WHERE KullaniciID = @KullaniciID)
            THROW 50001, N'Belirtilen kullanıcı bulunamadı!', 1;

        -- 2) Etkinlik varlık ve aktiflik doğrulaması
        SELECT
            @MekanID       = e.MekanID,
            @EtkinlikDurum = e.Durum
        FROM dbo.Etkinlikler e
        WHERE e.EtkinlikID = @EtkinlikID;

        IF @MekanID IS NULL OR @EtkinlikDurum <> N'AKTIF'
            THROW 50002, N'Etkinlik bulunamadı veya satışa aktif değil!', 1;

        -- 3) Ödeme yöntemi doğrulaması
        IF @OdemeYontemi IS NULL OR @OdemeYontemi NOT IN (N'KREDI_KARTI', N'BANKA_KARTI', N'HAVALE')
            THROW 50008, N'Geçersiz ödeme yöntemi! (KREDI_KARTI, BANKA_KARTI veya HAVALE olmalıdır)', 1;

        -- 4) Bilet bölümü doğrulaması ve satır kilidi (eşzamanlı satış güvenliği için UPDLOCK)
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

        -- 5) Kontenjan kontrolü
        IF @KalanKontenjan <= 0
            THROW 50003, N'Seçilen bilet bölümünde kontenjan kalmamıştır!', 1;

        -- 6) Hibrit satış (Numaralı Koltuk vs Kontenjanlı Ayakta) kuralları
        IF @KoltukluMu = 1 AND @KoltukID IS NULL
            THROW 50004, N'Numaralı bölüm için koltuk seçimi zorunludur!', 1;

        IF @KoltukluMu = 0 AND @KoltukID IS NOT NULL
            THROW 50005, N'Kontenjanlı (ayakta) bölümde koltuk seçilemez!', 1;

        IF @KoltukluMu = 1
        BEGIN
            -- Seçilen koltuk etkinliğin mekanına ve bölümün blok adına ait olmalıdır
            IF NOT EXISTS (
                SELECT 1
                FROM dbo.Koltuklar k
                WHERE k.KoltukID = @KoltukID
                  AND k.MekanID  = @MekanID
                  AND @BolumAdi LIKE k.BlokAd + N'%'
            )
                THROW 50006, N'Seçilen koltuk bu mekan veya bilet bölümü ile uyumlu değildir!', 1;

            -- Seçilen koltuk bu etkinlikte aktif olarak satılmamış olmalıdır
            IF EXISTS (
                SELECT 1
                FROM dbo.Biletler b WITH (UPDLOCK, HOLDLOCK)
                WHERE b.EtkinlikID = @EtkinlikID
                  AND b.KoltukID   = @KoltukID
                  AND b.Durum     <> N'IPTAL'
            )
                THROW 50007, N'Seçilen koltuk bu etkinlik için zaten satılmıştır!', 1;
        END;

        -- 7) Bilet kaydını oluştur (trg_BiletEklendi_KontenjanDus kontenjanı otomatik 1 düşürür)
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

        -- 8) 1:1 Ödeme kaydını oluştur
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

        -- Oluşturulan bilet bilgisini döndür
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

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* ----------------------------------------------------------------------------
   4. STORED PROCEDURE: dbo.sp_BiletIptal
   Amaç: Aktif bir bileti atomik TRANSACTION içinde iptal eder:
     - Biletler.Durum = N'IPTAL' yapılır (Trigger kontenjanı +1 iade eder ve
       UX_Biletler_AktifKoltuk filtresi sayesinde koltuk tekrar boşa çıkar),
     - Odemeler.OdemeDurumu = N'IADE_EDILDI' olarak güncellenir.
---------------------------------------------------------------------------- */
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

        -- Bileti iptal et (trg_BiletDurum_KontenjanGuncelle kontenjanı +1 artırır)
        UPDATE dbo.Biletler
        SET Durum = N'IPTAL'
        WHERE BiletID = @BiletID;

        -- İlişkili 1:1 ödemeyi iade edildi olarak işaretle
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
GO
