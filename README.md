# Etkinlik ve Bilet Satış / Kontenjan Yönetim Sistemi (`EtkinlikDB`)

![MS SQL Server 2022](https://img.shields.io/badge/MS_SQL_Server-2022-CC2927?style=for-the-badge&logo=microsoftsqlserver&logoColor=white)
![T-SQL](https://img.shields.io/badge/T--SQL-ACID_%26_Triggers-0078D4?style=for-the-badge&logo=microsoft&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![pyodbc](https://img.shields.io/badge/pyodbc-5.x-2B5B84?style=for-the-badge&logo=databricks&logoColor=white)
![Flask 3](https://img.shields.io/badge/Flask-3.x-000000?style=for-the-badge&logo=flask&logoColor=white)

**Etkinlik ve Bilet Satış / Kontenjan Yönetim Sistemi (`BiletVerse`)**, konser, tiyatro, festival, stand-up ve e-spor organizasyonlarında **numaralı koltuk (`NUMARALI`)**, **genel giriş kota (`KONTENJAN`)** ve her iki modeli tek etkinlikte birleştiren **hibrit (`KARMA`)** biletleme senaryolarını ilişkisel veritabanı katmanında yöneten uçtan uca bir veritabanı ve web platformudur.

İş kurallarının tamamı yalnızca uygulama koduna bırakılmadan doğrudan **MS SQL Server (`EtkinlikDB`)** üzerinde **23 tabloluk 3NF şema kısıtları (`CHECK`, `UNIQUE`, `FOREIGN KEY`)**, **Filtered Unique Index (`UX_Biletler_AktifKoltuk`)**, **küme tabanlı (multi-row safe) Trigger'lar**, **ACID Transaction + `UPDLOCK/ROWLOCK` kilitlemeli Stored Procedure'ler (`sp_BiletSatinAl`, `sp_BiletIptal`, `sp_BiletTransfer`)** ve **kartezyen çarpım (fan-out) korumalı CTE View (`vw_EtkinlikRaporu`)** ile güvence altına alınmıştır.

---

## Teknoloji Yığını

| Katman | Teknoloji | Mimari Rolü |
| :--- | :--- | :--- |
| **İlişkisel Veritabanı** | **MS SQL Server 2022** | **23 tablo & 145 sütunluk 3NF** ilişkisel veri modeli, **35 Foreign Key**, `CHECK`/`UNIQUE` kısıtları ve Filtered Unique Index |
| **Veritabanı Programlama** | **T-SQL** | 7 atomik saklı yordam (`sp_KoltukTut`, `sp_BiletSatinAl`, `sp_BiletIptal`, `sp_BiletTransfer`, `sp_EtkinlikIptal`, `sp_BiletKullan`, `sp_BeklemeListesineKatil`), 13 küme tabanlı tetikleyici (kontenjan, koltuk tutma, işlem geçmişi, bekleme listesi, bildirim, takip) ve CTE raporlama görünümü (`vw_EtkinlikRaporu`) |
| **Arka Uç (Backend)** | **Python 3.11+ & Flask 3** | Rol tabanlı oturum yönetimi (`ADMIN` / `ORGANIZATOR` / `MUSTERI`), çevrimdışı SVG QR üretimi (`qrcode`), dinamik koltuk/kupon JSON API'leri ve Excel uyumlu CSV dışa aktarma |
| **Veri Erişim Katmanı** | **pyodbc 5.x** | ORM kullanmadan doğrudan parametreli (`?`) T-SQL sorguları, `autocommit=False` atomik oturum yönetimi ve Türkçe SQL hata ayrıştırıcısı |
| **Arayüz (UI / UX)** | **Modern Koyu Sinema Teması** | Sinematik Hero vitrin kaydırıcısı, yarı saydam gerçek gösteri fotoğraflı kartlar, tam ekran arama (`Ctrl+K`), tek ekranda salon planı ve ödeme, aylık takvim ve görsel ciro grafikleri |

---

## Mimari ve Fonksiyonel Öne Çıkanlar

### 1. Hibrit Biletleme Modeli (`NUMARALI` + `KONTENJAN` + `KARMA`) & Toplu Satış
- `Etkinlikler.SatisTipi` sütunu `NUMARALI`, `KONTENJAN` ve `KARMA` modellerini destekler; alt kırılımda `BiletBolumleri.KoltukluMu` (`BIT`) alanı her bölümün davranışını belirler.
- **`KoltukluMu = 1` (Numaralı Koltuk):** Görsel sahne haritasından tek veya **çoklu koltuk** seçimi yapılır; seçilen koltukların hem mekan (`MekanID`) hem de blok (`@BolumAdi LIKE k.BlokAd + N' %'`) uyumu doğrulanır.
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
- **Rol Bazlı Erişim & Admin Ciro Koruması:** Tuzlu `scrypt` şifre özetli giriş/kayıt (eski `SHA-256` özetleri ilk girişte yükseltilir); `/rapor` ve `/rapor/csv` yöneticiye tüm etkinlikleri, organizatöre yalnızca kendi etkinliklerini gösterir.

### 6. İşlem Geçmişi, Bekleme Listesi ve Yönetim Ekranları (`06_yonetim_ve_bildirim.sql`)
- **İşlem geçmişi (`IslemGecmisi`):** Etkinlik, bölüm, bilet ve kullanıcı değişikliklerini 4 tetikleyici eski/yeni değerleriyle kaydeder. İşlemi yapan kişi `SESSION_CONTEXT(N'KullaniciID')` ile aktarılır; şifre, e-posta ve telefon değerleri günlüğe yazılmaz.
- **Bekleme listesi (`BeklemeListesi`):** Tükenen etkinlikte sıraya girilir. İptal veya kontenjan artışıyla yer açılınca `trg_BiletBolumleri_BeklemeBildir` açılan yer kadar kişiye sırayla bildirim gönderir. Yer kişiye ayrılmaz, ilk alan kazanır.
- **Bildirimler (`Bildirimler`):** Yer açılması, etkinlik iptali, tarih değişikliği ve bilet devrinde site içi bildirim.
- **Düzenleme ve yönetim:** Etkinlik/bölüm düzenleme (satılan biletin fiyatı değişmez), mekan ve koltuk bloğu ekleme, kullanıcı rolü değiştirme, profil ve şifre güncelleme.

### 7. Süreli Koltuk Tutma (`07_koltuk_tutma.sql`)
- **Tutma (`KoltukTutmalari`):** Giriş yapan kullanıcının seçtiği koltuk `sp_KoltukTut` ile 10 dakika ayrılır; diğer kullanıcılar koltuğu birkaç saniye içinde dolu görür, tıklarsa "başkası alıyor" uyarısı çıkar. Koltuk ekleyerek süre uzatılamaz.
- **Tek salon planı:** Etkinliğin bütün bölümleri aynı ekrandadır. Bir siparişte farklı bölümlerden numaralı ve ayakta biletler birlikte alınabilir (toplam en fazla 10); biri satılamazsa siparişin tamamı geri alınır.
- **Kural veritabanında:** `trg_Biletler_KoltukTutma`, başkasının tuttuğu koltuğun satışını (`50062`) hangi yoldan denenirse denensin geri alır ve satılan koltuğun tutmasını siler.
- **Süresi dolanlar:** Ayrı bir zamanlayıcı yoktur. Süresi geçen kayıt sorgularda yok sayılır, bölümdeki sonraki tutma isteğinde silinir.

### 8. Etkinlik İçeriği ve Fotoğraf Yükleme (`08_etkinlik_icerigi.sql`)
- **Tanıtım alanları:** Açıklama, sanatçı/kadro, yaş sınırı ve kapı açılışı organizatörün düzenleme sayfasından girilir, değişiklikler `trg_Etkinlikler_IcerikGecmisi` ile işlem geçmişine yazılır.
- **Tekrarsız veri (3NF):** Süre sütun olarak tutulmaz, başlangıç ve bitişten hesaplanır. Kapı açılışı "başlangıçtan kaç dakika önce" olarak saklandığından tarih değişince kendiliğinden kayar.
- **Güvenli yükleme:** JPG/PNG/WebP, en fazla 5 MB. Dosya `Pillow` ile açılıp baştan JPEG olarak üretilir; resim olmayan dosyalar elenir, konum bilgisi silinir, dosya adı rastgele verilir. Fotoğraflar `app/static/uploads/events` klasöründe durur (Git'e eklenmez), tabloda yalnızca dosya adı bulunur.

### 9. Hız ve Erişilebilirlik
- **Küçük görseller:** Kart ve listeler 640 piksellik kopyaları (`events/kucuk`) kullanır; yüklenen fotoğrafların küçük kopyası kendiliğinden üretilir. Ana sayfa yaklaşık 4,8 MB'tan 0,75 MB'a indi.
- **Ana sayfa:** Bilet alınabilen etkinlikler önce listelenir. Satış özeti yalnızca organizatör ve yöneticilere görünür.
- **Erişilebilirlik:** Dönen kapak fare veya klavye üzerindeyken durur, kalan süreyi alttaki çizgide gösterir ve "hareketi azalt" ayarına uyar; form alanları ve düğmeler ekran okuyucular için adlandırılmıştır, klavye odağı görünür, "İçeriğe geç" bağlantısı vardır.

---

## 23 Tabloluk İlişkisel Veritabanı Şeması (ER Diyagramı)

![EtkinlikDB 23 Tablolu Fiziksel ER Diyagramı](sunum_ve_rapor/ER_Diyagrami.png)

> Görsel doğrudan veritabanı şemasından üretilmiştir. Bütün tablolar `sql/01_schema.sql` dosyasında tanımlıdır.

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
    Kullanicilar |o--o{ IslemGecmisi : "YapanKullaniciID (0..1:N)"
    Etkinlikler ||--o{ BeklemeListesi : "EtkinlikID (1:N)"
    Kullanicilar ||--o{ BeklemeListesi : "KullaniciID (1:N)"
    Kullanicilar ||--o{ Bildirimler : "KullaniciID (1:N)"
    Etkinlikler |o--o{ Bildirimler : "EtkinlikID (0..1:N)"
    Etkinlikler ||--o{ KoltukTutmalari : "tutulur"
    BiletBolumleri ||--o{ KoltukTutmalari : "bolumunde"
    Koltuklar ||--o{ KoltukTutmalari : "ayrilir"
    Kullanicilar ||--o{ KoltukTutmalari : "tutar"
    Kullanicilar ||--o{ OrganizatorTakip : "Takipci/Organizator (N:M)"
    Mekanlar ||--o{ GecmisGosterimler : "MekanID (1:N)"
    GecmisOyunlar ||--o{ GecmisGosterimler : "OyunID (1:N)"
    Etkinlikler ||--o| SimulasyonEtkinlikleri : "EtkinlikID (1:1)"
    FotografKaynaklari {
        nvarchar GorselDosya PK "Etkinlikler.GorselDosya ile eşleşir"
    }
```

---

## Uygulama Ekran Görüntüleri

Görüntüler SQL betikleriyle kurulan örnek veritabanında çekilmiştir; kişiler ve satışlar örnektir.

### 1. Etkinlik Vitrini, Arama ve Filtreler (`GET /`)
![Etkinlik Vitrini](docs/screenshots/01_etkinlik_vitrini.png)

### 2. Bilet Alma, Çoklu Koltuk Haritası ve Kupon Kodu (`GET /satin-al`)
![Görsel Koltuk Seçimi](docs/screenshots/02_koltuk_secimi.png)

### 3. SQL Server İş Kuralı ve Kısıt Doğrulaması (`POST /satin-al`)
![SQL Server İş Kuralı Engeli](docs/screenshots/03_sql_kural_hatasi.png)

### 4. Biletlerim, Müşteri Arama, Dijital QR, Hediye/Transfer ve İade (`GET /biletlerim`)
![Biletlerim ve Atomik İptal Yönetimi](docs/screenshots/04_biletlerim_iptal.png)

### 5. Yönetici Ciro & Doluluk Analitik Grafikleri ve CSV Dışa Aktarma (`GET /rapor`)
![Organizatör Ciro ve Doluluk Raporu](docs/screenshots/05_ciro_raporu.png)

### 6. Yönetim Paneli (`GET /yonetim`)
![Yönetim Paneli](docs/screenshots/06_yonetim_paneli.png)

### 7. Doluluk Tahmini (`GET /yonetim/doluluk`)
![Doluluk Tahmini](docs/screenshots/07_doluluk_tahmini.png)

### 8. İşlem Geçmişi (`GET /yonetim/gecmis`)
![İşlem Geçmişi](docs/screenshots/08_islem_gecmisi.png)

---

## Proje Klasör Yapısı

```text
event-ticket-management/
├── app/
│   ├── static/
│   │   ├── events/                 # Etkinlik fotoğrafları (arsiv: Wikimedia Commons, kucuk: küçük kopyalar)
│   │   ├── logo.svg                # BiletVerse logosu (menü ve giriş sayfası)
│   │   ├── favicon.svg             # Tarayıcı sekmesindeki simge
│   │   ├── ikonlar.svg             # Sitedeki bütün simgeler (ikon('konum') gibi çağrılır)
│   │   ├── giris-kapak.jpg         # Giriş sayfası fotoğrafı (Tijs van Leur, Unsplash)
│   │   └── style.css               # Koyu sinema teması (dark-lime UI), takvim, QR modal ve grafik stilleri
│   ├── templates/
│   │   ├── base.html               # Üst menü, tam ekran arama (Ctrl+K), favori sayacı ve bildirim şablonu
│   │   ├── index.html              # Sinematik Hero vitrin, canlı filtreler ve fotoğraflı etkinlik kartları
│   │   ├── event_detail.html       # Etkinlik detay sayfası, bölüm tablosu, 1-5 yıldız puanlama ve yorumlar
│   │   ├── venues.html             # Şehir filtreli mekanlar, kapasiteler ve oturma blokları rehberi
│   │   ├── calendar.html           # Aylık etkinlik takvimi görünümü
│   │   ├── campaigns.html          # Kampanyalar, kupon kopyalama ve yeni indirim kodu yönetimi
│   │   ├── favorites.html          # Kullanıcının takip ettiği favori etkinlikler
│   │   ├── buy.html                # Tek ekranda salon planı, süreli koltuk seçimi, kupon ve ödeme özeti
│   │   ├── order_done.html         # Sipariş onayı ve QR biletler
│   │   ├── tickets.html            # Müşteri arama, SVG QR dijital bilet, bilet devretme ve iptal/iade
│   │   ├── verify.html             # QR / UUID kapı giriş doğrulama ekranı
│   │   ├── manage.html             # Organizatör yeni etkinlik, çoklu bölüm ve durum yönetim paneli
│   │   ├── login.html              # Tam ekran giriş / üyelik ekranı ve demo hesaplar
│   │   ├── profile.html            # Profil ve şifre değiştirme
│   │   ├── notifications.html      # Site içi bildirimler
│   │   ├── _tahmin_kutusu.html      # Etkinlik formlarındaki tahmin kutusu
│   │   ├── occupancy.html          # Doluluk tahmini (organizatör ve yönetici)
│   │   ├── event_edit.html         # Etkinlik ve bölüm düzenleme
│   │   ├── admin_venues.html       # Mekan ve koltuk bloğu ekleme (ADMIN)
│   │   ├── admin_users.html        # Kullanıcı rolleri (ADMIN)
│   │   ├── audit_log.html          # İşlem geçmişi (ADMIN)
│   │   └── report.html             # Satış grafikleri ve CSV (organizatör yalnızca kendi etkinlikleri)
│   ├── tahmin.py                   # Doluluk tahmini hesabı (doluluk_modeli.json dosyasını okur)
│   ├── db.py                       # pyodbc parametreli (?) T-SQL veri erişim katmanı
│   └── main.py                     # Flask 3 yönlendirmeleri, QR SVG, CSV ve JSON API uçları
├── model/
│   └── doluluk_egit.py             # Veriyi temizler, modeli eğitir, sınar ve çıktıları yazar
├── simulasyon/
│   ├── tickit_uret.py              # TICKIT dosyasından etkinlik seçer, illere rastgele dağıtır
│   ├── simulasyon.sablon.sql
│   ├── fotograf_hazirla.py         # Seçilen fotoğrafları indirir, kırpar ve 14 numaralı betiği üretir
│   ├── fotograflar.json            # Hangi etkinliğe hangi fotoğraf, çekeni ve lisansı
│   └── fotograflar.sablon.sql
├── veri/
│   └── sehir_tiyatrolari.csv       # İBB Açık Veri Portalı, Şehir Tiyatroları Veri Seti (CC BY 4.0)
├── docs/
│   └── screenshots/                # Güncel uygulama ekran görüntüleri
├── sql/
│   ├── 01_schema.sql               # 23 tablonun tamamı: sütunlar, kısıtlar ve indeksler (diğer betikler tablo açmaz)
│   ├── 02_seed_data.sql            # Başlangıç verileri ve fan-out korumalı vw_EtkinlikRaporu görünümü
│   ├── 03_logic.sql                # Küme tabanlı kontenjan Trigger'ları ve sp_BiletSatinAl / sp_BiletIptal
│   ├── 04_sunum_sorgulari.sql      # Sunum ve doğrulama sorguları
│   ├── 05_ek_ozellikler.sql        # sp_BiletTransfer ve örnek kampanya, favori, yorum verileri
│   ├── 06_yonetim_ve_bildirim.sql  # İşlem geçmişi, bekleme listesi ve bildirim tetikleyicileri
│   ├── 07_koltuk_tutma.sql          # 10 dakikalık koltuk tutmanın saklı yordamı ve tetikleyicisi
│   ├── 08_etkinlik_icerigi.sql     # Örnek etkinlik içerikleri ve içerik geçmişi tetikleyicisi
│   ├── 09_konser_duzenleri.sql      # Ayakta, karışık ve oturmalı örnek konserler
│   ├── 10_salon_planlari.sql        # Mekanların koltuk sayıları ve salon planları
│   ├── 11_organizator_takip.sql     # Organizatör takibi ve yeni etkinlik bildirimi
│   ├── 12_gecmis_gosterimler.sql    # Şehir Tiyatroları'nın geçmiş gösterimleri ve 13 İstanbul salonu (model/doluluk_egit.py üretir)
│   ├── 13_simulasyon.sql            # TICKIT veri setinden üretilen simülasyon etkinlikleri ve satışları (simulasyon/tickit_uret.py üretir)
│   ├── 14_fotograflar.sql           # Etkinlik fotoğrafları, çekenleri ve lisansları (simulasyon/fotograf_hazirla.py üretir)
│   └── 15_elazig.sql                # Elazığ'a iki hayali salon ve beş etkinlik
├── sunum_ve_rapor/
│   ├── ER_Diyagrami.png            # 23 tablolu fiziksel ER diyagramı (Crow's Foot)
│   ├── Etkinlik_Bilet_Sistemi_Proje_Raporu.docx
│   └── Etkinlik_Bilet_Sistemi_Sunum.pptx
├── tests/                          # 185 otomatik test (geçici veritabanında çalışır)
├── azure_kur.py                    # Siteyi ve veritabanını Azure'a kurar, sonra siteyi günceller
├── azure_baslat.sh                 # Azure'un siteyi başlattığı komutlar
├── internete_ac.py                 # Siteyi Tailscale Funnel ile internete açar
├── yonetici_ekle.py                # Yönetici hesabı açar veya şifresini yeniler
├── requirements.txt
├── requirements-dev.txt            # Testler ve model eğitimi için ek paketler
└── README.md
```

---

## Adım Adım Kurulum ve Çalıştırma Rehberi

### 1. Veritabanını Oluşturma ve SQL Betiklerini Çalıştırma
`sqlcmd` (veya SSMS) ile `EtkinlikDB` veritabanını oluşturup `sql/` betiklerini sırasıyla çalıştırın (`-S localhost` veya kullandığınız SQL Server örneği, örn. `.\SQLEXPRESS`):

```powershell
sqlcmd -S localhost\SQLEXPRESS -E -C -b -Q "IF DB_ID(N'EtkinlikDB') IS NULL CREATE DATABASE EtkinlikDB;"
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/01_schema.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/02_seed_data.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/03_logic.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/05_ek_ozellikler.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/06_yonetim_ve_bildirim.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/07_koltuk_tutma.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/08_etkinlik_icerigi.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/09_konser_duzenleri.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/10_salon_planlari.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/11_organizator_takip.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/12_gecmis_gosterimler.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/13_simulasyon.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/14_fotograflar.sql
sqlcmd -S localhost\SQLEXPRESS -E -C -b -f 65001 -d EtkinlikDB -i sql/15_elazig.sql
```

Tablolar `01_schema.sql` ile yalnızca boş veritabanında oluşturulur. Eski bir sürümün veritabanı varsa yenisini baştan kurun; diğer betikler eksik tabloyu tamamlamaz.

### 2. Python Sanal Ortamını ve Bağımlılıkları Kurma
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Flask Web Uygulamasını Başlatma
```powershell
python app/main.py
```

### 4. Ayarlar (isteğe bağlı ortam değişkenleri)
| Değişken | Varsayılan | Açıklama |
| :--- | :--- | :--- |
| `DB_SERVER` / `DB_NAME` | `localhost\SQLEXPRESS` / `EtkinlikDB` | SQL Server adresi ve veritabanı |
| `DB_USER` / `DB_PASSWORD` | boş | Doluysa Windows yerine SQL Server girişi kullanılır (uzak sunucu) |
| `DEMO_MODE` | `1` | Tek tıkla hesap geçişi. `azure_kur.py` ve `internete_ac.py` bunu kendisi `0` yapar; internette açık kalırsa herkes yönetici olabilir. `0` iken örnek hesapların bilinen şifreleriyle de girilemez |
| `FLASK_SECRET_KEY` | otomatik üretilir | Oturum imzalama anahtarı |
| `FLASK_HOST` / `PORT` | `127.0.0.1` / `5000` | Dinlenecek adres |
| `PUBLIC_BASE_URL` | istek adresi | QR koda yazılacak site adresi |
| `COOKIE_SECURE` | `0` | HTTPS kullanılıyorsa `1` |
| `DB_WAKE_SECONDS` | `0` | Uyuyan Azure veritabanının uyanması için beklenecek süre |
| `TRUSTED_PROXY` | boş | Site bir ara sunucunun arkasındaysa onun adresi (Azure'da `*`) |

### 5. İnternete Açma (yalnızca linke sahip olanlar)
İki yolda da alan adı gerekmez, linkteki anahtar olmadan site açılmaz.

**Azure (bilgisayar kapalıyken de çalışır).** En küçük Azure SQL veritabanını (Basic, ayda yaklaşık 5 dolar) ve ücretsiz (F1) web sitesini kullanır; Azure for Students kredisi bunu karşılar.
```powershell
winget install --id Microsoft.AzureCLI
az login
python azure_kur.py
python yonetici_ekle.py --azure
```
`azure_kur.py` sunucuyu, veritabanını ve siteyi kurar, `sql/` betiklerini çalıştırır ve paylaşım linkini yazdırır. Yarıda kalırsa tekrar çalıştırın. Kod değiştikten sonra çalıştırılırsa yalnızca siteyi günceller, veritabanına dokunmaz. Azure SQL'in saati UTC olduğu için betiklerdeki `SYSDATETIME()` kurulurken Türkiye saatine çevrilir. Sunucu adı ve şifre `.azure.json` içinde durur, bu dosya depoya eklenmez. Her şeyi silmek için: `az group delete --name biletverse`

**Tailscale (site ve veritabanı bu bilgisayarda kalır).** [Tailscale Funnel](https://tailscale.com/kb/1223/funnel) ücretsiz ve sabit bir adres verir. Bir kez yapılacaklar:
```powershell
winget install --id Tailscale.Tailscale
tailscale up --hostname=biletverse
python yonetici_ekle.py
```
İkinci komut tarayıcıda Tailscale girişini açar. Üçüncüsü siteyi inceleyecek kişiye kendi yönetici hesabını açar; aynı e-postayla tekrar çalıştırılırsa şifreyi yeniler. Siteyi her açışta:
```powershell
python internete_ac.py
```
Betik özel bir paylaşım linki yazdırır; linkteki anahtar olmadan site açılmaz. İlk çalıştırmada Funnel için bir onay adresi de yazar. Site bu pencere açık ve bilgisayar uyanıkken erişilebilir, link her açılışta aynı kalır. Anahtarı yenilemek için `.access_key` dosyasını silin.

### 6. Testler
```powershell
pip install -r requirements-dev.txt
python -m pytest
```
Testler geçici `EtkinlikDB_Test` veritabanını kurar ve bitince siler; `EtkinlikDB` verilerine dokunmaz.

### 7. Doluluk Tahmini Modelini Yeniden Eğitme (isteğe bağlı)
```powershell
python model/doluluk_egit.py
```
Eğitilmiş model `app/doluluk_modeli.json` içinde hazır gelir; site onu ek kütüphane olmadan okur. Betik `veri/sehir_tiyatrolari.csv` dosyasını temizler, gradyan artırma modelini eğitir ve her sezonu yalnızca önceki sezonları görerek sınar. Görmediği 4.141 gösterimde düşük riskli dediklerinin %6'sı, orta dediklerinin %17'si, yüksek dediklerinin %41'i boş kaldı (salonun %70'inden azı doldu).

Geçmişi olmayan salonlara tahmin verilmez. Aynı betik bunun nedenini de sınar: her salon sırayla tamamen dışarıda bırakılıp yalnızca diğer salonlardan tahmin edildiğinde doluluk hatası 12,2 puan çıkıyor, her oyuna aynı sayıyı söylemek ise 12,3 puan yanılıyor. Düşük riskli denenlerin %14'ü boş kalıyor. Sonucu en çok salonun kendisi belirliyor (boş kalma oranı salona göre %1 ile %72 arasında).

Veri: [İBB Açık Veri Portalı, Şehir Tiyatroları Veri Seti](https://data.ibb.gov.tr/dataset/sehir-tiyatrolari-veri-seti). Atıf 4.0 Uluslararası (CC BY 4.0) kapsamında lisanslanan kamu sektörü bilgilerini içerir.

### 8. Simülasyon Verisi
`sql/13_simulasyon.sql`, Amazon Redshift belgelerindeki hayali [TICKIT örnek veri setinden](https://docs.aws.amazon.com/redshift/latest/dg/c_sampledb.html) üretilmiştir. Etkinlik adı, haftanın günü, saati, fiyatı ve satış sayısı veriden gelir; il, mekan, hafta, koltuk ve müşteri rastgeledir. Bu etkinlikler gerçek değildir, etkinlik sayfasında da belirtilir. Betiği yeniden üretmek için `tickitdb.zip` dosyasını indirip şunu çalıştırın:
```powershell
python simulasyon/tickit_uret.py tickitdb.zip
```

### 9. Etkinlik Fotoğrafları
Simülasyon etkinliklerinin fotoğrafları [Wikimedia Commons](https://commons.wikimedia.org)'tan alındı ve elle seçildi. Yalnızca serbest lisanslı olanlar (CC BY, CC BY-SA, CC0, kamu malı) kullanıldı; çekenin adı ve lisansı etkinlik sayfasında ve `/fotograflar` sayfasında yazar. Fotoğraflar 16:10 oranına kırpıldı ve küçültüldü. Bir fotoğrafı değiştirmek için `simulasyon/fotograflar.json` dosyasını düzenleyip şunu çalıştırın:
```powershell
python simulasyon/fotograf_hazirla.py
```

Tarayıcınızdan **http://127.0.0.1:5000** adresine giderek tüm ekranları kullanabilirsiniz:
- `/` — **Etkinlik Vitrini & Hero Kaydırıcı**
- `/etkinlik/<id>` — **Etkinlik Detayı, Bölümler & 1–5 Yıldız Yorumlar**
- `/mekanlar` — **Mekanlar & Salon Blokları Rehberi**
- `/takvim` — **Aylık Etkinlik Takvimi**
- `/kampanyalar` — **Kampanyalar & İndirim Kodları (`YILBASI25`, `OGRENCI15`, `MOROTESI20`, `TARKAN10`)**
- `/favorilerim` — **Favori Etkinliklerim**
- `/satin-al` — **Bilet Alma (Salon Planı, Süreli Koltuk Seçimi & Kupon)**
- `/satin-al/tamam` — **Sipariş Onayı ve QR Biletler**
- `/biletlerim` — **Müşteri Arama, Dijital QR Bilet, Bilet Transferi & Atomik İade**
- `/dogrula` — **QR / UUID Kapı Giriş Doğrulama**
- `/yonetim` — **Organizatör Etkinlik & Bölüm Yönetim Paneli**
- `/yonetim/etkinlik/<id>`, `/yonetim/mekanlar`, `/yonetim/kullanicilar`, `/yonetim/gecmis` — düzenleme ve yönetici ekranları
- `/yonetim/doluluk` — yaklaşan oyun ve müzikaller için yapay zeka ile doluluk tahmini (etkinlik listesinde ve formlarda da görünür)
- `/fotograflar` — etkinlik fotoğraflarının kaynakları ve lisansları
- `/profil`, `/bildirimler` — kullanıcı profili ve bildirimleri
- `/giris` — **Giriş, Yeni Üyelik & Hızlı Demo Rol Geçişi**
- `/rapor` — **Ciro ve Doluluk Grafikleri + CSV İndirme** (yönetici: tümü, organizatör: kendi etkinlikleri)
