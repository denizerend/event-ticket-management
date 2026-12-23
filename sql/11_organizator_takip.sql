USE EtkinlikDB;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

/* =========================================================
   11_organizator_takip.sql
   Kullanıcı bir organizatörü takip eder; organizatör yeni etkinlik
   açınca takipçilerine tetikleyiciyle bildirim gider.
   06 betiğinden sonra çalıştırılır. Tekrar çalıştırılabilir.
   ========================================================= */
GO

CREATE OR ALTER TRIGGER dbo.trg_Etkinlikler_TakipBildir
ON dbo.Etkinlikler
AFTER INSERT
AS
BEGIN
    SET NOCOUNT ON;

    INSERT INTO dbo.Bildirimler (KullaniciID, EtkinlikID, Baslik, Mesaj)
    SELECT t.KullaniciID, i.EtkinlikID, N'Takip ettiğiniz organizatörden yeni etkinlik',
           u.AdSoyad + N' yeni bir etkinlik açtı: ' + i.EtkinlikAd + N', '
           + CONVERT(NVARCHAR(10), i.BaslangicTarihi, 104) + N', ' + m.MekanAdi + N'.'
    FROM inserted i
    INNER JOIN dbo.OrganizatorTakip t ON t.OrganizatorID = i.OrganizatorID
    INNER JOIN dbo.Kullanicilar u     ON u.KullaniciID = i.OrganizatorID
    INNER JOIN dbo.Mekanlar m         ON m.MekanID = i.MekanID
    WHERE i.Durum = N'AKTIF'
      AND i.BaslangicTarihi > SYSDATETIME();
END;
GO
