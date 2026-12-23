USE EtkinlikDB;
SET QUOTED_IDENTIFIER ON;

/* =========================================================
   01_schema.sql
   Projenin bütün tabloları, sütunları, kısıtları ve indeksleri.
   Boş veritabanında bir kez çalıştırılır. Diğer betikler tablo
   oluşturmaz; veri, görünüm, tetikleyici ve yordam ekler.
   ========================================================= */

/* ---------- Çekirdek tablolar ---------- */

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
	SimulasyonMu BIT NOT NULL CONSTRAINT DF_Kullanicilar_SimulasyonMu DEFAULT 0,
	CONSTRAINT FK_Kullanicilar_Roller FOREIGN KEY (RolID) REFERENCES Roller(RolID)
);

CREATE TABLE Mekanlar(
	MekanID INT IDENTITY(1,1) PRIMARY KEY,
	MekanAdi NVARCHAR(50) NOT NULL,
	Sehir NVARCHAR(20) NOT NULL,
	Adres NVARCHAR(200) NOT NULL,
	Kapasite INT NOT NULL CHECK (Kapasite > 0)
);

CREATE TABLE Koltuklar(
	KoltukID INT IDENTITY(1,1) PRIMARY KEY,
	MekanID INT NOT NULL,
	BlokAd NVARCHAR(50) NOT NULL,
	SiraNo NVARCHAR(10) NOT NULL,
	KoltukNo INT NOT NULL CHECK (KoltukNo > 0),
	PlanSutun SMALLINT NULL,	-- plandaki yatay yer, yarım koltuk biriminde; NULL ise sıra ortalanır
	CONSTRAINT FK_Koltuklar_Mekanlar FOREIGN KEY (MekanID) REFERENCES Mekanlar(MekanID),
	CONSTRAINT UQ_Mekanlar_Koltuklar UNIQUE (MekanID, BlokAd, SiraNo, KoltukNo),
	CONSTRAINT CK_Koltuklar_PlanSutun CHECK (PlanSutun > 0)
);

CREATE TABLE EtkinlikKategorileri(
	KategoriID INT IDENTITY(1,1) PRIMARY KEY,
	KategoriAd NVARCHAR(50) NOT NULL UNIQUE
);

