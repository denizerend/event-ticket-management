USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

/* =========================================================
   05_ek_ozellikler.sql
   Bilet transferi yordamı; örnek kampanya, favori ve yorumlar.
   01 -> 02 -> 03 betiklerinden sonra çalıştırılır.
   Tekrar çalıştırılabilir (idempotent).
   ========================================================= */
GO

CREATE OR ALTER PROCEDURE dbo.sp_BiletTransfer
    @BiletID          INT,
    @AliciKullaniciID INT,
    @TransferNotu     NVARCHAR(200) = NULL
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @GonderenID    INT;
    DECLARE @BiletDurum    NVARCHAR(20);
    DECLARE @EtkinlikDurum NVARCHAR(20);
    DECLARE @Baslangic     DATETIME2;
    DECLARE @Kullanim      DATETIME2;

    BEGIN TRY
        BEGIN TRANSACTION;

        SELECT
            @GonderenID    = b.KullaniciID,
            @BiletDurum    = b.Durum,
            @EtkinlikDurum = e.Durum,
            @Baslangic     = e.BaslangicTarihi,
            @Kullanim      = b.KullanimTarihi
        FROM dbo.Biletler b WITH (UPDLOCK, ROWLOCK)
        INNER JOIN dbo.Etkinlikler e ON e.EtkinlikID = b.EtkinlikID
        WHERE b.BiletID = @BiletID;

        IF @GonderenID IS NULL
            THROW 50020, N'Transfer edilecek bilet bulunamadı!', 1;

        IF @BiletDurum <> N'AKTIF'
            THROW 50021, N'Yalnızca aktif biletler transfer edilebilir!', 1;

        IF @Kullanim IS NOT NULL
            THROW 50025, N'Kapıda kullanılmış bilet transfer edilemez!', 1;

        IF @EtkinlikDurum <> N'AKTIF' OR @Baslangic <= SYSDATETIME()
            THROW 50022, N'Başlamış, sona ermiş veya iptal edilmiş etkinliklerin biletleri transfer edilemez!', 1;

        IF NOT EXISTS (SELECT 1 FROM dbo.Kullanicilar WHERE KullaniciID = @AliciKullaniciID)
            THROW 50023, N'Alıcı kullanıcı bulunamadı!', 1;

        IF @AliciKullaniciID = @GonderenID
            THROW 50024, N'Bilet zaten bu kullanıcıya ait!', 1;

        /* Yeni sahibe yeni QR kodu: eski kod kapıda geçersiz olur. */
        UPDATE dbo.Biletler
        SET KullaniciID = @AliciKullaniciID,
            BiletKodu   = NEWID()
        WHERE BiletID = @BiletID;

        INSERT INTO dbo.BiletTransferleri (BiletID, GonderenKullaniciID, AliciKullaniciID, TransferNotu)
        VALUES (@BiletID, @GonderenID, @AliciKullaniciID, @TransferNotu);

        COMMIT TRANSACTION;

        SELECT BiletID, BiletKodu, KullaniciID
        FROM dbo.Biletler
        WHERE BiletID = @BiletID;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        THROW;
    END CATCH;
END;
GO

/* ---------- Örnek veriler ---------- */

