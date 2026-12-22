# Etkinlik ve Bilet Satış / Kontenjan Yönetim Sistemi (`EtkinlikBiletDB`)

![MS SQL Server 2022](https://img.shields.io/badge/MS_SQL_Server-2022-CC2927?style=for-the-badge&logo=microsoftsqlserver&logoColor=white)
![T-SQL](https://img.shields.io/badge/T--SQL-ACID_%26_Triggers-0078D4?style=for-the-badge&logo=microsoft&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![pyodbc](https://img.shields.io/badge/pyodbc-5.x-2B5B84?style=for-the-badge&logo=databricks&logoColor=white)
![Flask 3](https://img.shields.io/badge/Flask-3.x-000000?style=for-the-badge&logo=flask&logoColor=white)

**Etkinlik ve Bilet Satış / Kontenjan Yönetim Sistemi (`Etkinlik Biletverse`)**, konser, tiyatro, festival, stand-up ve e-spor organizasyonlarında **numaralı koltuk (`NUMARALI`)**, **genel giriş kota (`KONTENJAN`)** ve her iki modeli tek etkinlikte birleştiren **hibrit (`KARMA`)** biletleme senaryolarını ilişkisel veritabanı katmanında yöneten uçtan uca bir veritabanı ve web platformudur.

İş kurallarının tamamı yalnızca uygulama koduna bırakılmadan doğrudan **MS SQL Server (`EtkinlikBiletDB`)** üzerinde **14 tabloluk 3NF şema kısıtları (`CHECK`, `UNIQUE`, `FOREIGN KEY`)**, **Filtered Unique Index (`UX_Biletler_AktifKoltuk`)**, **küme tabanlı (multi-row safe) Trigger'lar**, **ACID Transaction + `UPDLOCK/ROWLOCK` kilitlemeli Stored Procedure'ler (`sp_BiletSatinAl`, `sp_BiletIptal`, `sp_BiletTransfer`)** ve **kartezyen çarpım (fan-out) korumalı CTE View (`vw_EtkinlikRaporu`)** ile güvence altına alınmıştır.

---

## Teknoloji Yığını

| Katman | Teknoloji | Mimari Rolü |
| :--- | :--- | :--- |
| **İlişkisel Veritabanı** | **MS SQL Server 2022** | **14 tablo & 86 sütunluk 3NF** ilişkisel veri modeli, **21 Foreign Key**, `CHECK`/`UNIQUE` kısıtları ve Filtered Unique Index |
| **Veritabanı Programlama** | **T-SQL** | 3 atomik saklı yordam (`sp_BiletSatinAl`, `sp_BiletIptal`, `sp_BiletTransfer`), 2 küme tabanlı kontenjan tetikleyicisi ve CTE raporlama görünümü (`vw_EtkinlikRaporu`) |
| **Arka Uç (Backend)** | **Python 3.11+ & Flask 3** | Rol tabanlı oturum yönetimi (`ADMIN` / `ORGANIZATOR` / `MUSTERI`), çevrimdışı SVG QR üretimi (`qrcode`), dinamik koltuk/kupon JSON API'leri ve Excel uyumlu CSV dışa aktarma |
| **Veri Erişim Katmanı** | **pyodbc 5.x** | ORM kullanmadan doğrudan parametreli (`?`) T-SQL sorguları, `autocommit=False` atomik oturum yönetimi ve Türkçe SQL hata ayrıştırıcısı |
| **Arayüz (UI / UX)** | **Modern Koyu Sinema Teması** | Sinematik Hero vitrin kaydırıcısı, yarı saydam gerçek gösteri fotoğraflı kartlar, tam ekran arama (`Ctrl+K`), 3 adımlı bilet sihirbazı, aylık takvim ve görsel ciro grafikleri |

---

## Mimari ve Fonksiyonel Öne Çıkanlar

### 1. Hibrit Biletleme Modeli (`NUMARALI` + `KONTENJAN` + `KARMA`) & Toplu Satış
- `Etkinlikler.SatisTipi` sütunu `NUMARALI`, `KONTENJAN` ve `KARMA` modellerini destekler; alt kırılımda `BiletBolumleri.KoltukluMu` (`BIT`) alanı her bölümün davranışını belirler.
- **`KoltukluMu = 1` (Numaralı Koltuk):** Görsel sahne haritasından tek veya **çoklu koltuk** seçimi yapılır; seçilen koltukların hem mekan (`MekanID`) hem de blok (`@BolumAdi LIKE k.BlokAd + N'%'`) uyumu doğrulanır.
- **`KoltukluMu = 0` (Kontenjanlı / Ayakta):** Fiziksel koltuk atanmaz (`KoltukID IS NULL`); adet seçici (`1–10`) ile bölüm kotası üzerinden tek atomik transaction içinde toplu bilet üretilir.

### 2. Filtered Unique Index ile Çifte Koltuk Satışı Koruması (`UX_Biletler_AktifKoltuk`)
```sql
CREATE UNIQUE INDEX UX_Biletler_AktifKoltuk
ON Biletler (EtkinlikID, KoltukID)
WHERE KoltukID IS NOT NULL AND Durum <> N'IPTAL';
```
- Aynı etkinlikte aktif bir koltuk yalnızca **tek bir kez** satılabilir.
- İptal edilen (`Durum = N'IPTAL'`) biletin koltuğu, geçmiş satış/iade izi silinmeden otomatik olarak tekrar satışa açılır.
- `KoltukID IS NULL` olan kontenjanlı biletler indeks filtresi dışında kalarak bölüm kotası dahilinde sınırsız üretilebilir.

### 3. Küme Tabanlı (Multi-Row Safe) Kontenjan Tetikleyicileri
- **`dbo.trg_BiletEklendi_KontenjanDus` (`AFTER INSERT`):** `inserted` tablosunu `GROUP BY BolumID` ile küme bazında sayarak `BiletBolumleri.KalanKontenjan` değerini düşürür; `0`'ın altına inerse `CK_BiletBolumleri_KalanKontenjan` kısıtı işlemi geri alır.
- **`dbo.trg_BiletDurum_KontenjanGuncelle` (`AFTER UPDATE`):** `AKTIF -> IPTAL` geçişlerinde kontenjanı `+1` iade eder, `IPTAL -> AKTIF` geçişlerinde `-1` düşürür.

### 4. ACID Saklı Yordamlar (`UPDLOCK`, `ROWLOCK`, `HOLDLOCK`)
- **`dbo.sp_BiletSatinAl`:** Tek transaction içinde kullanıcı, aktif etkinlik, ödeme yöntemi, `UPDLOCK` kontenjan kilidi, blok uyumu ve aktif koltuk çakışma kontrollerini yürütür; `Biletler` ve `1:1` `Odemeler` kayıtlarını birlikte oluşturur.
- **`dbo.sp_BiletIptal`:** Aktif bileti kilitleyerek `Biletler.Durum = N'IPTAL'` ve `Odemeler.OdemeDurumu = N'IADE_EDILDI'` güncellemelerini atomik olarak tamamlar.
- **`dbo.sp_BiletTransfer`:** Aktif bir bileti başka bir kullanıcıya devreder/hediye eder (`BiletTransferleri` kaydı oluşturur) ve güvenlik için yeni sahibe **yeni `NEWID()` QR bilet kodu** üreterek eski QR kodunu otomatik geçersiz kılar.

### 5. Kampanya / İndirim Kodu, Puanlama, Favoriler, Takvim ve Rol Yetkilendirmesi
- **Kampanya & İndirim Motoru (`Kampanyalar`, `KampanyaKullanimlari`):** Tüm etkinliklerde (`EtkinlikID IS NULL`) veya tek bir etkinlikte geçerli yüzdelik kupon kodları (`YILBASI25`, `OGRENCI15`, `MOROTESI20`, `TARKAN10`), kullanım limiti (`CHECK` + `UPDLOCK`) ve `1:1` bilet indirim kaydı.
- **Puanlama & İzleyici Yorumları (`EtkinlikYorumlari`):** `1–5` yıldız (`CHECK`), kullanıcı başına tekil değerlendirme (`UNIQUE` + `UPSERT`), yıldız dağılım grafiği ve aktif bilet sahiplerine otomatik **`✓ Doğrulanmış Bilet`** rozeti.
- **Favoriler (`Favoriler`) & Aylık Etkinlik Takvimi (`/takvim`):** Sayfa yenilenmeden kalp (`♥`) ile favorilere ekleme ve aylık takvim görünümü.
- **Çevrimdışı QR Dijital Bilet & Kapı Doğrulama (`/dogrula`):** Her bilet için SVG QR kodlu dijital bilet penceresi ve turnike doğrulama ekranı.
- **Rol Bazlı Erişim & Admin Ciro Koruması:** `SHA-256` şifre doğrulamalı giriş/kayıt; toplam ciro KPI kartı ile `/rapor` ve `/rapor/csv` gelir raporları yalnızca **`ADMIN`** rolüne açıktır.

---

## 14 Tabloluk İlişkisel Veritabanı Şeması (ER Diyagramı)

![EtkinlikBiletDB 14 Tablolu Fiziksel ER Diyagramı](sunum_ve_rapor/ER_Diyagrami.png)

```mermaid
erDiagram
    Roller ||--o{ Kullanicilar : "RolID (1:N)"
    Kullanicilar ||--o{ Etkinlikler : "OrganizatorID (1:N)"
    EtkinlikKategorileri ||--o{ Etkinlikler : "KategoriID (1:N)"
    Mekanlar ||--o{ Koltuklar : "MekanID (1:N)"
    Mekanlar ||--o{ Etkinlikler : "MekanID (1:N)"
    Etkinlikler ||--o{ BiletBolumleri : "EtkinlikID (1:N)"
    Etkinlikler ||--o{ Biletler : "EtkinlikID (1:N)"
    BiletBolumleri ||--o{ Biletler : "BolumID (1:N)"
    Kullanicilar ||--o{ Biletler : "KullaniciID (1:N)"
    Koltuklar |o--o{ Biletler : "KoltukID (0..1:N)"
    Biletler ||--o| Odemeler : "BiletID UNIQUE (1:1)"
    Kullanicilar ||--o{ Favoriler : "KullaniciID (1:N)"
    Etkinlikler ||--o{ Favoriler : "EtkinlikID (1:N)"
    Kullanicilar ||--o{ EtkinlikYorumlari : "KullaniciID (1:N)"
    Etkinlikler ||--o{ EtkinlikYorumlari : "EtkinlikID (1:N)"
    Biletler ||--o{ BiletTransferleri : "BiletID (1:N)"
    Kullanicilar ||--o{ BiletTransferleri : "Gonderen/Alici (1:N)"
    Etkinlikler |o--o{ Kampanyalar : "EtkinlikID (0..1:N)"
    Kampanyalar ||--o{ KampanyaKullanimlari : "KampanyaID (1:N)"
    Biletler ||--o| KampanyaKullanimlari : "BiletID UNIQUE (1:1)"
```

---

## Uygulama Ekran Görüntüleri

### 1. Sinematik Etkinlik Vitrini, Arama ve Canlı Özet (`GET /`)
![Etkinlik Vitrini](docs/screenshots/01_etkinlik_vitrini.png)

### 2. 3 Adımlı Bilet Sihirbazı, Çoklu Koltuk Haritası ve Kupon Kodu (`GET /satin-al`)
![Görsel Koltuk Seçimi](docs/screenshots/02_koltuk_secimi.png)

### 3. SQL Server İş Kuralı ve Kısıt Doğrulaması (`POST /satin-al`)
![SQL Server İş Kuralı Engeli](docs/screenshots/03_sql_kural_hatasi.png)

### 4. Biletlerim, Müşteri Arama, Dijital QR, Hediye/Transfer ve İade (`GET /biletlerim`)
![Biletlerim ve Atomik İptal Yönetimi](docs/screenshots/04_biletlerim_iptal.png)

### 5. Yönetici Ciro & Doluluk Analitik Grafikleri ve CSV Dışa Aktarma (`GET /rapor`)
![Organizatör Ciro ve Doluluk Raporu](docs/screenshots/05_ciro_raporu.png)

---

## Proje Klasör Yapısı

```text
event-ticket-management/
├── app/
│   ├── static/
│   │   ├── events/                 # 10 gösteriye özel gerçek sahne ve konser fotoğrafları
│   │   ├── brand-logo.jpg          # Obsidian-lime uygulama logosu ve favicon
│   │   └── style.css               # Koyu sinema teması (dark-lime UI), takvim, QR modal ve grafik stilleri
│   ├── templates/
│   │   ├── base.html               # Üst menü, tam ekran arama (Ctrl+K), favori sayacı ve bildirim şablonu
│   │   ├── index.html              # Sinematik Hero vitrin, canlı filtreler ve fotoğraflı etkinlik kartları
│   │   ├── event_detail.html       # Etkinlik detay sayfası, bölüm tablosu, 1-5 yıldız puanlama ve yorumlar
│   │   ├── venues.html             # Şehir filtreli mekanlar, kapasiteler ve oturma blokları rehberi
│   │   ├── calendar.html           # Aylık etkinlik takvimi görünümü
│   │   ├── campaigns.html          # Kampanyalar, kupon kopyalama ve yeni indirim kodu yönetimi
│   │   ├── favorites.html          # Kullanıcının takip ettiği favori etkinlikler
│   │   ├── buy.html                # 3 adımlı bilet sihirbazı, çoklu koltuk/adet ve kupon uygulama
│   │   ├── tickets.html            # Müşteri arama, SVG QR dijital bilet, bilet devretme ve iptal/iade
│   │   ├── verify.html             # QR / UUID kapı giriş doğrulama ekranı
│   │   ├── manage.html             # Organizatör yeni etkinlik, çoklu bölüm ve durum yönetim paneli
│   │   ├── login.html              # SHA-256 giriş, yeni müşteri kaydı ve hızlı demo rol geçişi
│   │   └── report.html             # Admin özel ciro/kategori/ödeme grafikleri ve CSV indirme
│   ├── db.py                       # pyodbc parametreli (?) T-SQL veri erişim katmanı
│   └── main.py                     # Flask 3 yönlendirmeleri, QR SVG, CSV ve JSON API uçları
├── docs/
│   └── screenshots/                # Güncel uygulama ekran görüntüleri
├── sql/
│   ├── 01_schema.sql               # Çekirdek 3NF tablolar, kısıtlar ve UX_Biletler_AktifKoltuk indeksi
│   ├── 02_seed_data.sql            # Başlangıç verileri ve fan-out korumalı vw_EtkinlikRaporu görünümü
│   ├── 03_logic.sql                # Küme tabanlı kontenjan Trigger'ları ve sp_BiletSatinAl / sp_BiletIptal
│   ├── 04_sunum_sorgulari.sql      # Sunum ve doğrulama sorguları
│   └── 05_ek_ozellikler.sql        # Kampanyalar, Favoriler, BiletTransferleri, Yorumlar ve sp_BiletTransfer
├── sunum_ve_rapor/
│   ├── ER_Diyagrami.png            # 4K 14 tablolu güncel fiziksel ER diyagramı (Crow's Foot)
│   ├── Etkinlik_Bilet_Sistemi_Proje_Raporu.docx
│   └── Etkinlik_Bilet_Sistemi_Sunum.pptx
├── requirements.txt
└── README.md
```

---

## Adım Adım Kurulum ve Çalıştırma Rehberi

### 1. Veritabanını Oluşturma ve SQL Betiklerini Çalıştırma
`sqlcmd` (veya SSMS) ile `EtkinlikBiletDB` veritabanını oluşturup `sql/` betiklerini sırasıyla çalıştırın (`-S localhost` veya kullandığınız SQL Server örneği, örn. `.\SQLEXPRESS`):

```powershell
sqlcmd -S localhost -E -C -b -Q "IF DB_ID(N'EtkinlikBiletDB') IS NULL CREATE DATABASE EtkinlikBiletDB;"
sqlcmd -S localhost -E -C -b -f 65001 -d EtkinlikBiletDB -i sql/01_schema.sql
sqlcmd -S localhost -E -C -b -f 65001 -d EtkinlikBiletDB -i sql/02_seed_data.sql
sqlcmd -S localhost -E -C -b -f 65001 -d EtkinlikBiletDB -i sql/03_logic.sql
sqlcmd -S localhost -E -C -b -f 65001 -d EtkinlikBiletDB -i sql/05_ek_ozellikler.sql
```

### 2. Python Sanal Ortamını ve Bağımlılıkları Kurma
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Flask Web Uygulamasını Başlatma
```powershell
$env:DB_SERVER = "localhost"   # Farklı bir örnek kullanıyorsanız örn. "LOCALHOST\SQLEXPRESS"
python app/main.py
```

Tarayıcınızdan **http://127.0.0.1:5000** adresine giderek tüm ekranları kullanabilirsiniz:
- `/` — **Etkinlik Vitrini & Hero Kaydırıcı**
- `/etkinlik/<id>` — **Etkinlik Detayı, Bölümler & 1–5 Yıldız Yorumlar**
- `/mekanlar` — **Mekanlar & Salon Blokları Rehberi**
- `/takvim` — **Aylık Etkinlik Takvimi**
- `/kampanyalar` — **Kampanyalar & İndirim Kodları (`YILBASI25`, `OGRENCI15`, `MOROTESI20`, `TARKAN10`)**
- `/favorilerim` — **Favori Etkinliklerim**
- `/satin-al` — **3 Adımlı Bilet Sihirbazı (Çoklu Koltuk / Adet & Kupon)**
- `/biletlerim` — **Müşteri Arama, Dijital QR Bilet, Bilet Transferi & Atomik İade**
- `/dogrula` — **QR / UUID Kapı Giriş Doğrulama**
- `/yonetim` — **Organizatör Etkinlik & Bölüm Yönetim Paneli**
- `/giris` — **Giriş, Yeni Üyelik & Hızlı Demo Rol Geçişi**
- `/rapor` — **Yönetici (`ADMIN`) Ciro & Doluluk Grafikleri + CSV İndirme**
