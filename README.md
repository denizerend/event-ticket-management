# Etkinlik ve Bilet Satış / Kontenjan Yönetim Sistemi (`EtkinlikBiletDB`)

![MS SQL Server 2022](https://img.shields.io/badge/MS_SQL_Server-2022-CC2927?style=for-the-badge&logo=microsoftsqlserver&logoColor=white)
![T-SQL](https://img.shields.io/badge/T--SQL-ACID_%26_Triggers-0078D4?style=for-the-badge&logo=microsoft&logoColor=white)
![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)
![pyodbc](https://img.shields.io/badge/pyodbc-5.x-2B5B84?style=for-the-badge&logo=databricks&logoColor=white)
![Flask 3](https://img.shields.io/badge/Flask-3.x-000000?style=for-the-badge&logo=flask&logoColor=white)

**Etkinlik ve Bilet Satış / Kontenjan Yönetim Sistemi**, konser, tiyatro, festival ve konferans organizasyonlarında **numaralı koltuk (`NUMARALI`)**, **genel giriş kota (`KONTENJAN`)** ve her iki modeli tek etkinlikte birleştiren **hibrit (`KARMA`)** biletleme senaryolarını ilişkisel veritabanı katmanında yöneten uçtan uca bir veritabanı ve web uygulamasıdır.

İş kurallarının tamamı yalnızca uygulama koduna bırakılmadan doğrudan **MS SQL Server (`EtkinlikBiletDB`)** üzerinde **3NF şema kısıtları (`CHECK`, `UNIQUE`, `FOREIGN KEY`)**, **Filtered Unique Index**, **küme tabanlı (multi-row safe) Trigger'lar**, **ACID Transaction + `UPDLOCK/ROWLOCK` kilitlemeli Stored Procedure'ler** ve **kartezyen çarpım (fan-out) korumalı CTE View** ile güvence altına alınmıştır.

---

## Teknoloji Yığını

| Katman | Teknoloji | Mimari Rolü |
| :--- | :--- | :--- |
| **İlişkisel Veritabanı** | **MS SQL Server 2022** | 9 tabloluk 3NF ilişkisel veri modeli, `CHECK`/`UNIQUE`/`FK` bütünlük kısıtları ve Filtered Unique Index |
| **Veritabanı Programlama** | **T-SQL** | Atomik satış/iptal saklı yordamları (`sp_BiletSatinAl`, `sp_BiletIptal`), küme tabanlı kontenjan tetikleyicileri ve CTE raporlama görünümü (`vw_EtkinlikRaporu`) |
| **Arka Uç (Backend)** | **Python 3.11 & Flask 3** | Sunucu taraflı şablonlama (Jinja2), dinamik koltuk haritası JSON API uçları ve Türkçe iş kuralı hata yakalama akışı |
| **Veri Erişim Katmanı** | **pyodbc 5.x** | ORM kullanmadan doğrudan parametreli (`?`) T-SQL sorguları, `autocommit=False` oturum yönetimi ve SQL Server kısıt/hata ayrıştırıcısı |

---

## Mimari Öne Çıkanlar

### 1. Hibrit Biletleme Modeli (`NUMARALI` + `KONTENJAN` + `KARMA`)
- `Etkinlikler.SatisTipi` sütunu `NUMARALI`, `KONTENJAN` ve `KARMA` modellerini destekler; alt kırılımda `BiletBolumleri.KoltukluMu` (`BIT`) alanı her bölümün davranışını belirler.
- **`KoltukluMu = 1` (Numaralı Koltuk):** Fiziksel koltuk seçimi (`KoltukID IS NOT NULL`) zorunludur ve seçilen koltuğun hem etkinliğin mekanına (`MekanID`) hem de ilgili bilet bölümünün blok adına (`@BolumAdi LIKE k.BlokAd + N'%'`) uyumu doğrulanır.
- **`KoltukluMu = 0` (Kontenjanlı / Ayakta):** Fiziksel koltuk atanmaz (`KoltukID IS NULL`); satış doğrudan bölüm kotası (`KalanKontenjan`) üzerinden yürütülür. Böylece aynı konserde (ör. *Mor ve Ötesi Senfonik Konser*) hem numaralı protokol/tribün koltukları hem de ayakta sahne önü kontenjanı birlikte satılabilir.

### 2. Filtered Unique Index ile Çifte Koltuk Satışı Koruması (`UX_Biletler_AktifKoltuk`)
Standart bir `UNIQUE (EtkinlikID, KoltukID)` kısıtı kullanılsaydı, `KoltukID IS NULL` olan birden fazla kontenjanlı bilet aynı etkinlikte satılamaz ve iptal edilen (`Durum = N'IPTAL'`) bir koltuk geçmiş kayıt silinmeden tekrar satışa açılamazdı. Bu mimari problem T-SQL **Filtered Unique Index** ile çözülmüştür:

```sql
CREATE UNIQUE INDEX UX_Biletler_AktifKoltuk
ON Biletler (EtkinlikID, KoltukID)
WHERE KoltukID IS NOT NULL AND Durum <> N'IPTAL';
```

- Aynı etkinlikte aktif bir koltuk yalnızca **tek bir kez** satılabilir.
- İptal edilen (`Durum = N'IPTAL'`) biletin koltuğu, geçmiş satış/iade izi silinmeden otomatik olarak tekrar satışa açılır.
- `KoltukID IS NULL` olan kontenjanlı biletler indeks filtresi dışında kalarak sınırsız sayıda (bölüm kotası dahilinde) üretilebilir.

### 3. Küme Tabanlı (Multi-Row Safe) Kontenjan Tetikleyicileri
Skaler değişken ataması (`SELECT @BolumID = BolumID FROM inserted`) kullanan klasik tetikleyiciler toplu `INSERT`/`UPDATE` sorgularında veri kaybına yol açar. Sistemdeki her iki tetikleyici de `inserted` ve `deleted` sanal tablolarını `GROUP BY BolumID` ile küme bazında işler:
- **`dbo.trg_BiletEklendi_KontenjanDus` (`AFTER INSERT`):** Eklenen `AKTIF` biletleri bölüm bazında sayarak `BiletBolumleri.KalanKontenjan` değerini tek atomik `UPDATE` ile düşürür. Kontenjan `0`'ın altına inerse `CK_BiletBolumleri_KalanKontenjan` (`KalanKontenjan >= 0 AND KalanKontenjan <= ToplamKontenjan`) kısıtı devreye girerek işlemi geri alır.
- **`dbo.trg_BiletDurum_KontenjanGuncelle` (`AFTER UPDATE`):** `AKTIF -> IPTAL` geçişlerinde kontenjanı `+1` iade eder, `IPTAL -> AKTIF` geçişlerinde `-1` düşürür.

### 4. ACID Transaction ve Eşzamanlı Kilit (`UPDLOCK`, `ROWLOCK`, `HOLDLOCK`) Yönetimi
- **`dbo.sp_BiletSatinAl`:** Tek bir `BEGIN TRANSACTION ... COMMIT` bloğu içinde kullanıcı, aktif etkinlik, ödeme yöntemi, bölüm aidiyeti, `WITH (UPDLOCK, ROWLOCK)` ile kontenjan satır kilidi, hibrit koltuk-blok uyumu ve `WITH (UPDLOCK, HOLDLOCK)` ile aktif koltuk çakışma kontrollerini yürütür. Ardından `dbo.Biletler` ve 1:1 ilişkili `dbo.Odemeler` kayıtlarını birlikte oluşturur; herhangi bir iş kuralı ihlalinde (`THROW 50001..50009`) `CATCH` bloğu tüm işlemi `ROLLBACK` eder.
- **`dbo.sp_BiletIptal`:** Aktif bileti `WITH (UPDLOCK, ROWLOCK)` ile kilitleyerek `Biletler.Durum = N'IPTAL'` ve `Odemeler.OdemeDurumu = N'IADE_EDILDI'` güncellemelerini tek atomik işlemde tamamlar; tetikleyici kontenjanı `+1` artırırken filtrelenmiş indeks koltuğu boşa çıkarır.

### 5. Kartezyen Çarpım (Fan-Out) Korumalı Raporlama Görünümü (`vw_EtkinlikRaporu`)
Bir etkinliğin birden fazla bilet bölümü (`1:N`) ve birden fazla bileti (`1:N`) bulunduğundan, `Etkinlikler -> BiletBolumleri -> Biletler` tablolarını aynı sorguda doğrudan `JOIN` edip `SUM()` almak kontenjan ve ciro değerlerinin katlanarak yanlış hesaplanmasına (fan-out / çift sayım) neden olur. `dbo.vw_EtkinlikRaporu`, bölüm toplamlarını `BolumOzet` CTE'sinde, bilet/ciro toplamlarını `BiletOzet` CTE'sinde `EtkinlikID` bazında önceden özetleyip `LEFT JOIN` ile birleştirerek **%100 doğru metrik** üretir ve henüz hiç bilet satılmamış etkinlikleri de sıfır değerleriyle raporda korur.

### 6. Parametreli (`?`) Sorgular ile SQL Injection Önleme
`app/db.py` katmanındaki hiçbir SQL sorgusunda veya saklı yordam çağrısında metin birleştirme (`f-string` / `%`) kullanılmamıştır. Tüm kullanıcı girdileri `pyodbc` parametreli yer tutucuları (`?`) üzerinden tip güvenli olarak SQL Server'a iletilir.

---

## 9 Tabloluk İlişkisel Veritabanı Şeması (ER Diyagramı)

Aşağıdaki ER diyagramı `sql/01_schema.sql` dosyasındaki 9 tablonun tamamını, birincil (`PK`), yabancıl (`FK`) ve tekil (`UK`) anahtarlarını ve tablolar arası kardinaliteleri (`1:N`, `0..1:N` ve `Biletler <-> Odemeler` arasındaki `1:1` ilişki) birebir yansıtmaktadır:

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

    Roller {
        int RolID PK
        nvarchar RolAdi UK
    }

    Kullanicilar {
        int KullaniciID PK
        nvarchar AdSoyad
        varchar Eposta UK
        nvarchar Tel UK
        nvarchar SifreHash
        int RolID FK
        datetime2 KayitTarihi
    }

    Mekanlar {
        int MekanID PK
        nvarchar MekanAdi
        nvarchar Sehir
        nvarchar Adres
        int Kapasite
    }

    Koltuklar {
        int KoltukID PK
        int MekanID FK, UK
        nvarchar BlokAd UK
        nvarchar SiraNo UK
        int KoltukNo UK
    }

    EtkinlikKategorileri {
        int KategoriID PK
        nvarchar KategoriAd UK
    }

    Etkinlikler {
        int EtkinlikID PK
        nvarchar EtkinlikAd
        int KategoriID FK
        int MekanID FK
        int OrganizatorID FK
        datetime2 BaslangicTarihi
        datetime2 BitisTarihi
        nvarchar SatisTipi
        nvarchar Durum
        datetime2 OlusturmaTarihi
    }

    BiletBolumleri {
        int BolumID PK
        int EtkinlikID FK, UK
        nvarchar BolumAdi UK
        bit KoltukluMu
        decimal BirimFiyat
        int ToplamKontenjan
        int KalanKontenjan
    }

    Biletler {
        int BiletID PK
        uniqueidentifier BiletKodu UK
        int EtkinlikID FK
        int BolumID FK
        int KullaniciID FK
        int KoltukID FK
        decimal SatisFiyati
        datetime2 SatisTarihi
        nvarchar Durum
    }

    Odemeler {
        int OdemeID PK
        int BiletID FK, UK
        decimal Tutar
        nvarchar OdemeYontemi
        nvarchar OdemeDurumu
        datetime2 OdemeTarihi
    }
```

---

## Uygulama Ekran Görüntüleri

### 1. Etkinlik Vitrini ve Canlı KPI Özeti (`GET /`)
`dbo.vw_EtkinlikRaporu` ve bölüm fiyat özetlerinden beslenen ana vitrin; `KARMA`, `NUMARALI` ve `KONTENJAN` satış modellerini, gerçek zamanlı doluluk oranlarını ve aktif ciro metriklerini tek ekranda sunar.

![Etkinlik Vitrini](docs/screenshots/01_etkinlik_vitrini.png)

### 2. Görsel Sahne & Koltuk Haritası Seçimi (`GET /satin-al`)
Numaralı bölümlerde (`KoltukluMu = 1`) `LEFT JOIN dbo.Biletler ... AND b.Durum <> N'IPTAL'` sorgusuyla dolu ve boş koltuklar sıra bazında görselleştirilir; daha önce iptal edilmiş koltuklar (ör. *Sıra 1 - Koltuk 3*) otomatik olarak tekrar seçilebilir durumdadır.

![Görsel Koltuk Seçimi](docs/screenshots/02_koltuk_secimi.png)

### 3. SQL Server İş Kuralı ve Kısıt Doğrulaması (`POST /satin-al`)
`dbo.sp_BiletSatinAl` saklı yordamı ve `UX_Biletler_AktifKoltuk` filtrelenmiş tekil indeksi, dolu koltuk seçimi veya kontenjan aşımı gibi kural ihlallerini veritabanı katmanında engelleyerek `ROLLBACK` uygular; `app/db.py` bu hatayı kullanıcı dostu Türkçe uyarıya dönüştürür.

![SQL Server İş Kuralı Engeli](docs/screenshots/03_sql_kural_hatasi.png)

### 4. Biletlerim, 1:1 Ödeme İzleme ve Atomik İptal / İade (`GET /biletlerim`)
Müşteri bazlı filtrelenebilen bilet listesinde `NEWID()` ile üretilen tekil `BiletKodu` (UUID), koltuk/kontenjan bilgisi ve `1:1` ödeme durumu izlenir; **İptal Et & İade Al** aksiyonu `dbo.sp_BiletIptal` ve `trg_BiletDurum_KontenjanGuncelle` ile ödemeyi `IADE_EDILDI` yapıp kontenjanı/koltuğu anında geri yükler.

![Biletlerim ve Atomik İptal Yönetimi](docs/screenshots/04_biletlerim_iptal.png)

### 5. Organizatör Ciro & Doluluk Analitik Raporu (`GET /rapor`)
`BolumOzet` ve `BiletOzet` CTE'leriyle kartezyen çarpım (fan-out) hatasını önleyen `dbo.vw_EtkinlikRaporu` görünümü; henüz hiç bilet satılmamış etkinlikleri (`LEFT JOIN`) sıfır değerleriyle koruyarak net ciro ve doluluk analizi üretir.

![Organizatör Ciro ve Doluluk Raporu](docs/screenshots/05_ciro_raporu.png)

---

## Proje Klasör Yapısı

```text
event-system/
├── app/
│   ├── static/
│   │   └── style.css               # Koyu tema (dark UI), koltuk haritası ve duyarlı kart stilleri
│   ├── templates/
│   │   ├── base.html               # Ortak gezinme çubuğu ve bildirim (flash) şablonu
│   │   ├── index.html              # Ekran 1: Etkinlik vitrini ve canlı KPI kartları
│   │   ├── buy.html                # Ekran 2: Hibrit bölüm/koltuk seçimi ve sp_BiletSatinAl formu
│   │   ├── tickets.html            # Ekran 3: Bilet geçmişi, müşteri filtresi ve sp_BiletIptal akışı
│   │   └── report.html             # Ekran 4: vw_EtkinlikRaporu ciro ve doluluk analitik tablosu
│   ├── db.py                       # pyodbc veri erişim katmanı, parametreli (?) sorgular ve hata ayrıştırıcı
│   └── main.py                     # Flask 3 yönlendirmeleri (routes), Jinja2 filtreleri ve JSON API uçları
├── docs/
│   └── screenshots/                # Uygulamanın canlı çalışan 5 ekran görüntüsü
│       ├── 01_etkinlik_vitrini.png
│       ├── 02_koltuk_secimi.png
│       ├── 03_sql_kural_hatasi.png
│       ├── 04_biletlerim_iptal.png
│       └── 05_ciro_raporu.png
├── sql/
│   ├── 01_schema.sql               # 9 tablo (3NF), PK/FK/UK/CHECK kısıtları ve UX_Biletler_AktifKoltuk indeksi
│   ├── 02_seed_data.sql            # Gerçekçi başlangıç verileri ve fan-out korumalı vw_EtkinlikRaporu görünümü
│   ├── 03_logic.sql                # Küme tabanlı kontenjan Trigger'ları ve ACID Stored Procedure'ler
│   └── 04_sunum_sorgulari.sql      # Sözlü savunma ve canlı demo sorguları (JOIN, HAVING, Subquery, TRY/CATCH)
├── .gitignore
├── README.md
└── requirements.txt
```

---

## Adım Adım Kurulum ve Çalıştırma Rehberi

### Ön Gereksinimler
- **MS SQL Server 2019 / 2022** (Express veya Developer Edition) ve **SSMS** (veya `sqlcmd`)
- **Microsoft ODBC Driver 17 (veya 18) for SQL Server**
- **Python 3.11+**

### 1. Veritabanını Oluşturma ve SQL Betiklerini Çalıştırma
SSMS üzerinden (veya aşağıda gösterildiği gibi `sqlcmd` ile) önce `EtkinlikBiletDB` veritabanını oluşturun, ardından `sql/` dizinindeki betikleri **sırasıyla (`01` -> `02` -> `03`)** çalıştırın:

```powershell
# 1) Boş veritabanını oluşturun
sqlcmd -S "EREN\SQLEXPRESS" -E -Q "IF DB_ID(N'EtkinlikBiletDB') IS NULL CREATE DATABASE EtkinlikBiletDB;"

# 2) Şema, kısıtlar ve Filtered Unique Index kurulumunu çalıştırın
sqlcmd -S "EREN\SQLEXPRESS" -E -d EtkinlikBiletDB -i sql/01_schema.sql

# 3) Başlangıç verilerini (Seed Data) ve vw_EtkinlikRaporu görünümünü yükleyin
sqlcmd -S "EREN\SQLEXPRESS" -E -d EtkinlikBiletDB -i sql/02_seed_data.sql

# 4) Trigger ve Stored Procedure nesnelerini derleyin
sqlcmd -S "EREN\SQLEXPRESS" -E -d EtkinlikBiletDB -i sql/03_logic.sql
```

> **Sunum ve Doğrulama Sorguları:** Veritabanı kurulduktan sonra `sql/04_sunum_sorgulari.sql` dosyasını SSMS'te açarak 4 tablolu `INNER JOIN`, `LEFT JOIN + IS NULL` ile boş koltuk ve satışsız etkinlik tespiti, `GROUP BY + HAVING`, `Subquery`, `1:1` ödeme raporu, `vw_EtkinlikRaporu` ve `TRY/CATCH` iş kuralı demolarını başlangıç verilerini bozmadan çalıştırabilirsiniz.

### 2. Python Sanal Ortamını ve Bağımlılıkları Kurma
Proje kök dizininde sanal ortam oluşturup `requirements.txt` paketlerini yükleyin:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Veritabanı Bağlantı Ayarları (İsteğe Bağlı Çevre Değişkenleri)
`app/db.py` varsayılan olarak Windows Kimlik Doğrulaması (`Trusted_Connection=yes`) ile `EREN\SQLEXPRESS` sunucusundaki `EtkinlikBiletDB` veritabanına bağlanır ve kurulu ODBC sürücüsünü otomatik tespit eder. Farklı bir SQL Server örneği kullanıyorsanız çalıştırmadan önce çevre değişkenlerini tanımlayabilirsiniz:

```powershell
$env:DB_SERVER = "LOCALHOST\SQLEXPRESS"
$env:DB_NAME   = "EtkinlikBiletDB"
# İsteğe bağlı: $env:DB_DRIVER = "ODBC Driver 17 for SQL Server"
```

### 4. Flask Web Uygulamasını Başlatma

```powershell
python app/main.py
```

Tarayıcınızdan **`http://127.0.0.1:5000`** adresine giderek uygulamayı kullanabilirsiniz:
- `http://127.0.0.1:5000/` — **Etkinlik Vitrini & Canlı Özet**
- `http://127.0.0.1:5000/satin-al` — **Canlı Bilet Satın Al (`dbo.sp_BiletSatinAl`)**
- `http://127.0.0.1:5000/biletlerim` — **Biletlerim & Atomik İptal (`dbo.sp_BiletIptal`)**
- `http://127.0.0.1:5000/rapor` — **Organizatör Ciro & Doluluk Raporu (`dbo.vw_EtkinlikRaporu`)**

---

## Sunum ve Sözlü Savunma Özet Notları

| Savunma Sorusu / Senaryo | Veritabanı Çözümü (`sql/`) |
| :--- | :--- |
| **İptal edilen numaralı koltuk geçmiş silinmeden nasıl tekrar satılabiliyor?** | `UX_Biletler_AktifKoltuk` indeksindeki `WHERE KoltukID IS NOT NULL AND Durum <> N'IPTAL'` filtresi yalnızca aktif koltukları tekilleştirir. |
| **Kontenjanlı (`KoltukID IS NULL`) biletler neden tekil indekse takılmıyor?** | Aynı Filtered Unique Index `KoltukID IS NOT NULL` koşulu içerdiği için `NULL` koltuklu ayakta biletleri kısıtlamaz. |
| **Aynı anda son koltuğu veya son kontenjanı iki kişi almaya çalışırsa ne olur?** | `sp_BiletSatinAl` içinde `BiletBolumleri WITH (UPDLOCK, ROWLOCK)` ve `Biletler WITH (UPDLOCK, HOLDLOCK)` kilitleri eşzamanlı yarışı (race condition) serileştirir. |
| **Toplu bilet eklendiğinde veya iptal edildiğinde Trigger yanlış sayar mı?** | Hayır. Her iki Trigger da skaler değişken yerine `inserted` / `deleted` tablolarını `GROUP BY BolumID` ile küme tabanlı (set-based) günceller. |
| **Rapor görünümünde (`vw_EtkinlikRaporu`) neden iki ayrı CTE kullanıldı?** | `BiletBolumleri` ve `Biletler` doğrudan birleştirilseydi `1:N x 1:N` kartezyen çarpım oluşurdu; ayrı CTE'lerde `EtkinlikID` bazında ön-özetleme yapılarak çift sayım engellendi. |
| **Hiç bilet satılmamış etkinlikler raporda neden kaybolmuyor?** | `Etkinlikler` ana tablo alınarak `BolumOzet` ve `BiletOzet` CTE'lerine `LEFT JOIN` + `ISNULL(..., 0)` ile bağlanmıştır (bkz. *Yapay Zeka ve Ağ Zirvesi*). |