IF NOT EXISTS (SELECT 1 FROM dbo.Kampanyalar)
BEGIN
    INSERT INTO dbo.Kampanyalar
        (KampanyaKodu, Baslik, Aciklama, IndirimYuzde, EtkinlikID, BaslangicTarihi, BitisTarihi, KullanimLimiti, KullanimSayisi, AktifMi)
    VALUES
        (N'YILBASI25',  N'Yılbaşı Özel İndirimi',     N'Tüm etkinliklerde geçerli yılbaşı kampanyası.',             25, NULL, DATEADD(DAY, -10, SYSDATETIME()), DATEADD(DAY, 40,  SYSDATETIME()), 100, 0, 1),
        (N'OGRENCI15',  N'Öğrenci İndirimi',          N'Öğrencilere tüm etkinliklerde %15 indirim.',                15, NULL, DATEADD(DAY, -30, SYSDATETIME()), DATEADD(DAY, 120, SYSDATETIME()), 200, 0, 1),
        (N'MOROTESI20', N'Mor ve Ötesi Hayran Kodu',  N'Yalnızca Mor ve Ötesi Senfonik Konser biletlerinde geçerli.', 20, 1,    DATEADD(DAY, -5,  SYSDATETIME()), DATEADD(DAY, 30,  SYSDATETIME()), 30,  0, 1),
        (N'TARKAN10',   N'Tarkan Açıkhava Fırsatı',   N'İzmir Açıkhava konseri için özel indirim.',                 10, 6,    DATEADD(DAY, -5,  SYSDATETIME()), DATEADD(DAY, 60,  SYSDATETIME()), 50,  0, 1),
        (N'ERKENKUS',   N'Erken Kuş Bileti',          N'İlk 5 bilete özel %40 indirim.',                            40, NULL, DATEADD(DAY, -20, SYSDATETIME()), DATEADD(DAY, 20,  SYSDATETIME()), 5,   5, 1),
        (N'YAZ2026',    N'Yaz Festivali Kampanyası',  N'Sona ermiş yaz kampanyası.',                                30, NULL, DATEADD(DAY, -200, SYSDATETIME()), DATEADD(DAY, -100, SYSDATETIME()), 50, 0, 1);
END;
GO

IF NOT EXISTS (SELECT 1 FROM dbo.Favoriler)
BEGIN
    INSERT INTO dbo.Favoriler (KullaniciID, EtkinlikID)
    VALUES (4, 1), (4, 6), (5, 7), (6, 2), (6, 3);
END;
GO

IF NOT EXISTS (SELECT 1 FROM dbo.EtkinlikYorumlari)
BEGIN
    INSERT INTO dbo.EtkinlikYorumlari (EtkinlikID, KullaniciID, Puan, YorumMetni, OlusturmaTarihi)
    VALUES
        (1, 4,  5, N'Senfonik orkestra ile Mor ve Ötesi akustik olarak inanılmazdı, Zorlu PSM ses sistemi kusursuzdu!', '2026-06-12 19:20:00'),
        (1, 5,  5, N'VIP Blok görüş açısı harikaydı, sahne ışıkları ve düzenleme beklentimin çok üstündeydi.', '2026-06-13 11:45:00'),
        (1, 10, 4, N'Sahne önü ayakta bölümü çok enerjikti ancak girişte kısa bir sıra oluştu, yine de harika geceydi.', '2026-06-14 22:10:00'),
        (2, 6,  5, N'Hamlet yorumu ve sahne dekoru büyüleyiciydi. Tiyatro severler kesinlikle kaçırmamalı.', '2026-06-15 16:30:00'),
        (2, 11, 4, N'Oyunculuklar çok güçlüydü, A Blok 2. sıradan sahne tüm detaylarıyla net görünüyordu.', '2026-06-16 14:15:00'),
        (3, 7,  5, N'KüçükÇiftlik Park yaz atmosferi şahane, ses ve organizasyon çok akıcıydı.', '2026-06-16 18:00:00'),
        (4, 12, 5, N'Baştan sona kahkaha dolu bir geceydi! ATO Congresium salon akustiği gayet iyiydi.', '2026-06-17 21:05:00'),
        (4, 13, 4, N'Balkon ön sıradan izledim, görüş gayet rahattı. Çok keyifli bir gösteri.', '2026-06-18 10:25:00'),
        (6, 4,  5, N'İzmir Açıkhava sahnesinde Tarkan enerjisi bambaşka! Tribün A koltukları çok rahattı.', '2026-06-18 17:40:00'),
        (7, 14, 5, N'Aspendos Antik Tiyatro atmosferinde Kuğu Gölü izlemek unutulmaz bir deneyimdi.', '2026-06-19 09:50:00'),
        (7, 15, 5, N'Biletlerin %100 dolmasına hiç şaşırmadım, orkestra ve balerinler ayakta alkışlandı.', '2026-06-19 13:15:00'),
        (8, 5,  4, N'Bursa Gençlik Rock Festivali enerjisi müthişti, avlu ayakta alanı çok keyifliydi.', '2026-06-19 20:00:00'),
        (9, 10, 5, N'Büyük final atmosferi ve dev LED sahne prodüksiyonu efsaneydi!', '2026-05-16 12:00:00');
END;
GO