CREATE TABLE Etkinlikler(
	EtkinlikID INT IDENTITY(1,1) PRIMARY KEY,
	EtkinlikAd NVARCHAR(50) NOT NULL,
	KategoriID INT NOT NULL,
	MekanID INT NOT NULL,
	OrganizatorID INT NOT NULL,
	BaslangicTarihi DATETIME2 NOT NULL,
	BitisTarihi DATETIME2 NOT NULL,
	SatisTipi NVARCHAR(20) NOT NULL,
	Durum NVARCHAR(20) NOT NULL DEFAULT N'AKTIF',
	OlusturmaTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	Aciklama NVARCHAR(2000) NULL,
	Sanatcilar NVARCHAR(200) NULL,
	YasSiniri TINYINT NULL,
	KapiOnceDakika SMALLINT NULL,	-- kapı, başlangıçtan kaç dakika önce açılır
	GorselDosya NVARCHAR(100) NULL,	-- yalnızca dosya adı; fotoğraf app/static içindedir
	CONSTRAINT FK_Etkinlikler_Kategori FOREIGN KEY (KategoriID) REFERENCES EtkinlikKategorileri(KategoriID),
	CONSTRAINT FK_Etkinlikler_Mekanlar FOREIGN KEY (MekanID) REFERENCES Mekanlar(MekanID),
	CONSTRAINT FK_Etkinlikler_Organizator FOREIGN KEY (OrganizatorID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT CK_Etkinlikler_SatisTipi CHECK (SatisTipi IN (N'NUMARALI', N'KONTENJAN', N'KARMA')),
	CONSTRAINT CK_Etkinlikler_Durum CHECK (Durum IN (N'AKTIF', N'IPTAL', N'BITTI')),
	CONSTRAINT CK_Etkinlikler_BitisTarihi CHECK (BitisTarihi > BaslangicTarihi),
	CONSTRAINT CK_Etkinlikler_YasSiniri CHECK (YasSiniri <= 18),
	CONSTRAINT CK_Etkinlikler_KapiOnceDakika CHECK (KapiOnceDakika BETWEEN 0 AND 600)
);

CREATE TABLE BiletBolumleri(
	BolumID INT IDENTITY(1,1) PRIMARY KEY,
	EtkinlikID INT NOT NULL,
	BolumAdi NVARCHAR(60) NOT NULL,
	KoltukluMu BIT NOT NULL,
	BirimFiyat DECIMAL(10,2) NOT NULL,
	ToplamKontenjan INT NOT NULL,
	KalanKontenjan INT NOT NULL,
	CONSTRAINT FK_BiletBolumleri_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT CK_BiletBolumleri_Fiyat CHECK (BirimFiyat >= 0),
	CONSTRAINT CK_BiletBolumleri_ToplamKontenjan CHECK (ToplamKontenjan > 0),
	CONSTRAINT CK_BiletBolumleri_KalanKontenjan CHECK (KalanKontenjan >= 0 AND KalanKontenjan <= ToplamKontenjan),
	CONSTRAINT UQ_BiletBolumleri_EtkinlikBolum UNIQUE (EtkinlikID, BolumAdi)
);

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
	KullanimTarihi DATETIME2 NULL,
	CONSTRAINT FK_Biletler_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT FK_Biletler_BiletBolumleri FOREIGN KEY (BolumID) REFERENCES BiletBolumleri(BolumID),
	CONSTRAINT FK_Biletler_Kullanicilar FOREIGN KEY (KullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT FK_Biletler_Koltuklar FOREIGN KEY (KoltukID) REFERENCES Koltuklar(KoltukID),
	CONSTRAINT CK_Biletler_SatisFiyati CHECK (SatisFiyati >= 0),
	CONSTRAINT CK_Biletler_Durum CHECK (Durum IN (N'AKTIF', N'IPTAL'))
);

CREATE UNIQUE INDEX UX_Biletler_AktifKoltuk
ON Biletler (EtkinlikID, KoltukID)
WHERE KoltukID IS NOT NULL AND Durum <> N'IPTAL';

CREATE INDEX IX_Biletler_Kullanici
ON Biletler (KullaniciID);

CREATE INDEX IX_Biletler_Bolum
ON Biletler (BolumID, Durum);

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

CREATE TABLE EtkinlikYorumlari(
	YorumID INT IDENTITY(1,1) PRIMARY KEY,
	EtkinlikID INT NOT NULL,
	KullaniciID INT NOT NULL,
	Puan TINYINT NOT NULL,
	YorumMetni NVARCHAR(500) NOT NULL,
	OlusturmaTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT FK_EtkinlikYorumlari_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT FK_EtkinlikYorumlari_Kullanicilar FOREIGN KEY (KullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT CK_EtkinlikYorumlari_Puan CHECK (Puan BETWEEN 1 AND 5),
	CONSTRAINT UQ_EtkinlikYorumlari_EtkinlikKullanici UNIQUE (EtkinlikID, KullaniciID)
);

CREATE INDEX IX_EtkinlikYorumlari_Etkinlik
ON EtkinlikYorumlari (EtkinlikID);

/* ---------- Kampanya, favori ve bilet transferi ---------- */

CREATE TABLE Kampanyalar(
	KampanyaID INT IDENTITY(1,1) PRIMARY KEY,
	KampanyaKodu NVARCHAR(30) NOT NULL,
	Baslik NVARCHAR(100) NOT NULL,
	Aciklama NVARCHAR(300) NULL,
	IndirimYuzde TINYINT NOT NULL,
	EtkinlikID INT NULL,	-- NULL ise bütün etkinliklerde geçerli
	BaslangicTarihi DATETIME2 NOT NULL,
	BitisTarihi DATETIME2 NOT NULL,
	KullanimLimiti INT NOT NULL,
	KullanimSayisi INT NOT NULL DEFAULT 0,
	AktifMi BIT NOT NULL DEFAULT 1,
	OlusturmaTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT UQ_Kampanyalar_Kod UNIQUE (KampanyaKodu),
	CONSTRAINT FK_Kampanyalar_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT CK_Kampanyalar_Indirim CHECK (IndirimYuzde BETWEEN 1 AND 90),
	CONSTRAINT CK_Kampanyalar_Tarih CHECK (BitisTarihi > BaslangicTarihi),
	CONSTRAINT CK_Kampanyalar_Limit CHECK (KullanimLimiti > 0 AND KullanimSayisi >= 0 AND KullanimSayisi <= KullanimLimiti)
);

CREATE TABLE KampanyaKullanimlari(
	KullanimID INT IDENTITY(1,1) PRIMARY KEY,
	KampanyaID INT NOT NULL,
	BiletID INT NOT NULL,
	IndirimTutari DECIMAL(10,2) NOT NULL,
	KullanimTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT FK_KampanyaKullanimlari_Kampanyalar FOREIGN KEY (KampanyaID) REFERENCES Kampanyalar(KampanyaID),
	CONSTRAINT FK_KampanyaKullanimlari_Biletler FOREIGN KEY (BiletID) REFERENCES Biletler(BiletID),
	CONSTRAINT UQ_KampanyaKullanimlari_Bilet UNIQUE (BiletID),
	CONSTRAINT CK_KampanyaKullanimlari_Tutar CHECK (IndirimTutari >= 0)
);

CREATE TABLE Favoriler(
	FavoriID INT IDENTITY(1,1) PRIMARY KEY,
	KullaniciID INT NOT NULL,
	EtkinlikID INT NOT NULL,
	EklenmeTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT FK_Favoriler_Kullanicilar FOREIGN KEY (KullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT FK_Favoriler_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT UQ_Favoriler_KullaniciEtkinlik UNIQUE (KullaniciID, EtkinlikID)
);

CREATE TABLE BiletTransferleri(
	TransferID INT IDENTITY(1,1) PRIMARY KEY,
	BiletID INT NOT NULL,
	GonderenKullaniciID INT NOT NULL,
	AliciKullaniciID INT NOT NULL,
	TransferNotu NVARCHAR(200) NULL,
	TransferTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT FK_BiletTransferleri_Biletler FOREIGN KEY (BiletID) REFERENCES Biletler(BiletID),
	CONSTRAINT FK_BiletTransferleri_Gonderen FOREIGN KEY (GonderenKullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT FK_BiletTransferleri_Alici FOREIGN KEY (AliciKullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT CK_BiletTransferleri_FarkliKisi CHECK (GonderenKullaniciID <> AliciKullaniciID)
);

CREATE INDEX IX_BiletTransferleri_Bilet
ON BiletTransferleri (BiletID);

/* ---------- İşlem geçmişi, bekleme listesi ve bildirimler ---------- */

CREATE TABLE IslemGecmisi(
	IslemID INT IDENTITY(1,1) PRIMARY KEY,
	TabloAdi NVARCHAR(50) NOT NULL,
	KayitID INT NOT NULL,
	Islem NVARCHAR(30) NOT NULL,
	EskiDeger NVARCHAR(200) NULL,
	YeniDeger NVARCHAR(200) NULL,
	YapanKullaniciID INT NULL,	-- SSMS'ten yapılan değişiklikte NULL kalır
	IslemTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT FK_IslemGecmisi_Kullanicilar FOREIGN KEY (YapanKullaniciID) REFERENCES Kullanicilar(KullaniciID)
);

CREATE INDEX IX_IslemGecmisi_Kayit
ON IslemGecmisi (TabloAdi, KayitID);

CREATE TABLE BeklemeListesi(
	BeklemeID INT IDENTITY(1,1) PRIMARY KEY,
	EtkinlikID INT NOT NULL,
	KullaniciID INT NOT NULL,
	Durum NVARCHAR(20) NOT NULL DEFAULT N'BEKLIYOR',
	KayitTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	BildirimTarihi DATETIME2 NULL,
	CONSTRAINT FK_BeklemeListesi_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT FK_BeklemeListesi_Kullanicilar FOREIGN KEY (KullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT CK_BeklemeListesi_Durum CHECK (Durum IN (N'BEKLIYOR', N'BILDIRILDI', N'SATIN_ALDI', N'AYRILDI', N'KAPANDI'))
);

/* Kişi aynı etkinlikte yalnızca bir kez sırada bekleyebilir; eski kayıtlar geçmiş olarak kalır. */
CREATE UNIQUE INDEX UX_BeklemeListesi_Bekleyen
ON BeklemeListesi (EtkinlikID, KullaniciID)
WHERE Durum = N'BEKLIYOR';

CREATE TABLE Bildirimler(
	BildirimID INT IDENTITY(1,1) PRIMARY KEY,
	KullaniciID INT NOT NULL,
	EtkinlikID INT NULL,
	Baslik NVARCHAR(100) NOT NULL,
	Mesaj NVARCHAR(300) NOT NULL,
	OkunduMu BIT NOT NULL DEFAULT 0,
	OlusturmaTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT FK_Bildirimler_Kullanicilar FOREIGN KEY (KullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT FK_Bildirimler_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID)
);

CREATE INDEX IX_Bildirimler_Kullanici
ON Bildirimler (KullaniciID, OkunduMu);

/* ---------- Koltuk tutma ve organizatör takibi ---------- */

CREATE TABLE KoltukTutmalari(
	TutmaID INT IDENTITY(1,1) PRIMARY KEY,
	EtkinlikID INT NOT NULL,
	BolumID INT NOT NULL,
	KoltukID INT NOT NULL,
	KullaniciID INT NOT NULL,
	BitisTarihi DATETIME2 NOT NULL,
	CONSTRAINT FK_KoltukTutmalari_Etkinlikler FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT FK_KoltukTutmalari_BiletBolumleri FOREIGN KEY (BolumID) REFERENCES BiletBolumleri(BolumID),
	CONSTRAINT FK_KoltukTutmalari_Koltuklar FOREIGN KEY (KoltukID) REFERENCES Koltuklar(KoltukID),
	CONSTRAINT FK_KoltukTutmalari_Kullanicilar FOREIGN KEY (KullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT UX_KoltukTutmalari_Koltuk UNIQUE (EtkinlikID, KoltukID)
);

CREATE INDEX IX_KoltukTutmalari_Kullanici
ON KoltukTutmalari (KullaniciID);

CREATE TABLE OrganizatorTakip(
	KullaniciID INT NOT NULL,
	OrganizatorID INT NOT NULL,
	TakipTarihi DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
	CONSTRAINT PK_OrganizatorTakip PRIMARY KEY (KullaniciID, OrganizatorID),
	CONSTRAINT FK_OrganizatorTakip_Kullanici FOREIGN KEY (KullaniciID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT FK_OrganizatorTakip_Organizator FOREIGN KEY (OrganizatorID) REFERENCES Kullanicilar(KullaniciID),
	CONSTRAINT CK_OrganizatorTakip_Kendisi CHECK (KullaniciID <> OrganizatorID)
);

CREATE INDEX IX_OrganizatorTakip_Organizator
ON OrganizatorTakip (OrganizatorID);

/* ---------- Geçmiş gösterimler (doluluk tahmini) ---------- */

CREATE TABLE GecmisOyunlar(
	OyunID INT IDENTITY(1,1) CONSTRAINT PK_GecmisOyunlar PRIMARY KEY,
	OyunAdi NVARCHAR(150) NOT NULL,
	Tur NVARCHAR(20) NOT NULL,
	CONSTRAINT CK_GecmisOyunlar_Tur CHECK (Tur IN (N'Yetişkin', N'Çocuk', N'Müzikal')),
	CONSTRAINT UQ_GecmisOyunlar UNIQUE (OyunAdi, Tur)
);

CREATE TABLE GecmisGosterimler(
	GosterimID INT IDENTITY(1,1) CONSTRAINT PK_GecmisGosterimler PRIMARY KEY,
	MekanID INT NOT NULL,
	OyunID INT NOT NULL,
	Tarih DATETIME2(0) NOT NULL,
	SeyirciSayisi INT NOT NULL,
	DislamaNedeni NVARCHAR(40) NULL,	-- doluysa kayıt güvenilir değildir, hesaba katılmaz
	CONSTRAINT FK_GecmisGosterimler_Mekan FOREIGN KEY (MekanID) REFERENCES Mekanlar(MekanID),
	CONSTRAINT FK_GecmisGosterimler_Oyun FOREIGN KEY (OyunID) REFERENCES GecmisOyunlar(OyunID),
	CONSTRAINT CK_GecmisGosterimler_Seyirci CHECK (SeyirciSayisi > 0),
	CONSTRAINT UQ_GecmisGosterimler UNIQUE (MekanID, Tarih, OyunID)
);

/* ---------- Simülasyon etkinlikleri ve fotoğraf kaynakları ---------- */

CREATE TABLE SimulasyonEtkinlikleri(
	EtkinlikID INT NOT NULL,
	KaynakNo INT NOT NULL,
	KaynakAd NVARCHAR(100) NOT NULL,
	KaynakMekan NVARCHAR(100) NOT NULL,
	KaynakSehir NVARCHAR(60) NOT NULL,
	KaynakTarih DATETIME2(0) NOT NULL,
	KaynakBilet INT NOT NULL,
	CONSTRAINT PK_SimulasyonEtkinlikleri PRIMARY KEY (EtkinlikID),
	CONSTRAINT FK_SimulasyonEtkinlikleri_Etkinlik FOREIGN KEY (EtkinlikID) REFERENCES Etkinlikler(EtkinlikID),
	CONSTRAINT UQ_SimulasyonEtkinlikleri UNIQUE (KaynakNo)
);

CREATE TABLE FotografKaynaklari(
	GorselDosya NVARCHAR(100) NOT NULL,
	Yazar NVARCHAR(200) NOT NULL,
	Lisans NVARCHAR(60) NOT NULL,
	LisansUrl NVARCHAR(300) NULL,
	KaynakUrl NVARCHAR(600) NOT NULL,
	CONSTRAINT PK_FotografKaynaklari PRIMARY KEY (GorselDosya)
);
