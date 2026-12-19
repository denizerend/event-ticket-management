USE EtkinlikBiletDB;

 CREATE TABLE Roller(
	
	RolID INT IDENTITY(1,1) PRIMARY KEY,
	RolAdi NVARCHAR(50) NOT NULL UNIQUE

	);
CREATE TABLE Kullanicilar(
	
	KullaniciID INT IDENTITY(1,1) PRIMARY KEY,  
	AdSoyad NVARCHAR(50) NOT NULL,
	Eposta VARCHAR(100) NOT NULL UNIQUE,
	Tel NVARCHAR(20) NOT NULL UNIQUE,
	SifreHash NVARCHAR(256) NOT NULL,
	RolID INT NOT NULL,
	KayitTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT FK_Kullanicilar_Roller FOREIGN KEY (RolID) REFERENCES Roller(RolID)

	);
CREATE TABLE Mekanlar(
	
	MekanID INT IDENTITY(1,1) PRIMARY KEY,
	MekanAdi NVARCHAR(50) NOT NULL,
	Sehir NVARCHAR(20) NOT NULL,
	Adres NVARCHAR(200) NOT NULL,
	Kapasite INT NOT NULL CHECK (Kapasite > 0)

);
GO
CREATE TABLE Koltuklar(

	KoltukID INT IDENTITY(1,1) PRIMARY KEY,
	MekanID INT NOT NULL ,
	BlokAd NVARCHAR(50) NOT NULL ,
	SiraNo NVARCHAR(10) NOT NULL ,
	KoltukNo INT NOT NULL CHECK (KoltukNo>0) ,
	CONSTRAINT FK_Koltuklar_Mekanlar FOREIGN KEY (MekanID) REFERENCES Mekanlar(MekanID), 
	CONSTRAINT UQ_Mekanlar_Koltuklar UNIQUE (MekanID,BlokAd,SiraNo,KoltukNo)

);
GO
CREATE TABLE EtkinlikKategorileri(
	
	KategoriID INT IDENTITY(1,1) PRIMARY KEY,
	KategoriAd NVARCHAR(50) NOT NULL UNIQUE,

);
GO
CREATE TABLE Etkinlikler(
	
	EtkinlikID INT IDENTITY(1,1) PRIMARY KEY,
	EtkinlikAd NVARCHAR(50) NOT NULL,
	KategoriID INT NOT NULL,
	MekanID INT NOT NULL,
	OrganizatorID INT NOT NULL,
	BaslangicTarihi DATETIME2 NOT NULL,	
	BitisTarihi DATETIME2 NOT NULL ,
	SatisTipi NVARCHAR(20) NOT NULL,
	Durum NVARCHAR(20) NOT NULL DEFAULT N'AKTIF',
	OlusturmaTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),

	CONSTRAINT FK_Etkinlikler_Kategori FOREIGN KEY (KategoriID) REFERENCES EtkinlikKategorileri(KategoriID),
	CONSTRAINT FK_Etkinlikler_Mekanlar FOREIGN KEY (MekanID) REFERENCES Mekanlar(MekanID),
	CONSTRAINT FK_Etkinlikler_Organizator FOREIGN KEY (OrganizatorID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT CK_Etkinlikler_SatisTipi CHECK (SatisTipi IN (N'NUMARALI',N'KONTENJAN',N'KARMA')),
	CONSTRAINT CK_Etkinlikler_Durum CHECK (Durum IN (N'AKTIF',N'IPTAL',N'BITTI')),
	CONSTRAINT CK_Etkinlikler_BitisTarihi CHECK (BitisTarihi > BaslangicTarihi)
	 
);
GO

-- 7. Bilet Bölümleri (Kategori / Tribün / Kontenjan ve Fiyat Tanımları)
-- Not: Ders notlarıyla uyumluluk için bölüm adı sütunu BolumAdi olarak tanımlanmıştır.
CREATE TABLE BiletBolumleri(
	BolumID INT IDENTITY(1,1) PRIMARY KEY,
	EtkinlikID INT NOT NULL,
	BolumAdi NVARCHAR(60) NOT NULL,
	KoltukluMu BIT NOT NULL, -- 1 = Numaralı Koltuk, 0 = Kontenjanlı Ayakta
	BirimFiyat DECIMAL(10,2) NOT NULL,
	ToplamKontenjan INT NOT NULL,
	KalanKontenjan INT NOT NULL,

	CONSTRAINT FK_BiletBolumleri_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT CK_BiletBolumleri_Fiyat CHECK (BirimFiyat >= 0),
	CONSTRAINT CK_BiletBolumleri_ToplamKontenjan CHECK (ToplamKontenjan > 0),
	CONSTRAINT CK_BiletBolumleri_KalanKontenjan CHECK (KalanKontenjan >= 0 AND KalanKontenjan <= ToplamKontenjan),
	CONSTRAINT UQ_BiletBolumleri_EtkinlikBolum UNIQUE (EtkinlikID, BolumAdi)
);
GO

SET QUOTED_IDENTIFIER ON;
GO

-- 8. Biletler (Satılan / İptal Edilen Bilet Kayıtları)
CREATE TABLE Biletler(
	BiletID INT IDENTITY(1,1) PRIMARY KEY,
	BiletKodu UNIQUEIDENTIFIER NOT NULL DEFAULT NEWID() UNIQUE,
	EtkinlikID INT NOT NULL,
	BolumID INT NOT NULL,
	KullaniciID INT NOT NULL,
	KoltukID INT NULL,
	SatisFiyati DECIMAL(10,2) NOT NULL,
	SatisTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	Durum NVARCHAR(20) NOT NULL DEFAULT N'AKTIF',

	CONSTRAINT FK_Biletler_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT FK_Biletler_BiletBolumleri FOREIGN KEY (BolumID) REFERENCES BiletBolumleri(BolumID),
	CONSTRAINT FK_Biletler_Kullanicilar FOREIGN KEY (KullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT FK_Biletler_Koltuklar FOREIGN KEY (KoltukID) REFERENCES Koltuklar(KoltukID),
	CONSTRAINT CK_Biletler_SatisFiyati CHECK (SatisFiyati >= 0),
	CONSTRAINT CK_Biletler_Durum CHECK (Durum IN (N'AKTIF', N'IPTAL'))
);
GO

-- Filtered Unique Index: Aynı etkinlikte aktif bir koltuk yalnızca bir kez satılabilir;
-- iptal edilen biletlerin koltuğu tekrar satılabilir ve kontenjanlı (KoltukID IS NULL) biletler kısıtlanmaz.
SET QUOTED_IDENTIFIER ON;
GO

CREATE UNIQUE INDEX UX_Biletler_AktifKoltuk
ON Biletler (EtkinlikID, KoltukID)
WHERE KoltukID IS NOT NULL AND Durum <> N'IPTAL';

CREATE INDEX IX_Biletler_Kullanici
ON Biletler (KullaniciID);
GO

-- 9. Ödemeler (Biletler ile 1:1 İlişkili Ödeme ve İade Kayıtları)
CREATE TABLE Odemeler(
	OdemeID INT IDENTITY(1,1) PRIMARY KEY,
	BiletID INT NOT NULL UNIQUE,
	Tutar DECIMAL(10,2) NOT NULL,
	OdemeYontemi NVARCHAR(30) NOT NULL,
	OdemeDurumu NVARCHAR(20) NOT NULL DEFAULT N'TAMAMLANDI',
	OdemeTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),

	CONSTRAINT FK_Odemeler_Biletler FOREIGN KEY (BiletID) REFERENCES Biletler(BiletID),
	CONSTRAINT CK_Odemeler_Tutar CHECK (Tutar >= 0),
	CONSTRAINT CK_Odemeler_Yontem CHECK (OdemeYontemi IN (N'KREDI_KARTI', N'BANKA_KARTI', N'HAVALE')),
	CONSTRAINT CK_Odemeler_Durum CHECK (OdemeDurumu IN (N'TAMAMLANDI', N'IADE_EDILDI', N'BEKLEMEDE'))
);
GO