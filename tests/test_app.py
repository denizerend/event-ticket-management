import io
import html
import json
import re
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import db
import main
import pyodbc
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ADMIN, ORG2, ORG3, AYSE, MEHMET = 1, 2, 3, 4, 5
PAGES = ["/", "/satin-al", "/satin-al?etkinlik_id=7", "/etkinlik/1", "/etkinlik/9", "/etkinlik/10", "/mekanlar",
         "/takvim", "/takvim?yil=-5&ay=1", "/takvim?yil=99999&ay=1", "/kampanyalar", "/dogrula", "/giris"]


def new_ticket(user=AYSE, event=3, section=6, seat=None, code=None):
    return db.buy_tickets_batch(event, user, [(section, seat)], kampanya_kodu=code)[0]


def status(sql, ticket_id):
    return sql("SELECT Durum FROM Biletler WHERE BiletID=?", ticket_id)[0][0]


@pytest.mark.parametrize("user", [None, ADMIN, ORG2, AYSE])
@pytest.mark.parametrize("url", PAGES)
def test_public_pages_open(client, user, url):
    assert client(user).get(url).status_code == 200


@pytest.mark.parametrize("url", ["/biletlerim", "/favorilerim", "/yonetim", "/rapor", "/rapor/csv", "/rapor?donem=30g", "/profil",
                                 "/bildirimler", "/yonetim/etkinlik/1", "/yonetim/etkinlik/9", "/yonetim/mekanlar",
                                 "/yonetim/kullanicilar", "/yonetim/gecmis", "/yonetim/gecmis?tablo=Biletler&sayfa=2",
                                 "/yonetim/doluluk"])
def test_private_pages(client, url):
    assert client().get(url).status_code == 302
    assert client(ADMIN).get(url).status_code == 200


def test_errors_are_friendly(client, monkeypatch):
    assert client().get("/yok").status_code == 404
    assert client().get("/cikis").status_code == 405
    assert client().get("/api/bilet/xyz/qr.svg").status_code == 404

    def down():
        raise pyodbc.OperationalError("08001", "kapalı")

    monkeypatch.setattr(db, "get_connection", down)
    for user in (None, AYSE):
        r = client(user).get("/")
        assert r.status_code == 503 and "ulaşılamıyor" in r.text


def test_csrf_required(client):
    c = client(AYSE)
    c.http.post("/cikis")
    assert c.user_id() == AYSE
    c.post("/cikis")
    assert c.user_id() is None


def test_login_and_hash_upgrade(client, sql):
    c = client()
    c.post("/giris", eposta="ayse.celik@eposta.com.tr", sifre="test")
    assert c.user_id() == AYSE
    assert sql("SELECT SifreHash FROM Kullanicilar WHERE KullaniciID=4")[0][0].startswith("scrypt:")
    again = client()
    again.post("/giris", eposta="ayse.celik@eposta.com.tr", sifre="test")
    assert again.user_id() == AYSE
    empty = client()
    empty.post("/giris", eposta="mehmet.arslan@eposta.com.tr", sifre="")
    assert empty.user_id() is None


def test_login_rate_limit(client):
    c = client()
    for _ in range(main.LOGIN_MAX_FAILURES):
        c.post("/giris", eposta="eren.kaya@etkinlikbilet.com.tr", sifre="yanlis")
    c.post("/giris", eposta="eren.kaya@etkinlikbilet.com.tr", sifre="admin")
    assert c.user_id() is None


def test_register_validation(client):
    c = client()
    c.post("/kayit", ad_soyad="Kısa", eposta="kisa@ornek.com", tel="05551112233", sifre="abc")
    assert c.user_id() is None
    c.post("/kayit", ad_soyad="Yeni Üye", eposta="yeni@ornek.com", tel="0555 111 22 33", sifre="guclu-sifre")
    assert c.user_id()
    c2 = client()
    r = c2.post("/kayit", ad_soyad="Kopya", eposta="yeni@ornek.com", tel="05559998877", sifre="guclu-sifre")
    assert c2.user_id() is None and "zaten" in r.text
    assert 'value="Kopya"' in r.text and "guclu-sifre" not in r.text


def test_demo_mode_off_and_redirects(client, monkeypatch):
    r = client().post("/demo-giris/4", next="https://evil.example/x")
    assert "evil" not in r.headers["Location"]
    r = client().post("/demo-giris/4", next="//evil.example/x")
    assert "evil" not in r.headers["Location"]
    monkeypatch.setattr(main, "DEMO_MODE", False)
    c = client()
    assert c.post("/demo-giris/1").status_code == 404 and c.user_id() is None
    assert "admin</code>" not in client().get("/giris").text


def test_sample_passwords_are_closed_when_published(client, monkeypatch):
    seed = (ROOT / "sql" / "02_seed_data.sql").read_text(encoding="utf-8")
    assert {h[:12] for h in re.findall(r"N'([0-9a-f]{64})'", seed)} == db.SAMPLE_PASSWORD_DIGESTS
    # Biri özeti eski biçimde duran, biri girişle yeni biçime geçmiş hesap.
    client().post("/giris", eposta="ayse.celik@eposta.com.tr", sifre="test")
    monkeypatch.setattr(main, "DEMO_MODE", False)
    for eposta, sifre in (("eren.kaya@etkinlikbilet.com.tr", "admin"), ("ayse.celik@eposta.com.tr", "test")):
        c = client()
        assert c.post("/giris", eposta=eposta, sifre=sifre).status_code == 401 and c.user_id() is None
    c = client()
    c.post("/kayit", ad_soyad="Kolay Şifre", eposta="kolay@ornek.com", tel="05551110000", sifre="password")
    assert c.user_id() is None


def test_save_admin(client, sql, monkeypatch):
    monkeypatch.setattr(main, "DEMO_MODE", False)
    assert db.save_admin("Deneme Hoca", "Hoca@ornek.edu.tr", "", "uzun-bir-sifre") is True
    c = client()
    c.post("/giris", eposta="hoca@ornek.edu.tr", sifre="uzun-bir-sifre")
    assert all(c.get(u).status_code == 200 for u in ("/yonetim", "/yonetim/kullanicilar", "/yonetim/gecmis", "/rapor"))
    assert db.save_admin("", "hoca@ornek.edu.tr", "", "yeni-uzun-sifre") is False
    c = client()
    assert c.post("/giris", eposta="hoca@ornek.edu.tr", sifre="uzun-bir-sifre").status_code == 401
    c.post("/giris", eposta="hoca@ornek.edu.tr", sifre="yeni-uzun-sifre")
    assert c.user_id()
    for eposta, sifre in (("ayse.celik@eposta.com.tr", "uzun-bir-sifre"), ("baska@ornek.com", "kisa"), ("baska@ornek.com", "password")):
        with pytest.raises(db.DatabaseRuleError):
            db.save_admin("Biri", eposta, "", sifre)
    assert sql("SELECT COUNT(*) FROM Kullanicilar WHERE RolID=1")[0][0] == 2


def test_publish_script_settings():
    sys.path.insert(0, str(ROOT))
    import internete_ac

    settings = internete_ac.publish_settings("https://biletverse.ornek.ts.net", "k")
    assert settings["DEMO_MODE"] == "0" and settings["COOKIE_SECURE"] == "1" and settings["ACCESS_KEY"] == "k"
    running = '{"BackendState": "Running", "Self": {"DNSName": "biletverse.ornek.ts.net."}}'
    assert internete_ac.site_address(running) == "https://biletverse.ornek.ts.net"
    for status in ("", '{"BackendState": "NeedsLogin", "Self": {"DNSName": ""}}', running.replace("Running", "Stopped")):
        assert internete_ac.site_address(status) is None


def test_azure_scripts_use_turkey_time():
    sys.path.insert(0, str(ROOT))
    import azure_kur

    names = {p.stem for p in (ROOT / "sql").glob("*.sql")}
    assert set(azure_kur.SCRIPTS) == names - {"04_sunum_sorgulari"} and list(azure_kur.SCRIPTS) == sorted(azure_kur.SCRIPTS)
    for name in azure_kur.SCRIPTS:
        text = "".join(azure_kur.convert_sql((ROOT / "sql" / f"{name}.sql").read_text(encoding="utf-8")))
        assert not re.search(r"\b(SYSDATETIME|GETDATE|CURRENT_TIMESTAMP)\b\s*(\(\))?(?!OFFSET)", text) and "USE EtkinlikDB" not in text, name
    assert "SYSDATETIME()" not in (ROOT / "app" / "db.py").read_text(encoding="utf-8")


def test_azure_settings_and_package(tmp_path):
    sys.path.insert(0, str(ROOT))
    import zipfile

    import azure_kur

    state = {"server": "s", "user": "u", "password": "p", "access_key": "k", "secret_key": "x", "host": "ornek.azurewebsites.net"}
    settings = azure_kur.site_settings(state)
    assert settings["DEMO_MODE"] == "0" and settings["ACCESS_KEY"] == "k" and settings["DB_SERVER"] == "s.database.windows.net"
    azure_kur.build_package(tmp_path / "site.zip")
    with zipfile.ZipFile(tmp_path / "site.zip") as package:
        names = package.namelist()
        assert b"\r\n" not in package.read("azure_baslat.sh")
    assert {"requirements.txt", "app/main.py", "app/doluluk_modeli.json", "app/static/style.css"} <= set(names)
    assert not [n for n in names if "__pycache__" in n or "uploads" in n or Path(n).name.startswith(".")]


def test_waits_for_sleeping_database(monkeypatch):
    calls = []

    def connect(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise pyodbc.OperationalError(state, "deneme")
        return "bağlantı"

    monkeypatch.setattr(db.pyodbc, "connect", connect)
    monkeypatch.setattr(db.time, "sleep", lambda s: None)
    state = "HYT00"
    with pytest.raises(pyodbc.Error):
        db.get_connection()
    monkeypatch.setenv("DB_WAKE_SECONDS", "60")
    calls.clear()
    assert db.get_connection() == "bağlantı" and len(calls) == 3
    calls.clear()
    state = "28000"
    with pytest.raises(pyodbc.Error):
        db.get_connection()
    assert len(calls) == 1


def test_no_private_data_for_guests(client):
    for url in ("/satin-al", "/dogrula", "/etkinlik/1"):
        assert "@eposta.com.tr" not in client().get(url).text
    text = client(AYSE).get("/biletlerim?kullanici_id=5").text
    assert "Ayşe Çelik" in text and "Mehmet Arslan" not in text


def test_customer_buys_only_for_self(client, sql):
    client(AYSE).post("/satin-al", etkinlik_id=3, bolum_id=6, kullanici_id=MEHMET, adet=2)
    rows = sql("SELECT TOP 2 KullaniciID FROM Biletler ORDER BY BiletID DESC")
    assert [r[0] for r in rows] == [AYSE, AYSE]
    before = sql("SELECT COUNT(*) FROM Biletler")[0][0]
    client().post("/satin-al", etkinlik_id=3, bolum_id=6, kullanici_id=AYSE, adet=1)
    client(AYSE).post("/satin-al", etkinlik_id=3, bolum_id=6, adet=999999999)
    assert sql("SELECT COUNT(*) FROM Biletler")[0][0] == before


def test_cancel_and_transfer_ownership(client, sql):
    tid = new_ticket()["BiletID"]
    for other in (None, MEHMET, ORG2):
        client(other).post(f"/iptal/{tid}")
        client(other).post(f"/bilet/{tid}/transfer", alici_eposta="elif.sahin@eposta.com.tr")
    assert status(sql, tid) == "AKTIF" and db.get_ticket_owner_id(tid) == AYSE
    client(AYSE).post(f"/bilet/{tid}/transfer", alici_eposta="Mehmet.Arslan@eposta.com.tr")
    assert db.get_ticket_owner_id(tid) == MEHMET
    client(MEHMET).post(f"/iptal/{tid}")
    assert status(sql, tid) == "IPTAL"


def test_coupon_discount_and_refund(sql):
    used = lambda: sql("SELECT KullanimSayisi FROM Kampanyalar WHERE KampanyaKodu='YILBASI25'")[0][0]
    start = used()
    t = new_ticket(code="YILBASI25")
    assert t["SatisFiyati"] == 562.5 and used() == start + 1
    db.cancel_ticket(t["BiletID"])
    assert used() == start


def test_check_in_is_single_use(client, sql):
    t = new_ticket()  # etkinlik 3 -> organizatör 3
    kod = t["BiletKodu"]
    for wrong in (None, AYSE, ORG2):
        client(wrong).post("/dogrula/giris", kod=kod)
    assert "GEÇERLİ BİLET" in client().get(f"/dogrula?kod={kod}").text
    assert "Ayşe" not in client().get(f"/dogrula?kod={kod}").text
    c = client(ORG3)
    c.post("/dogrula/giris", kod=kod)
    assert "kaydedildi" in c.flash()
    c.post("/dogrula/giris", kod=kod)
    assert "daha önce kullanılmış" in c.flash()
    with pytest.raises(db.DatabaseRuleError, match="kullanılmış"):
        db.cancel_ticket(t["BiletID"])
    with pytest.raises(db.DatabaseRuleError, match="kullanılmış"):
        db.transfer_ticket(t["BiletID"], MEHMET)


def test_past_event_rules(client, sql):
    t = new_ticket(event=8, section=16)
    old = sql("SELECT BaslangicTarihi, BitisTarihi FROM Etkinlikler WHERE EtkinlikID=8")[0]
    sql("UPDATE Etkinlikler SET BaslangicTarihi=DATEADD(DAY,-2,SYSDATETIME()), BitisTarihi=DATEADD(DAY,-1,SYSDATETIME()) WHERE EtkinlikID=8")
    try:
        with pytest.raises(db.DatabaseRuleError, match="satılamaz"):
            new_ticket(event=8, section=16)
        with pytest.raises(db.DatabaseRuleError, match="iptal edilemez"):
            db.cancel_ticket(t["BiletID"])
        assert db.get_event_detail(8)["Durum"] == "BITTI"
        assert 8 not in [e["EtkinlikID"] for e in db.get_events(only_active=True)]
    finally:
        sql("UPDATE Etkinlikler SET BaslangicTarihi=?, BitisTarihi=? WHERE EtkinlikID=8", *old)


def test_event_permissions_and_cancel_refunds(client, sql):
    client(ORG3).post("/yonetim/etkinlik-durum/5", durum="IPTAL")  # etkinlik 5 -> organizatör 2
    client().post("/yonetim/etkinlik-durum/5", durum="IPTAL")
    assert db.get_event_detail(5)["Durum"] == "AKTIF"
    tid = new_ticket(event=5, section=10, seat=21, code="OGRENCI15")["BiletID"]
    used = sql("SELECT KullanimSayisi FROM Kampanyalar WHERE KampanyaKodu='OGRENCI15'")[0][0]
    c = client(ORG2)
    c.post("/yonetim/etkinlik-durum/5", durum="IPTAL")
    assert "1 aktif bilet" in c.flash()
    assert status(sql, tid) == "IPTAL"
    assert sql("SELECT OdemeDurumu FROM Odemeler WHERE BiletID=?", tid)[0][0] == "IADE_EDILDI"
    assert sql("SELECT KalanKontenjan FROM BiletBolumleri WHERE BolumID=10")[0][0] == 212
    assert sql("SELECT KullanimSayisi FROM Kampanyalar WHERE KampanyaKodu='OGRENCI15'")[0][0] == used - 1


def test_section_and_event_validation(client):
    for args, msg in (
        ((1, "VIP Blok Ucuz", True, 1, 5), "başka bir bölüm"),
        ((1, "Dev Alan", False, 1, 999999), "kapasitesini"),
        ((1, "Olmayan Blok", True, 1, 5), "eşleşmiyor"),
        ((9, "Ek Alan", False, 1, 5), "sona ermemiş"),
    ):
        with pytest.raises(db.DatabaseRuleError, match=msg):
            db.add_event_section(*args)
    start = datetime.now() + timedelta(days=5)
    end = start + timedelta(hours=2)
    seat = lambda name: {"bolum_adi": name, "koltuklu_mu": True, "birim_fiyat": 1, "toplam_kontenjan": 5}
    with pytest.raises(db.DatabaseRuleError, match="başka bir bölüm"):
        db.create_event_with_sections("X", 1, 1, 2, start, end, [seat("A Blok"), seat("A Blok Ön")])
    with pytest.raises(db.DatabaseRuleError, match="ileri bir tarih"):
        db.create_event_with_sections("X", 1, 1, 2, start - timedelta(days=9), end, [seat("A Blok")])
    c = client(ORG2)
    c.post("/yonetim/etkinlik-ekle", etkinlik_ad="=1+1 Gecesi", kategori_id=1, mekan_id=1, organizator_id=3,
           baslangic_tarihi=start.isoformat(), bitis_tarihi=end.isoformat(),
           **{"bolum_adi[]": "A Blok Tribün", "koltuklu_mu[]": "1", "birim_fiyat[]": "10", "toplam_kontenjan[]": "15"})
    assert "oluşturuldu" in c.flash()
    event = next(e for e in db.get_events() if e["EtkinlikAd"] == "=1+1 Gecesi")
    assert event["OrganizatorID"] == ORG2
    assert ";'=1+1 Gecesi;" in client(ADMIN).get("/rapor/csv").text
    c.post("/yonetim/bolum-ekle", etkinlik_id=event["EtkinlikID"], bolum_adi="Ayakta", koltuklu_mu=0,
           birim_fiyat=5, toplam_kontenjan=20)
    assert db.get_event_detail(event["EtkinlikID"])["SatisTipi"] == "KARMA"


def test_campaign_permissions(client, sql):
    form = dict(baslik="x", indirim_yuzde=10, kullanim_limiti=5, baslangic_tarihi="2026-01-01T00:00", bitis_tarihi="2035-01-01T00:00")
    client().post("/kampanyalar/ekle", kampanya_kodu="ANON", **form)
    client(ORG2).post("/kampanyalar/ekle", kampanya_kodu="GENEL", **form)
    client(ORG2).post("/kampanyalar/ekle", kampanya_kodu="BASKA", etkinlik_id=3, **form)
    client(ORG2).post("/kampanyalar/ekle", kampanya_kodu="A');X('", etkinlik_id=1, **form)
    client(ORG2).post("/kampanyalar/ekle", kampanya_kodu="KENDI", etkinlik_id=1, **form)
    client(ORG2).post("/kampanyalar/1/durum")
    codes = {r[0] for r in sql("SELECT KampanyaKodu FROM Kampanyalar WHERE Baslik='x'")}
    assert codes == {"KENDI"}
    assert sql("SELECT AktifMi FROM Kampanyalar WHERE KampanyaID=1")[0][0]
    client(ADMIN).post("/kampanyalar/6/durum")
    assert not sql("SELECT AktifMi FROM Kampanyalar WHERE KampanyaID=6")[0][0]


def test_reviews(client, sql):
    client().post("/etkinlik/3/yorum", kullanici_id=1, puan=1, yorum_metni="x")
    assert not sql("SELECT 1 FROM EtkinlikYorumlari WHERE EtkinlikID=3 AND KullaniciID=1")
    client(AYSE).post("/etkinlik/3/yorum", kullanici_id=1, puan=4, yorum_metni="Güzeldi")
    yid = sql("SELECT YorumID FROM EtkinlikYorumlari WHERE EtkinlikID=3 AND KullaniciID=4")[0][0]
    client(MEHMET).post(f"/etkinlik/3/yorum/{yid}/sil")
    assert db.get_review_owner_id(yid) == AYSE
    client(AYSE).post(f"/etkinlik/3/yorum/{yid}/sil")
    assert db.get_review_owner_id(yid) is None


def test_favorite_fetch(client):
    c = client(AYSE)
    headers = {"X-Requested-With": "fetch"}
    assert c.http.post("/favori/8", headers=headers).status_code == 400
    r = c.http.post("/favori/8", headers={**headers, "X-CSRF-Token": "t"})
    assert r.json["ok"] and r.json["favori"]


def test_no_double_sale(sql):
    results = []
    barrier = threading.Barrier(10)

    def buy():
        barrier.wait()
        try:
            db.buy_tickets_batch(2, AYSE, [(4, 12)])
            results.append(True)
        except db.DatabaseRuleError:
            results.append(False)

    threads = [threading.Thread(target=buy) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 1 and len(results) == 10


def test_share_link_gate(client, monkeypatch):
    monkeypatch.setattr(main, "ACCESS_KEY", "gizli-anahtar")
    c = client()
    for url in ("/", "/giris", "/static/style.css", "/?anahtar=yanlis"):
        assert c.get(url).status_code == 403
    assert c.post("/demo-giris/1").status_code == 403
    r = c.get("/dogrula?anahtar=gizli-anahtar&kod=abc")
    assert r.status_code == 302 and r.headers["Location"] == "/dogrula?kod=abc"
    assert c.get("/").status_code == 200
    c.post("/demo-giris/4")
    assert c.user_id() == AYSE and c.get("/biletlerim").status_code == 200
    c.http.post("/cikis", data={"csrf_token": main_csrf(c)})
    assert c.user_id() is None and c.get("/").status_code == 200
    monkeypatch.setattr(main, "ACCESS_KEY", "yeni-anahtar")
    assert c.get("/").status_code == 403


def main_csrf(c):
    with c.http.session_transaction() as s:
        return s["csrf_token"]


# ---------- Yönetim, profil, bekleme listesi ----------


def form_date(delta_days):
    return (datetime.now() + timedelta(days=delta_days)).strftime("%Y-%m-%dT%H:%M")


def test_login_returns_to_page(client):
    r = client().get("/profil")
    assert r.headers["Location"].endswith("next=/profil")
    c = client()
    r = c.post("/giris", eposta="elif.sahin@eposta.com.tr", sifre="password", next="/bildirimler")
    assert r.headers["Location"] == "/bildirimler"
    r = client().post("/giris", eposta="elif.sahin@eposta.com.tr", sifre="password", next="https://evil.example/")
    assert "evil" not in r.headers["Location"]
    r = client().post("/giris", eposta="elif.sahin@eposta.com.tr", sifre="yanlis")
    assert r.status_code == 401 and 'value="elif.sahin@eposta.com.tr"' in r.text


def test_profile_and_password(client, sql):
    c = client()
    c.post("/kayit", ad_soyad="Profil Test", eposta="profil@ornek.com", tel="05550001122", sifre="ilk-sifre-1")
    c.post("/profil", ad_soyad="Yeni Ad", eposta="ayse.celik@eposta.com.tr", tel="05550001122")
    assert "zaten" in c.flash()
    c.post("/profil", ad_soyad="Yeni Ad", eposta="profil2@ornek.com", tel="05550001122")
    assert db.get_user_by_id(c.user_id())["AdSoyad"] == "Yeni Ad"
    for data, msg in (
        (("yanlis", "ikinci-sifre", "ikinci-sifre"), "Mevcut şifre"),
        (("ilk-sifre-1", "ikinci-sifre", "farkli-sifre"), "aynı değil"),
        (("ilk-sifre-1", "kisa", "kisa"), "en az 8"),
    ):
        c.post("/profil/sifre", mevcut_sifre=data[0], yeni_sifre=data[1], yeni_sifre_tekrar=data[2])
        assert msg in c.flash()
    c.post("/profil/sifre", mevcut_sifre="ilk-sifre-1", yeni_sifre="ikinci-sifre", yeni_sifre_tekrar="ikinci-sifre")
    assert db.authenticate_user("profil2@ornek.com", "ikinci-sifre")
    assert not db.authenticate_user("profil2@ornek.com", "ilk-sifre-1")
    log = sql("SELECT Islem, EskiDeger, YeniDeger, YapanKullaniciID FROM IslemGecmisi WHERE TabloAdi='Kullanicilar' AND KayitID=?", c.user_id())
    assert {r[0] for r in log} == {"KAYIT", "AD", "EPOSTA", "SIFRE"}
    assert all(r[1] is None and r[2] is None and r[3] == c.user_id() for r in log if r[0] in ("EPOSTA", "SIFRE"))


def test_edit_event_rules(client, sql):
    owner = client(ORG3)  # etkinlik 3 -> organizatör 3
    new_ticket(user=MEHMET)
    data = dict(etkinlik_ad="Yaz Festivali 2", kategori_id=3, baslangic_tarihi=form_date(50), bitis_tarihi=form_date(51))
    for other in (None, AYSE, ORG2):
        client(other).post("/yonetim/etkinlik/3", **data)
    assert db.get_event_detail(3)["EtkinlikAd"] != "Yaz Festivali 2"
    owner.post("/yonetim/etkinlik/3", **{**data, "baslangic_tarihi": form_date(-1)})
    owner.post("/yonetim/etkinlik/3", **{**data, "bitis_tarihi": form_date(49)})
    owner.post("/yonetim/etkinlik/3", **{**data, "baslangic_tarihi": "abc"})
    assert db.get_event_detail(3)["EtkinlikAd"] != "Yaz Festivali 2"
    owner.post("/yonetim/etkinlik/3", **data)
    assert db.get_event_detail(3)["EtkinlikAd"] == "Yaz Festivali 2"
    assert "tarihi değişti" in client(MEHMET).get("/bildirimler").text
    client(ADMIN).post("/yonetim/etkinlik/9", **data)  # sona ermiş etkinlik
    assert db.get_event_detail(9)["EtkinlikAd"] != "Yaz Festivali 2"
    log = sql("SELECT Islem, YapanKullaniciID FROM IslemGecmisi WHERE TabloAdi='Etkinlikler' AND KayitID=3")
    assert {"AD", "BASLANGIC", "BITIS"} <= {r[0] for r in log} and {r[1] for r in log} == {ORG3}


def test_edit_section_rules(client, sql):
    ticket = new_ticket()  # bölüm 6, 750 TL
    owner = client(ORG3)
    before = sql("SELECT ToplamKontenjan, KalanKontenjan FROM BiletBolumleri WHERE BolumID=6")[0]
    satilan = before[0] - before[1]
    owner.post("/yonetim/etkinlik/3/bolum/6", bolum_adi="Genel Giriş", birim_fiyat="800.50", toplam_kontenjan=satilan - 1)
    assert "altına inemez" in owner.flash()
    for bad in ("NaN", "Infinity", "-1", "abc"):
        owner.post("/yonetim/etkinlik/3/bolum/6", bolum_adi="Genel Giriş", birim_fiyat=bad, toplam_kontenjan=200)
    owner.post("/yonetim/etkinlik/3/bolum/1", bolum_adi="X", birim_fiyat="1", toplam_kontenjan=5)  # başka etkinliğin bölümü
    assert "ait değil" in owner.flash()
    owner.post("/yonetim/etkinlik/3/bolum/6", bolum_adi="Genel Giriş", birim_fiyat="800.50", toplam_kontenjan=before[0] + 5)
    row = sql("SELECT BirimFiyat, ToplamKontenjan, KalanKontenjan FROM BiletBolumleri WHERE BolumID=6")[0]
    assert float(row[0]) == 800.5 and row[1] == before[0] + 5 and row[2] == before[1] + 5
    assert float(sql("SELECT SatisFiyati FROM Biletler WHERE BiletID=?", ticket["BiletID"])[0][0]) == 750
    owner.post("/yonetim/etkinlik/3/bolum/6", bolum_adi="Genel Giriş", birim_fiyat="750", toplam_kontenjan=before[0])
    seated = sql("SELECT BolumID, BolumAdi, ToplamKontenjan FROM BiletBolumleri WHERE EtkinlikID=1 AND KoltukluMu=1 ORDER BY BolumID")
    with pytest.raises(db.DatabaseRuleError, match="taşınamaz|başka bir bölüm|fazla olamaz"):
        db.update_section(1, seated[0][0], "VIP Blok", db.Decimal("1"), 5)


def test_waitlist_flow(client, sql):
    # Etkinlik 7 tamamen dolu; 14 ve 15 numaralı kullanıcıların bileti var.
    first, second = client(AYSE), client(MEHMET)
    client().post("/etkinlik/7/bekleme")
    first.post("/etkinlik/3/bekleme")
    assert "hâlâ bilet var" in first.flash()
    first.post("/etkinlik/7/bekleme")
    assert "sıranız: 1" in first.flash()
    first.post("/etkinlik/7/bekleme")
    assert "Zaten" in first.flash()
    second.post("/etkinlik/7/bekleme")
    assert "Sıranız: 2 / 2" in second.get("/etkinlik/7").text
    tid, section, seat = sql("SELECT TOP 1 BiletID, BolumID, KoltukID FROM Biletler WHERE EtkinlikID=7 AND Durum='AKTIF' AND KullaniciID NOT IN (4,5)")[0]
    db.cancel_ticket(tid)
    assert "yer açıldı" in first.get("/bildirimler").text
    assert "yer açıldı" not in second.get("/bildirimler").text
    assert db.get_waitlist_status(7, MEHMET) == {"bekleyen": 1, "sira": 1}
    new_ticket(event=7, section=section, seat=seat)
    states = dict(sql("SELECT KullaniciID, Durum FROM BeklemeListesi WHERE EtkinlikID=7"))
    assert states == {AYSE: "SATIN_ALDI", MEHMET: "BEKLIYOR"}
    second.post("/etkinlik/7/bekleme", islem="ayril")
    assert db.get_waitlist_status(7, MEHMET)["bekleyen"] == 0
    assert db.get_unread_count(AYSE) > 0
    first.post("/bildirimler/oku")
    assert db.get_unread_count(AYSE) == 0


def test_transfer_and_event_cancel_notify(client):
    tid = new_ticket(event=8, section=16)["BiletID"]
    client(AYSE).post(f"/bilet/{tid}/transfer", alici_eposta="elif.sahin@eposta.com.tr")
    assert "bilet gönderildi" in client(6).get("/bildirimler").text
    db.update_event_status(8, "IPTAL")
    assert "iptal edildi" in client(6).get("/bildirimler").text


def test_admin_pages_are_admin_only(client):
    for url in ("/yonetim/mekanlar", "/yonetim/kullanicilar", "/yonetim/gecmis"):
        for user in (None, AYSE, ORG2):
            assert client(user).get(url).status_code == 302
    client(ORG2).post("/yonetim/kullanicilar/2/rol", rol="ADMIN")
    client(ORG2).post("/yonetim/mekanlar", mekan_adi="Kaçak", sehir="X", adres="Y", kapasite=5)
    assert db.get_user_by_id(ORG2)["RolAdi"] == "ORGANIZATOR"
    assert "Kaçak" not in [v["MekanAdi"] for v in db.get_venues_with_blocks()]


def test_roles(client, sql):
    admin = client(ADMIN)
    admin.post("/yonetim/kullanicilar/1/rol", rol="MUSTERI")
    assert db.get_user_by_id(ADMIN)["RolAdi"] == "ADMIN"
    admin.post("/yonetim/kullanicilar/3/rol", rol="MUSTERI")
    assert "aktif etkinliği var" in admin.flash()
    admin.post("/yonetim/kullanicilar/13/rol", rol="ORGANIZATOR")
    assert client(13).get("/yonetim").status_code == 200
    admin.post("/yonetim/kullanicilar/13/rol", rol="YOK")
    admin.post("/yonetim/kullanicilar/13/rol", rol="MUSTERI")
    assert client(13).get("/yonetim").status_code == 302
    log = sql("SELECT EskiDeger, YeniDeger, YapanKullaniciID FROM IslemGecmisi WHERE Islem='ROL' AND KayitID=13 ORDER BY IslemID")
    assert [tuple(r) for r in log] == [("MUSTERI", "ORGANIZATOR", 1), ("ORGANIZATOR", "MUSTERI", 1)]


def test_venue_and_seats_are_sellable(client):
    admin = client(ADMIN)
    admin.post("/yonetim/mekanlar", mekan_adi="Test Salonu", sehir="Eskişehir", adres="Merkez", kapasite=100)
    admin.post("/yonetim/mekanlar", mekan_adi="Test Salonu", sehir="Eskişehir", adres="Merkez", kapasite=100)
    assert "zaten kayıtlı" in admin.flash()
    venue = next(v for v in db.get_venues_with_blocks() if v["MekanAdi"] == "Test Salonu")
    block = lambda ad, sira, koltuk: admin.post(
        "/yonetim/mekanlar/blok", mekan_id=venue["MekanID"], blok_ad=ad, sira_sayisi=sira, koltuk_sayisi=koltuk)
    block("B Blok", 3, 4)
    for ad, sira, koltuk, msg in (
        ("B Blok", 1, 1, "karışıyor"), ("B", 1, 1, "karışıyor"), ("B Blok Üst", 1, 1, "karışıyor"),
        ("C Blok", 10, 10, "kapasitesini"), ("<b>", 1, 1, "yalnızca harf"), ("D", 0, 5, "1–50"),
    ):
        admin.flash()
        block(ad, sira, koltuk)
        assert msg in admin.flash()
    start = datetime.now() + timedelta(days=20)
    eid = db.create_event_with_sections("Yeni Salon Gecesi", 1, venue["MekanID"], ORG2, start, start + timedelta(hours=2),
        [{"bolum_adi": "B Blok", "koltuklu_mu": True, "birim_fiyat": 100, "toplam_kontenjan": 12}])
    section = db.get_event_sections(eid)[0]["BolumID"]
    seats = db.get_section_seat_map(eid, section)
    assert len(seats) == 12
    assert new_ticket(event=eid, section=section, seat=seats[0]["KoltukID"])["SatisFiyati"] == 100
    assert client().get("/mekanlar").status_code == 200


def test_organizer_report_is_scoped(client):
    text = client(ORG2).get("/rapor").text
    own = [e for e in db.get_events() if e["OrganizatorID"] == ORG2]
    others = [e for e in db.get_events() if e["OrganizatorID"] != ORG2]
    csv_text = client(ORG2).get("/rapor/csv").text
    numaralar = {int(satir.split(";")[0]) for satir in csv_text.splitlines()[1:]}
    assert own and others and numaralar == {e["EtkinlikID"] for e in own}
    assert own[0]["EtkinlikAd"] in text
    assert client(AYSE).get("/rapor").status_code == 302
    toplam = lambda sahip: sum(r["adet"] for r in main._sales_series(False, sahip))
    assert 0 < toplam(ORG2) < toplam(None)


def test_audit_page(client):
    new_ticket(code="OGRENCI15")
    text = client(ADMIN).get("/yonetim/gecmis?tablo=Biletler").text
    assert "Satıldı" in text and "Kupon indirimi" in text
    assert client(ADMIN).get("/yonetim/gecmis?sayfa=99999999999&tablo=x").status_code == 200


# ---------- Koltuk tutma ve sipariş sonu ----------


@pytest.fixture
def seats(sql):
    """Etkinlik 1 / bölüm 1'in boş koltukları. Testten sonra biletler ve tutmalar geri alınır."""
    sql("DELETE FROM KoltukTutmalari")
    son = sql("SELECT MAX(BiletID) FROM Biletler")[0][0]
    yield [k["KoltukID"] for k in db.get_section_seat_map(1, 1) if k["Durum"] == "BOS"][:10]
    db.current_actor.set(None)
    sql("DELETE FROM KoltukTutmalari")
    for (tid,) in sql("SELECT BiletID FROM Biletler WHERE BiletID > ? AND Durum='AKTIF'", son):
        db.cancel_ticket(tid)


def seat_state(seat, user=None):
    return next(k["Durum"] for k in db.get_section_seat_map(1, 1, user) if k["KoltukID"] == seat)


def hold(c, seat, event=1, section=1):
    return c.post("/api/koltuk/tut", etkinlik_id=event, bolum_id=section, koltuk_id=seat)


def test_hold_blocks_others_until_released(client, sql, seats):
    ayse, mehmet, seat = client(AYSE), client(MEHMET), seats[0]
    r = hold(ayse, seat)
    assert r.json["ok"] and 590 <= r.json["kalan_saniye"] <= 600
    assert (seat_state(seat, AYSE), seat_state(seat, MEHMET), seat_state(seat)) == ("SENDE", "TUTULUYOR", "TUTULUYOR")
    r = hold(mehmet, seat)
    assert r.status_code == 409 and "başka biri" in r.json["hata"]
    before = sql("SELECT COUNT(*) FROM Biletler")[0][0]
    mehmet.post("/satin-al", etkinlik_id=1, bolum_id=1, koltuk_ids=f"{seats[1]},{seat}")
    assert "başka biri" in mehmet.flash()
    assert sql("SELECT COUNT(*) FROM Biletler")[0][0] == before
    mehmet.post("/api/koltuk/birak", koltuk_id=seat)  # başkasının tutmasını bırakamaz
    assert seat_state(seat, AYSE) == "SENDE"
    ayse.post("/api/koltuk/birak", koltuk_id=seat)
    assert hold(mehmet, seat).json["ok"]


def test_hold_expires(client, sql, seats):
    seat = seats[0]
    hold(client(AYSE), seat)
    sql("UPDATE KoltukTutmalari SET BitisTarihi=DATEADD(SECOND,-1,SYSDATETIME())")
    assert seat_state(seat, AYSE) == "BOS"
    assert hold(client(MEHMET), seat).json["ok"]
    assert seat_state(seat, MEHMET) == "SENDE"


def test_hold_cannot_be_extended(client, sql, seats):
    c = client(AYSE)
    hold(c, seats[0])
    sql("UPDATE KoltukTutmalari SET BitisTarihi=DATEADD(SECOND,60,SYSDATETIME())")
    assert hold(c, seats[1]).json["kalan_saniye"] <= 60
    assert hold(c, seats[0]).json["kalan_saniye"] <= 60


def test_hold_rules(client, sql, seats):
    c = client(AYSE)
    assert hold(client(), seats[0]).status_code == 401
    assert c.post("/api/koltuk/tut", koltuk_id=seats[0]).status_code == 400
    sold = next(k["KoltukID"] for k in db.get_section_seat_map(1, 1) if k["Durum"] == "SATILDI")
    assert "satıldı" in hold(c, sold).json["hata"]
    for event, section, seat in ((1, 2, seats[0]), (1, 3, seats[0]), (3, 1, seats[0]), (9, 1, seats[0]), (1, 1, 99999)):
        assert "satışta değil" in hold(c, seat, event, section).json["hata"]
    assert len(seats) >= 9
    for seat in seats:
        assert hold(c, seat).json["ok"]
    extra = 11 - len(seats)
    if extra > 0:  # sınırı doldurmak için aynı bölüme başka koltuk satırı ekle
        taken = [k["KoltukID"] for k in db.get_section_seat_map(1, 1) if k["Durum"] == "SATILDI"][:extra]
        for seat in taken[:-1]:
            sql("INSERT INTO KoltukTutmalari SELECT 1,1,?,?,MIN(BitisTarihi) FROM KoltukTutmalari", seat, AYSE)
        sql("DELETE FROM KoltukTutmalari WHERE KoltukID=?", seats[-1])
        sql("INSERT INTO KoltukTutmalari SELECT 1,1,?,?,MIN(BitisTarihi) FROM KoltukTutmalari", taken[-1], AYSE)
        assert "en fazla 10" in hold(c, seats[-1]).json["hata"]
    vip = next(k["KoltukID"] for k in db.get_section_seat_map(1, 2) if k["Durum"] == "BOS")
    assert "en fazla 10" in hold(c, vip, section=2).json["hata"]  # sınır bölümlerin toplamı içindir
    c.post("/api/koltuk/birak", koltuk_id=seats[0])
    assert hold(c, vip, section=2).json["ok"]  # farklı bölümler birlikte tutulabilir
    assert sql("SELECT COUNT(*) FROM KoltukTutmalari WHERE KullaniciID=?", AYSE)[0][0] == 10
    baska = next(k["KoltukID"] for k in db.get_section_seat_map(2, 4) if k["Durum"] == "BOS")
    assert hold(c, baska, event=2, section=4).json["ok"]  # etkinlik değişince eskiler bırakılır
    assert sql("SELECT COUNT(*) FROM KoltukTutmalari WHERE KullaniciID=?", AYSE)[0][0] == 1


def test_concurrent_holds_have_one_winner(seats):
    results, barrier = [], threading.Barrier(8)

    def grab(user):
        barrier.wait()
        try:
            db.hold_seat(1, 1, seats[0], user)
            results.append(user)
        except db.DatabaseRuleError:
            pass

    users = [1, 2, 3, 4, 5, 6, 7, 8]
    threads = [threading.Thread(target=grab, args=(u,)) for u in users]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(results) == 1


def test_order_page(client, sql, seats):
    c = client(AYSE)
    hold(c, seats[0])
    r = c.post("/satin-al", etkinlik_id=1, bolum_id=1, koltuk_ids=f"{seats[0]},{seats[1]}", kampanya_kodu="YILBASI25")
    url = r.headers["Location"]
    assert "/satin-al/tamam?bilet=" in url
    text = c.get(url).text
    assert "2 biletiniz hazır" in text and text.count("/qr.svg") == 2 and "1.875,00" in text and "625,00" in text
    assert not sql("SELECT 1 FROM KoltukTutmalari")
    assert client(MEHMET).get(url).status_code == 302 and client().get(url).status_code == 302
    assert c.get("/satin-al/tamam?bilet=abc,,-1").status_code == 302


def test_admin_buys_held_seat_for_customer(client, seats):
    admin = client(ADMIN)
    hold(admin, seats[0])
    r = admin.post("/satin-al", etkinlik_id=1, bolum_id=1, kullanici_id=MEHMET, koltuk_ids=seats[0])
    assert "Mehmet Arslan adına" in admin.get(r.headers["Location"]).text


def test_selection_survives_login(client):
    path = "/satin-al?etkinlik_id=1&bolum_id=1&koltuk=8%2C9&kod=YILBASI25"
    c = client()
    page = c.get("/giris", query_string={"next": path}).text
    assert "koltuk=8%2C9&amp;kod=YILBASI25" in page
    r = c.post("/giris", eposta="elif.sahin@eposta.com.tr", sifre="password", next=path)
    assert r.headers["Location"] == path


def test_customer_pages_have_no_technical_words(client, sql, seats):
    c = client(AYSE)
    tid = new_ticket()["BiletID"]
    c.post(f"/iptal/{tid}")
    assert "iade edildi" in c.flash()
    for url in ("/", "/satin-al?etkinlik_id=1", "/etkinlik/1", "/biletlerim", "/takvim", "/mekanlar"):
        text = re.sub(r"<script.*?</script>|<[^>]+>", " ", c.get(url).text, flags=re.S)
        assert not re.search(r"sp_|trg_|KREDI_KARTI|IADE_EDILDI|TRANSACTION|Atomik|\bKARMA\b|\bNUMARALI\b", text), url


def test_every_post_form_has_csrf_token():
    missing = []
    for path in (main.APP_DIR / "templates").glob("*.html"):
        for form in re.findall(r"<form\b.*?</form>", path.read_text(encoding="utf-8"), flags=re.S | re.I):
            if re.search(r"method=.post", form[: form.index("</form>")], re.I) and "csrf_token" not in form:
                missing.append((path.name, form[:80]))
    assert not missing


def test_buy_through_the_rendered_form(client, sql, seats):
    """Formu tarayıcı gibi, yalnızca sayfada bulunan alanlarla gönderir."""
    c = client(AYSE)
    form = re.search(r'<form id="purchaseForm".*?</form>', c.get("/satin-al?etkinlik_id=1").text, re.S)[0]
    data = dict(re.findall(r'<input type="hidden" name="(\w+)"[^>]*value="([^"]*)"', form))
    assert "koltuklar" in data and 'name="adet_3"' in form
    data.update(koltuklar=f"1:{seats[0]}", odeme_yontemi="KREDI_KARTI", kampanya_kodu="", adet_3=0)
    r = c.http.post("/satin-al", data=data)
    assert "/satin-al/tamam" in r.headers["Location"]


def test_one_order_can_mix_sections(client, sql, seats):
    c = client(AYSE)
    vip = next(k["KoltukID"] for k in db.get_section_seat_map(1, 2) if k["Durum"] == "BOS")
    assert hold(c, seats[0]).json["ok"] and hold(c, vip, section=2).json["ok"]
    kalan = dict(sql("SELECT BolumID, KalanKontenjan FROM BiletBolumleri WHERE EtkinlikID=1"))
    r = c.post("/satin-al", etkinlik_id=1, koltuklar=f"2:{vip},1:{seats[0]}", adet_3=2, kampanya_kodu="YILBASI25")
    text = c.get(r.headers["Location"]).text
    # (2500 + 1250 + 2 x 850) x 0,75
    assert "4 biletiniz hazır" in text and "4.087,50" in text
    assert dict(sql("SELECT BolumID, KalanKontenjan FROM BiletBolumleri WHERE EtkinlikID=1")) == {1: kalan[1] - 1, 2: kalan[2] - 1, 3: kalan[3] - 2}


def test_mixed_order_is_all_or_nothing(client, sql, seats):
    c = client(AYSE)
    once = sql("SELECT COUNT(*) FROM Biletler")[0][0]
    dolu = next(k["KoltukID"] for k in db.get_section_seat_map(1, 1) if k["Durum"] == "SATILDI")
    vip = next(k["KoltukID"] for k in db.get_section_seat_map(1, 2) if k["Durum"] == "BOS")
    for form in (dict(koltuklar=f"2:{vip},1:{dolu}"), dict(koltuklar=f"2:{seats[0]}"), dict(koltuklar=f"1:{seats[0]},1:{seats[0]}"),
                 dict(koltuklar=f"1:{seats[0]}", adet_3=10), dict(koltuklar="", adet_3=11), dict(koltuklar="", adet_3=-1),
                 dict(koltuklar="", adet_3=0), dict(koltuklar="1"), dict(koltuklar="a:b"), dict(koltuklar="", adet_1=1),
                 dict(koltuklar="", adet_6=1), dict(koltuklar="", adet_x=1)):
        r = c.post("/satin-al", etkinlik_id=1, **form)
        assert "/satin-al/tamam" not in r.headers["Location"], form
        assert c.flash(), form
    assert sql("SELECT COUNT(*) FROM Biletler")[0][0] == once


def test_hall_plan_and_live_state(client, seats):
    ayse = client(AYSE)
    hold(ayse, seats[0])
    text = ayse.get("/satin-al?etkinlik_id=1").text
    assert text.count('class="seat"') == 220 and 'name="adet_3"' in text
    assert [m for m in re.findall(r'id="bolum-(\d+)"', text)] == ["3", "2", "1"]  # sahne önü, VIP, tribün

    def durum(c):
        data = c.get("/api/etkinlik/1/koltuklar").json
        assert {b["BolumID"] for b in data["bolumler"]} == {1, 2, 3}
        return next(k for k in data["koltuklar"] if k["KoltukID"] == seats[0])

    assert durum(ayse)["Durum"] == "SENDE" and float(durum(ayse)["KalanSaniye"]) > 590
    assert durum(client(MEHMET))["Durum"] == "TUTULUYOR" and durum(client())["KalanSaniye"] is None


# ---------- Etkinlik içeriği ve fotoğraf ----------


def photo(size=(1000, 600), fmt="JPEG", mode="RGB", **save):
    buf = io.BytesIO()
    Image.new(mode, size, "red").save(buf, fmt, **save)
    return buf.getvalue()


@pytest.fixture
def edit(client, sql, monkeypatch, tmp_path):
    """Etkinlik 6'yı (organizatör 8) formdaki bütün alanlarla kaydeder. Sonunda eski haline döner."""
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "foto")
    alanlar = "EtkinlikAd, KategoriID, BaslangicTarihi, BitisTarihi, Aciklama, Sanatcilar, YasSiniri, KapiOnceDakika, GorselDosya"
    eski = sql(f"SELECT {alanlar} FROM Etkinlikler WHERE EtkinlikID=6")[0]

    def send(user=8, foto=None, dosya_adi="foto.jpg", **degisen):
        data = dict(etkinlik_ad=eski[0], kategori_id=eski[1], baslangic_tarihi=eski[2].isoformat(),
                    bitis_tarihi=eski[3].isoformat(), aciklama="", sanatcilar="", yas_siniri="", kapi_once_dakika="")
        data.update(degisen)
        if foto is not None:
            data["fotograf"] = (io.BytesIO(foto), dosya_adi)
        return client(user).post("/yonetim/etkinlik/6", **data)

    send.dosyalar = lambda: sorted((tmp_path / "foto").glob("*.jpg"))
    send.kucukler = lambda: sorted(f.name for f in (tmp_path / "foto" / "kucuk").glob("*"))
    yield send
    sql("UPDATE Etkinlikler SET " + ", ".join(f"{a.strip()}=?" for a in alanlar.split(",")) + " WHERE EtkinlikID=6", *eski)


def test_sample_content_is_shown(client):
    text = client().get("/etkinlik/1").text
    assert "senfoni orkestrası düzenlemeleriyle" in text and "2 saat 45 dakika" in text
    assert "20:00" in text and "7 yaş ve üzeri" in text


def test_content_is_saved_and_escaped(client, sql, edit):
    r = edit(aciklama="Satır 1\r\nSatır 2 <script>alert(1)</script>", sanatcilar="  A   B ", yas_siniri="18", kapi_once_dakika="30")
    assert r.status_code == 302
    row = sql("SELECT Aciklama, Sanatcilar, YasSiniri, KapiOnceDakika FROM Etkinlikler WHERE EtkinlikID=6")[0]
    assert tuple(row) == ("Satır 1\nSatır 2 <script>alert(1)</script>", "A B", 18, 30)
    text = client().get("/etkinlik/6").text
    assert "&lt;script&gt;alert(1)" in text and "<script>alert(1)" not in text and "20:30" in text
    assert edit(aciklama="x\r\n" * 1000).status_code == 302  # CRLF iki karakter sayılmaz
    edit()
    assert "henüz açıklama eklemedi" in client().get("/etkinlik/6").text
    log = {r[0] for r in sql("SELECT Islem FROM IslemGecmisi WHERE TabloAdi='Etkinlikler' AND KayitID=6")}
    assert {"ACIKLAMA", "SANATCILAR", "YAS_SINIRI", "KAPI"} <= log


def test_invalid_content_keeps_the_typed_text(sql, edit):
    before = tuple(sql("SELECT Aciklama, YasSiniri FROM Etkinlikler WHERE EtkinlikID=6")[0])
    for bad in (dict(yas_siniri="19"), dict(yas_siniri="abc"), dict(kapi_once_dakika="601"), dict(kapi_once_dakika="-1"),
                dict(sanatcilar="x" * 201), dict(etkinlik_ad=""), dict(baslangic_tarihi="abc")):
        r = edit(aciklama="Uzun uzun yazdım", **bad)
        assert r.status_code == 400 and "Uzun uzun yazdım" in r.text, bad
    assert edit(aciklama="x" * 2001).status_code == 400
    assert tuple(sql("SELECT Aciklama, YasSiniri FROM Etkinlikler WHERE EtkinlikID=6")[0]) == before


def test_photo_upload_replace_and_remove(client, edit):
    exif = Image.Exif()
    exif[0x010E] = "gizli-konum"
    assert edit(foto=photo((3000, 1500), exif=exif)).status_code == 302
    (ilk,) = edit.dosyalar()
    with Image.open(ilk) as img:
        assert img.format == "JPEG" and img.size == (1600, 800) and not img.getexif()
    assert b"gizli-konum" not in ilk.read_bytes()
    for url in ("/", "/etkinlik/6", "/satin-al?etkinlik_id=6", "/takvim?yil=2027&ay=3", "/mekanlar"):
        assert client().get(url).status_code == 200
    assert f"uploads/events/{ilk.name}" in client().get("/etkinlik/6").text
    assert edit.kucukler() == [ilk.name]
    assert f"uploads/events/kucuk/{ilk.name}" in client().get("/").text
    assert edit(aciklama="foto kalsın").status_code == 302 and edit.dosyalar() == [ilk]
    assert edit(foto=photo(fmt="PNG", mode="RGBA"), dosya_adi="../../x.png").status_code == 302
    (yeni,) = edit.dosyalar()
    assert yeni != ilk and edit.kucukler() == [yeni.name]
    edit(fotografi_kaldir="1")
    assert edit.dosyalar() == [] and edit.kucukler() == [] and "ev_6_acikhava" in client().get("/etkinlik/6").text


def test_bad_photos_are_rejected(client, sql, edit):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="900" height="900"><script>alert(1)</script></svg>'
    for data, msg in ((b"<?php echo 1; ?>", "okunamadı"), (svg, "okunamadı"), (photo(fmt="GIF"), "okunamadı"), (b"", "okunamadı"),
                      (photo()[:600], "okunamadı"), (photo((599, 400)), "en az 600"), (photo((8000, 5001)), "çözünürlüğü")):
        r = edit(foto=data, aciklama="metin durur")
        assert r.status_code == 400 and msg in r.text and "metin durur" in r.text, msg
    assert edit(foto=b"x" * (main.MAX_PHOTO_BYTES + 1)).status_code == 400
    assert edit(foto=b"x" * (6 * 1024 * 1024)).status_code == 413
    edit(foto=photo(), etkinlik_ad="")  # form hatasında yüklenen dosya ortada kalmaz
    for user in (None, AYSE, ORG2):
        assert edit(user=user, foto=photo()).status_code in (302, 413)
    assert edit.dosyalar() == []
    assert sql("SELECT GorselDosya FROM Etkinlikler WHERE EtkinlikID=6")[0][0] is None


def test_missing_photo_file_falls_back(client, sql, edit):
    sql("UPDATE Etkinlikler SET GorselDosya='yok.jpg' WHERE EtkinlikID=6")
    assert "ev_6_acikhava" in client().get("/etkinlik/6").text


def test_door_time_follows_start(client, edit):
    yeni = (datetime.now() + timedelta(days=40)).replace(hour=19, minute=0, second=0, microsecond=0)
    edit(kapi_once_dakika="90", baslangic_tarihi=yeni.isoformat(), bitis_tarihi=(yeni + timedelta(days=1, minutes=5)).isoformat())
    text = client().get("/etkinlik/6").text
    assert "17:30" in text and "1 gün 5 dakika" in text


# ---------- Ana sayfa ve erişilebilirlik ----------


def test_home_hides_sales_numbers_from_visitors(client):
    for user in (None, AYSE):
        text = client(user).get("/").text
        assert "Satış özeti" not in text and "Toplam Ciro" not in text
    assert "Satış özeti" in client(ORG2).get("/").text and "Toplam Ciro" not in client(ORG2).get("/").text
    assert "Toplam Ciro" in client(ADMIN).get("/").text


def test_home_lists_available_events_first(client):
    text = client().get("/").text
    durumlar = re.findall(r'<article class="event-card[^>]*?data-status="(\w+)"', text, re.S)
    sira = {"SATISTA": 0, "TUKENDI": 1, "BITTI": 2, "IPTAL": 2}
    assert len(durumlar) >= 10 and [sira[d] for d in durumlar] == sorted(sira[d] for d in durumlar)
    kapak = text.split('id="heroSlides"')[1].split("</section>")[0]
    assert "Bilet Al" in kapak and "Kuğu Gölü" not in kapak and "Valorant" not in kapak
    assert text.count("<h1") == 1


def test_stock_images_are_small():
    klasor = main.APP_DIR / "static" / "events"
    for f in klasor.glob("*.jpg"):
        assert (klasor / "kucuk" / f.name).stat().st_size < 100_000, f.name
        assert f.stat().st_size < 400_000, f.name


@pytest.mark.parametrize("url", ["/", "/giris", "/satin-al?etkinlik_id=1", "/etkinlik/1", "/biletlerim", "/kampanyalar", "/dogrula",
                                 "/profil", "/rapor", "/takvim", "/yonetim", "/yonetim/etkinlik/1", "/yonetim/mekanlar",
                                 "/yonetim/kullanicilar", "/yonetim/gecmis", "/yonetim/doluluk"])
def test_every_field_and_button_has_a_name(client, url):
    r = client(None if url == "/giris" else ADMIN).get(url)
    assert r.status_code == 200 and '<meta name="description"' in r.text
    html = re.sub(r"<script.*?</script>", "", r.text, flags=re.S)
    idler = re.findall(r'\sid="([^"]+)"', html)
    assert len(idler) == len(set(idler)), [i for i in idler if idler.count(i) > 1]
    etiketli = set(re.findall(r'<label[^>]*\bfor="([^"]+)"', html))
    disarida = re.sub(r"<label\b(?:(?!</label>).)*<(?:input|select|textarea)(?:(?!</label>).)*</label>", "", html, flags=re.S)
    for tag in re.findall(r"<(?:input|select|textarea)\b[^>]*>", disarida):
        if re.search(r'type="(hidden|submit)"|aria-label', tag):
            continue
        kimlik = re.search(r'\sid="([^"]+)"', tag)
        assert kimlik and kimlik[1] in etiketli, tag
    for acilis, icerik in re.findall(r"<button\b([^>]*)>(.*?)</button>", html, re.S):
        metin = re.sub(r"<[^>]+>|&\w+;|&#\d+;", "", icerik)
        assert "aria-label" in acilis or re.search(r"\w", metin), acilis


def test_hero_has_time_bar_without_pause_button(client):
    text = client().get("/").text
    assert 'id="heroProgress"' in text and "heroPause" not in text and "heroNext" not in text


def test_rows_are_letters_everywhere(client, seats):
    assert [main.row_letter_filter(x) for x in ("1", 2, "26", "27", "52", "53", "B", "0")] == ["A", "B", "Z", "AA", "AZ", "BA", "B", "0"]
    c = client(AYSE)
    assert 'data-ad="Sıra C No 5"' in c.get("/satin-al?etkinlik_id=1").text
    koltuk = next(k["KoltukID"] for k in db.get_section_seat_map(1, 1) if (k["SiraNo"], k["KoltukNo"]) == ("3", 5))
    url = c.post("/satin-al", etkinlik_id=1, koltuklar=f"1:{koltuk}").headers["Location"]
    assert "Sıra C, Koltuk 5" in c.get(url).text
    assert "Sıra C" in c.get("/biletlerim").text
    kod = next(t["BiletKodu"] for t in db.get_tickets(AYSE) if t["Durum"] == "AKTIF" and t["SiraNo"] == "3" and t["KoltukNo"] == 5)
    assert "Sıra C" in c.get(f"/dogrula?kod={kod}").text


def test_site_name(client):
    for url in ("/", "/giris", "/yok"):
        text = client().get(url).text
        assert "BiletVerse" in text and not re.search("Etkinlik Biletverse|EtkinlikBilet|BİLETVERSE", text)


def test_logo(client):
    c = client()
    for ad in ("logo.svg", "favicon.svg"):
        r = c.get("/static/" + ad)
        assert r.status_code == 200 and r.mimetype == "image/svg+xml"
    for url in ("/", "/giris", "/yok"):
        text = c.get(url).text
        assert "favicon.svg" in text and "brand-logo.jpg" not in text


def test_login_cover_photo(client):
    c = client()
    assert 'class="auth-cover"' in c.get("/giris").text
    assert 'url("giris-kapak.jpg")' in c.get("/static/style.css").text
    assert c.get("/static/giris-kapak.jpg").mimetype == "image/jpeg"


def test_event_card_is_shared_and_simple(client):
    text = client().get("/").text
    kart = re.search(r'<article class="event-card.*?</article>', text, re.S).group(0)
    assert "/etkinlik/" in kart and "Bilet Al" in kart and "Doluluk" not in kart and "Organizat" not in kart
    for url in ("/etkinlik/1", "/takvim?yil=2027&ay=3"):
        assert 'class="event-card-photo"' in client().get(url).text, url
    tukenen = re.search(r'<article class="event-card[^>]*?data-status="TUKENDI".*?</article>', text, re.S).group(0)
    assert "Tükendi" in tukenen and "/satin-al" not in tukenen


def test_favorites_page_card_can_be_removed(client):
    c = client(AYSE)
    if 1 not in db.get_favorite_ids(AYSE):
        c.post("/favori/1")
    assert 'class="fav-heart-btn active"' in c.get("/favorilerim").text


def test_icons_exist_and_no_emoji_left(client):
    import html as h
    tanimli = set(re.findall(r'<symbol id="(\w+)"', (main.APP_DIR / "static" / "ikonlar.svg").read_text(encoding="utf-8")))
    for f in (main.APP_DIR / "templates").glob("*.html"):
        metin = f.read_text(encoding="utf-8")
        assert set(re.findall(r"ikon\('(\w+)'\)", metin)) <= tanimli, f.name
        assert not [k for k in h.unescape(metin) if ord(k) >= 0x1F000 or k in "♥♡⚡⚙✔✖⚠▦"], f.name
    assert "ikonlar.svg#konum" in client().get("/").text


KONSERLER = {"İstanbul Gece Konseri": ("KONTENJAN", "Ayakta"), "Yıldızlar Altında Konser": ("KARMA", "Karışık"),
             "Piyano ve Yaylılar: Akustik Akşam": ("NUMARALI", "Oturmalı")}


@pytest.mark.parametrize("ad", KONSERLER)
def test_concert_layouts(client, sql, ad):
    tip, etiket = KONSERLER[ad]
    satirlar = sql("SELECT EtkinlikID, SatisTipi FROM Etkinlikler WHERE EtkinlikAd=?", ad)
    assert len(satirlar) == 1 and satirlar[0][1] == tip          # betik iki kez çalıştı, kayıt tek
    eid = satirlar[0][0]
    koltuklu = {bool(r[0]) for r in sql("SELECT KoltukluMu FROM BiletBolumleri WHERE EtkinlikID=?", eid)}
    assert koltuklu == {"KONTENJAN": {False}, "KARMA": {True, False}, "NUMARALI": {True}}[tip]
    assert f"Konser • {etiket}" in client().get("/").text and f"{etiket}. " in client().get(f"/etkinlik/{eid}").text
    plan = client().get(f"/satin-al?etkinlik_id={eid}").text
    assert ('class="hall-row"' in plan) == (True in koltuklu) and ('name="adet_' in plan) == (False in koltuklu)
    for bolum, kol in sql("SELECT BolumID, KoltukluMu FROM BiletBolumleri WHERE EtkinlikID=?", eid):
        koltuk = next(k["KoltukID"] for k in db.get_section_seat_map(eid, bolum)) if kol else None
        assert new_ticket(user=MEHMET, event=eid, section=bolum, seat=koltuk)["BiletID"]


def test_new_event_form_has_layout_choice(client):
    text = client(ORG2).get("/yonetim").text
    assert [d for d in re.findall(r'data-duzen="(\w+)"', text)] == ["ayakta", "karisik", "oturmali"]


SALONLAR = {(1, "VIP Blok"): 40, (1, "A Blok"): 180, (3, "Salon A"): 212, (3, "Balkon"): 80,
            (4, "Tribün A"): 187, (5, "Ana Salon"): 224, (6, "Protokol"): 50}


def test_hall_sizes_and_shapes(sql):
    sayilar = {(m, b): n for m, b, n in sql("SELECT MekanID, BlokAd, COUNT(*) FROM Koltuklar WHERE MekanID<=6 GROUP BY MekanID, BlokAd")}
    assert sayilar == SALONLAR
    planlar = {}
    for m, b in SALONLAR:
        satir = sql("SELECT SiraNo, PlanSutun FROM Koltuklar WHERE MekanID=? AND BlokAd=? ORDER BY SiraNo, PlanSutun", m, b)
        siralar = {}
        for s, x in satir:
            siralar.setdefault(s, []).append(x)
        assert all(q - p >= 2 for xs in siralar.values() for p, q in zip(xs, xs[1:]))  # koltuklar üst üste binmez
        assert min(x for _, x in satir) == 1
        planlar[m, b] = tuple(sorted((int(s), tuple(xs)) for s, xs in siralar.items()))
    assert len(set(planlar.values())) == len(SALONLAR)


def test_sections_follow_the_new_halls(client, sql):
    for bolum, toplam in ((1, 180), (2, 40), (12, 187), (14, 50), (15, 224), (20, 80)):
        t, k = sql("SELECT ToplamKontenjan, KalanKontenjan FROM BiletBolumleri WHERE BolumID=?", bolum)[0]
        satilan = sql("SELECT COUNT(*) FROM Biletler WHERE BolumID=? AND Durum='AKTIF'", bolum)[0][0]
        assert (t, k) == (toplam, toplam - satilan)
    assert sql("SELECT ToplamKontenjan FROM BiletBolumleri WHERE BolumID=17")[0][0] == 10  # bitmiş etkinlik değişmez
    davet = sql("SELECT COUNT(*), SUM(SatisFiyati) FROM Biletler b JOIN Kullanicilar u ON u.KullaniciID=b.KullaniciID WHERE u.AdSoyad=N'Protokol Davetlisi' AND b.EtkinlikID=7")[0]
    assert davet[0] >= 39 and davet[1] == 0
    assert sql("SELECT is_disabled FROM sys.triggers WHERE name='trg_BiletEklendi_KontenjanDus'")[0][0] is False
    assert not db.verify_password("!", "!")


def test_plan_without_columns_is_centered():
    rows = [{"koltuklar": [{"PlanSutun": None} for _ in range(n)]} for n in (3, 5)]
    assert main._place_seats(rows) == 10
    assert [[k["X"] for k in r["koltuklar"]] for r in rows] == [[3, 5, 7], [1, 3, 5, 7, 9]]


# ---------- Takip, takvim, öneri ve filtre ----------

def test_follow_and_new_event_notice(client, sql):
    c = client(MEHMET)
    assert "Takip et<" in c.get("/etkinlik/1").text
    c.post("/organizator/2/takip", next="/etkinlik/1")
    assert "Takip ediyorsunuz" in c.flash()
    page = c.get("/etkinlik/1").text
    assert "Takiptesiniz" in page and "1 takipçi" in page and "Zeynep Demir" in c.get("/profil").text
    bas = datetime.now() + timedelta(days=700)
    bolum = [{"bolum_adi": "Ayakta", "koltuklu_mu": False, "birim_fiyat": 10, "toplam_kontenjan": 5}]
    eid = db.create_event_with_sections("Takip Denemesi", 1, 2, 2, bas, bas + timedelta(hours=2), bolum)
    assert "Zeynep Demir yeni bir etkinlik açtı: Takip Denemesi" in c.get("/bildirimler").text
    assert "Takip Denemesi" not in client(AYSE).get("/bildirimler").text
    db.update_event_status(eid, "IPTAL")
    c.post("/organizator/2/takip", next="/profil")
    assert "bıraktınız" in c.flash() and not sql("SELECT 1 FROM OrganizatorTakip")


def test_follow_rules(client, sql):
    assert "/giris" in client().post("/organizator/2/takip").headers["Location"]
    for uid, hedef, msg in ((2, 2, "Kendinizi"), (MEHMET, AYSE, "bulunamadı"), (MEHMET, 99999, "bulunamadı")):
        c = client(uid)
        c.post(f"/organizator/{hedef}/takip")
        assert msg in c.flash()
    r = client(MEHMET).post("/organizator/2/takip", next="https://kotu.example/x")
    assert "kotu.example" not in r.headers["Location"]
    sql("DELETE FROM OrganizatorTakip")
    assert "Takip et<" not in client(2).get("/etkinlik/1").text


def test_calendar_file(client, sql):
    r = client().get("/etkinlik/12/takvim.ics")
    assert r.mimetype == "text/calendar" and client().get("/etkinlik/99999/takvim.ics").status_code == 404
    satirlar = r.get_data().split(b"\r\n")
    assert max(map(len, satirlar)) <= 75
    metin = r.text.replace("\r\n ", "")
    bas = sql("SELECT BaslangicTarihi FROM Etkinlikler WHERE EtkinlikID=12")[0][0]
    assert f"DTSTART:{bas - timedelta(hours=3):%Y%m%dT%H%M%S}Z" in metin and "SUMMARY:Yıldızlar Altında Konser" in metin
    assert "LOCATION:İzmir Kültürpark Açıkhava\\, " in metin
    sayfa = client().get("/etkinlik/12").text
    assert "calendar.google.com" in sayfa and "takvim.ics" in sayfa and "takvim.ics" not in client().get("/etkinlik/10").text


def test_recommendations_are_personal(client, sql):
    assert "Size özel" not in client().get("/").text
    text = client(AYSE).get("/").text
    bolum = text.split('class="for-you"')[1].split("</section>")[0]
    bilinen = {t["EtkinlikID"] for t in db.get_tickets(AYSE) if t["Durum"] == "AKTIF"} | set(db.get_favorite_ids(AYSE))
    onerilen = [int(x) for x in re.findall(r'data-fav="(\d+)"', bolum)]
    assert 1 <= len(onerilen) <= 4 and not bilinen & set(onerilen) and "sevdiğiniz için" in bolum


def test_date_options_have_events(client):
    simdi = datetime.now()
    olay = lambda gun: {"BaslangicTarihi": simdi + timedelta(days=gun)}
    secenek = main._date_options([olay(-5), olay(400), olay(3)])
    assert all(s["adet"] for s in secenek) and "Önümüzdeki 30 gün" in [s["ad"] for s in secenek]
    aralik = datetime(2027, 12, 15)
    if aralik > simdi:
        assert main._date_options([{"BaslangicTarihi": aralik}])[-1] == {"ad": "Aralık 2027", "deger": "2027-12-01_2028-01-01", "adet": 1}
    assert main._date_options([]) == []
    text = client().get("/").text
    assert 'id="sortSelect"' in text and "Tüm fiyatlar" in text


def test_seat_finder_and_price_note(client):
    text = client().get("/satin-al?etkinlik_id=1").text
    assert "Kaç kişisiniz?" in text and "hizmet bedeli eklenmez" in text and 'data-x="' in text
    for eid in (7, 11):  # tükenmiş ve ayakta etkinlikte koltuk aranmaz
        assert 'id="finderBtn"' not in client().get(f"/satin-al?etkinlik_id={eid}").text


# ---------- Doluluk tahmini ----------

MUHSIN, SULTANGAZI = "Harbiye Muhsin Ertuğrul Sahnesi", "Sultangazi Hoca Ahmet Yesevi Sahnesi"


def mekan_no(sql, ad):
    return sql("SELECT MekanID FROM Mekanlar WHERE MekanAdi=?", ad)[0][0]


def test_all_tables_are_defined_in_schema_file(sql):
    """Tablo ve sütun tanımları yalnızca 01_schema.sql dosyasında; diğer betikler yalnızca geçici tablo açar."""
    betikler = {p.name: p.read_text(encoding="utf-8") for p in (Path(db.__file__).resolve().parent.parent / "sql").glob("*.sql")}
    sema = betikler.pop("01_schema.sql")
    assert set(re.findall(r"CREATE TABLE (\w+)", sema)) == {r[0] for r in sql("SELECT name FROM sys.tables")}
    for ad, metin in betikler.items():
        assert not re.search(r"(CREATE|ALTER) TABLE (?!#)", metin), ad


def test_history_data_is_loaded_once(sql):
    """Betik conftest'te iki kez çalışır; kayıt ve koltuk ikiye katlanmamalı."""
    adet, gecerli = sql("SELECT COUNT(*), SUM(IIF(DislamaNedeni IS NULL, 1, 0)) FROM GecmisGosterimler")[0]
    assert (adet, gecerli) == (9109, main.tahmin.model()["egitim_sayisi"])
    for ad in main.tahmin.model()["salon"]:
        koltuk, kapasite, sutun = sql("SELECT COUNT(*), MAX(m.Kapasite), COUNT(DISTINCT CONCAT(k.SiraNo, '-', k.PlanSutun)) "
                                      "FROM Koltuklar k JOIN Mekanlar m ON m.MekanID=k.MekanID WHERE m.MekanAdi=?", ad)[0]
        assert koltuk == kapasite == sutun, ad


def test_model_and_database_agree_on_history(sql):
    for ad, turler in main.tahmin.model()["salon"].items():
        for tur, ozet in turler.items():
            adet = sql("SELECT COUNT(*) FROM vw_GecmisDoluluk d JOIN Mekanlar m ON m.MekanID=d.MekanID WHERE m.MekanAdi=? AND d.Tur=?", ad, tur)[0][0]
            assert adet == ozet["adet"], (ad, tur)


def test_estimate_is_sensible():
    t = main.tahmin.tahmin_et
    zaman = datetime(2027, 1, 17, 15)
    iyi, kotu = t(MUHSIN, "Yetişkin", zaman), t(SULTANGAZI, "Yetişkin", zaman)
    assert iyi["risk"] < 15 < 50 < kotu["risk"] and iyi["doluluk"] > kotu["doluluk"] and kotu["seviye"] == "Yüksek"
    assert t("Zorlu PSM Turkcell Sahnesi", "Yetişkin", zaman) is None and t("Kadıköy Haldun Taner Sahnesi", "Müzikal", zaman) is None
    for ay in range(1, 13):
        for ad, turler in main.tahmin.model()["salon"].items():
            for tur in turler:
                s = t(ad, tur, datetime(2028, ay, 28, 20, 30))
                assert s is None or (0 <= s["risk"] <= 100 and 0 <= s["doluluk"] <= 100)
    assert t("Kadıköy Haldun Taner Sahnesi", "Yetişkin", zaman)["risk_metni"] == "%5'ten az"
    seviye = main.tahmin.risk_seviyesi
    assert [seviye(x) for x in (0.094, 0.096, 0.104, 0.244, 0.246)] == ["Düşük", "Orta", "Orta", "Orta", "Yüksek"]
    sinama = main.tahmin.model()["sinama"]
    assert sinama["seviye"]["Düşük"]["bos_yuzde"] < sinama["seviye"]["Orta"]["bos_yuzde"] < sinama["seviye"]["Yüksek"]["bos_yuzde"]
    assert sinama["hata"] < sinama["hata_tek_sayi"]


def test_estimate_page(client, sql):
    c, mid = client(ORG2), mekan_no(sql, MUHSIN)
    gun = (datetime.now() + timedelta(days=40)).strftime("%Y-%m-%d")
    r = c.get(f"/yonetim/doluluk?mekan_id={mid}&tur=Yetişkin&zaman={gun}T20:30")
    assert r.status_code == 200 and "Boş kalma riski" in r.text and "Aynı hafta içindeki" in r.text and "creativecommons.org" in r.text
    for q, mesaj in ((f"mekan_id={mid}&tur=Yetişkin&zaman=2020-01-01T20:30", "ileri bir tarih"),
                     (f"mekan_id={mekan_no(sql, 'Müze Gazhane Meydan Sahne')}&tur=Çocuk&zaman={gun}T20:30", "Yetişkin oyunu seçebilirsiniz")):
        assert mesaj in c.get("/yonetim/doluluk?" + q).text
    for q in ("mekan_id=x", "mekan_id=1&tur=Yetişkin&zaman=2027-01-01T20:30", f"mekan_id={mid}&tur=Bale&zaman={gun}T20:30",
              f"mekan_id={mid}&tur=Yetişkin&zaman=yarın", f"mekan_id={mid}&tur=Yetişkin&zaman=9999-12-31T20:30"):
        assert c.get("/yonetim/doluluk?" + q).status_code == 400, q
    assert client(AYSE).get("/yonetim/doluluk").status_code == 302


def test_estimate_api(client, sql):
    c, gun = client(ORG2), (datetime.now() + timedelta(days=40)).strftime("%Y-%m-%dT20:30")
    ok = c.get(f"/api/doluluk-tahmini?mekan_id={mekan_no(sql, MUHSIN)}&tur=Yetişkin&zaman={gun}").get_json()
    assert {"risk", "risk_metni", "seviye", "doluluk", "sinif"} == set(ok)
    assert "geçmiş kaydı yok" in c.get(f"/api/doluluk-tahmini?mekan_id=1&tur=Yetişkin&zaman={gun}").get_json()["neden"]
    assert c.get("/api/doluluk-tahmini?mekan_id=1").status_code == 400 and c.get("/api/doluluk-tahmini").status_code == 400
    assert client(AYSE).get(f"/api/doluluk-tahmini?mekan_id=1&tur=Yetişkin&zaman={gun}").status_code == 302


YAKLASAN_OYUN = """SELECT e.EtkinlikID, m.MekanAdi, k.KategoriAd, e.OrganizatorID, e.EtkinlikAd FROM Etkinlikler e
    JOIN Mekanlar m ON m.MekanID=e.MekanID JOIN EtkinlikKategorileri k ON k.KategoriID=e.KategoriID
    WHERE k.KategoriAd IN (N'Tiyatro', N'Müzikal') AND e.Durum='AKTIF' AND e.BaslangicTarihi > SYSDATETIME()"""


def tahmini_olan(r):
    return main.tahmin.salon_ozeti(r[1], "Müzikal" if r[2] == "Müzikal" else "Yetişkin") is not None


def test_upcoming_plays_are_listed_with_estimates(client, sql):
    """Tahmin sayfası: bilinen salondaki yaklaşan oyunlar riskli olandan başlayarak, organizatöre yalnızca kendisininkiler."""
    oyunlar = sql(YAKLASAN_OYUN)
    assert any(tahmini_olan(r) for r in oyunlar) and not all(tahmini_olan(r) for r in oyunlar)
    for kisi in (ADMIN, ORG2, ORG3):
        benim = [r for r in oyunlar if kisi == ADMIN or r[3] == kisi]
        beklenen = {r[4] for r in benim if tahmini_olan(r)}
        text = html.unescape(client(kisi).get("/yonetim/doluluk").text)
        assert set(re.findall(r'data-label="Etkinlik"><strong>(.*?)</strong>', text)) == beklenen
        kalan = sum(not tahmini_olan(r) for r in benim)
        assert (f"{kalan} oyun ve müzikal daha var" in text) == (kalan > 0)
        riskler = [0 if "az" in x else int(x[1:]) for x in re.findall(r'data-label="Boş kalma riski"><span[^>]*>(%[^,]*),', text)]
        assert len(riskler) == len(beklenen) and riskler == sorted(riskler, reverse=True)
    sinama = main.tahmin.model()["sinama"]["yeni_salon"]
    assert f"%{sinama['en_az_bos']} ile %{sinama['en_cok_bos']} arasında" in text


def test_manage_list_shows_estimates_only_for_plays(client, sql):
    c = client(ADMIN)
    text = html.unescape(c.get("/yonetim").text)
    oyunlar = {r[0]: tahmini_olan(r) for r in sql(YAKLASAN_OYUN)}
    satirlar = dict(re.findall(r"#(\d+) — (.*?)</tr>", text[text.index('id="manageRows"'):], re.S))
    assert len(satirlar) == sql("SELECT COUNT(*) FROM Etkinlikler")[0][0]
    for eid, satir in satirlar.items():
        assert ('class="row-estimate risk-' in satir, "Tahmin yok" in satir) == (
            oyunlar.get(int(eid)) is True, oyunlar.get(int(eid)) is False), eid
    yol = re.search(r'class="row-estimate risk-\w+" href="([^"]+)"', text).group(1)
    assert "Aylara göre ortalama doluluk" in c.get(yol).text


def test_estimate_box_in_forms(client, sql):
    """Kutu hem yeni etkinlikte hem düzenlemede var, müzikali de tanıyor; başlamış etkinlikte yok."""
    c = client(ADMIN)
    eid, mid = sql("SELECT TOP 1 EtkinlikID, MekanID FROM Etkinlikler WHERE Durum='AKTIF' AND BaslangicTarihi > SYSDATETIME() ORDER BY EtkinlikID DESC")[0]
    gecmis = sql("SELECT TOP 1 EtkinlikID FROM Etkinlikler WHERE BaslangicTarihi < SYSDATETIME() ORDER BY EtkinlikID")[0][0]
    for yol in ("/yonetim", f"/yonetim/etkinlik/{eid}"):
        text = c.get(yol).text
        esleme = re.search(r"kategoriTuru = (\{.*?\});", text).group(1)
        assert text.count('id="occupancyBox"') == 1 and json.loads(esleme) == main.KATEGORI_TURU
        for alan in re.findall(r'getElementById\("(\w+)"\)', text[text.index("kategoriTuru ="):text.index("let istek")]):
            assert f'id="{alan}"' in text, (yol, alan)
    assert f": {mid}, tur:" in text
    assert 'id="occupancyBox"' not in c.get(f"/yonetim/etkinlik/{gecmis}").text


def test_new_hall_can_sell_seats(client, sql):
    """Eklenen salonda koltuklu etkinlik açılıp plan çizilebilmeli."""
    mid = mekan_no(sql, "Gaziosmanpaşa Sahnesi")
    adet = sql("SELECT COUNT(*) FROM Koltuklar WHERE MekanID=?", mid)[0][0]
    bas = datetime.now() + timedelta(days=720)
    eid = db.create_event_with_sections("Salon Denemesi", 1, mid, 2, bas, bas + timedelta(hours=2), [
        {"bolum_adi": "Salon Numaralı", "koltuklu_mu": True, "birim_fiyat": 100, "toplam_kontenjan": adet}])
    text = client().get(f"/satin-al?etkinlik_id={eid}").text
    assert text.count('data-durum="BOS"') == adet
    db.update_event_status(eid, "IPTAL")


# ---------- Simülasyon verisi (TICKIT) ----------

SIM = "FROM SimulasyonEtkinlikleri s JOIN Etkinlikler e ON e.EtkinlikID=s.EtkinlikID"


def test_simulation_is_loaded_once_and_spread_over_cities(sql):
    adet, sehir, gecmis = sql(f"SELECT COUNT(*), COUNT(DISTINCT m.Sehir), SUM(IIF(e.BitisTarihi<SYSDATETIME(),1,0)) {SIM} JOIN Mekanlar m ON m.MekanID=e.MekanID")[0]
    assert adet > 200 and sehir == 20 and 0 < gecmis < adet / 2
    # Haftanın günü ve saati verideki gibi kalır.
    assert sql(f"SELECT COUNT(*) {SIM} WHERE DATEDIFF(DAY, s.KaynakTarih, e.BaslangicTarihi) % 7 <> 0 OR CAST(s.KaynakTarih AS TIME) <> CAST(e.BaslangicTarihi AS TIME)")[0][0] == 0
    assert sql(f"SELECT COUNT(*) FROM (SELECT e.MekanID, CAST(e.BaslangicTarihi AS DATE) g {SIM} GROUP BY e.MekanID, CAST(e.BaslangicTarihi AS DATE) HAVING COUNT(*)>1) x")[0][0] == 0
    assert sql("SELECT COUNT(*) FROM Bildirimler b JOIN SimulasyonEtkinlikleri s ON s.EtkinlikID=b.EtkinlikID")[0][0] == 0


def test_simulated_sales_are_consistent(sql):
    assert sql("SELECT COUNT(*) FROM Biletler b JOIN SimulasyonEtkinlikleri s ON s.EtkinlikID=b.EtkinlikID")[0][0] > 5000
    assert sql("""SELECT COUNT(*) FROM BiletBolumleri bb JOIN SimulasyonEtkinlikleri s ON s.EtkinlikID=bb.EtkinlikID
                  WHERE bb.ToplamKontenjan - bb.KalanKontenjan <> (SELECT COUNT(*) FROM Biletler b WHERE b.BolumID=bb.BolumID AND b.Durum='AKTIF')""")[0][0] == 0
    # Koltuk, biletin bölümündeki bloktan; koltuklu bölümde koltuksuz bilet yok.
    assert sql("""SELECT COUNT(*) FROM Biletler b JOIN SimulasyonEtkinlikleri s ON s.EtkinlikID=b.EtkinlikID JOIN Etkinlikler e ON e.EtkinlikID=b.EtkinlikID
                  JOIN BiletBolumleri bb ON bb.BolumID=b.BolumID LEFT JOIN Koltuklar k ON k.KoltukID=b.KoltukID
                  WHERE bb.KoltukluMu <> IIF(k.KoltukID IS NULL,0,1) OR k.MekanID<>e.MekanID OR bb.BolumAdi NOT LIKE k.BlokAd+' %'""")[0][0] == 0
    assert sql("""SELECT COUNT(*) FROM Biletler b JOIN SimulasyonEtkinlikleri s ON s.EtkinlikID=b.EtkinlikID LEFT JOIN Odemeler o ON o.BiletID=b.BiletID
                  WHERE o.OdemeID IS NULL OR o.Tutar<>b.SatisFiyati OR (b.Durum='IPTAL' AND o.OdemeDurumu<>'IADE_EDILDI') OR b.SatisTarihi>SYSDATETIME()""")[0][0] == 0
    # Kontenjan mekana sığar, koltuklu bölüm bloğun tamamıdır.
    assert sql("""SELECT COUNT(*) FROM (SELECT e.EtkinlikID, MAX(m.Kapasite) k, SUM(bb.ToplamKontenjan) t FROM SimulasyonEtkinlikleri s JOIN Etkinlikler e ON e.EtkinlikID=s.EtkinlikID
                  JOIN Mekanlar m ON m.MekanID=e.MekanID JOIN BiletBolumleri bb ON bb.EtkinlikID=e.EtkinlikID GROUP BY e.EtkinlikID) x WHERE t>k""")[0][0] == 0
    assert sql("""SELECT COUNT(*) FROM SimulasyonEtkinlikleri s JOIN Etkinlikler e ON e.EtkinlikID=s.EtkinlikID JOIN BiletBolumleri bb ON bb.EtkinlikID=e.EtkinlikID WHERE bb.KoltukluMu=1
                  AND bb.ToplamKontenjan<>(SELECT COUNT(*) FROM Koltuklar k WHERE k.MekanID=e.MekanID AND bb.BolumAdi LIKE k.BlokAd+' %')""")[0][0] == 0


def test_simulated_accounts_cannot_log_in_and_stay_out_of_lists(client, sql):
    c = client()
    c.post("/giris", eposta="sim-001@example.com", sifre="giris-yok")
    assert c.user_id() is None and db.authenticate_user("sim-org-001@example.com", "") is None
    assert not [u for u in db.get_users() if u["Eposta"].endswith("@example.com") and u["Eposta"].startswith("sim-")]
    assert f"{db.get_simulation_user_count()} simülasyon hesabı" in client(ADMIN).get("/yonetim/kullanicilar").text


def test_simulated_event_says_so(client, sql):
    eid = sql(f"SELECT TOP 1 e.EtkinlikID {SIM} WHERE e.BaslangicTarihi > SYSDATETIME() ORDER BY e.EtkinlikID")[0][0]
    assert "Simülasyon etkinliği" in client().get(f"/etkinlik/{eid}").text and "c_sampledb" in client().get(f"/etkinlik/{eid}").text
    assert "Simülasyon etkinliği" not in client().get("/etkinlik/1").text
    assert client().get(f"/satin-al?etkinlik_id={eid}").status_code == 200


def test_cover_keeps_our_own_events_first(client):
    kapak = client().get("/").text.split('id="heroSlides"')[1].split("</section>")[0]
    benim = {e["EtkinlikAd"] for e in db.get_events() if not e["SimulasyonMu"]}
    adlar = re.findall(r'class="hero-title">([^<]+)<', kapak)
    assert len(adlar) == 5 and all(html.unescape(a) in benim for a in adlar)


def test_admin_ticket_list_is_limited_and_searchable(client, sql):
    c = client(ADMIN)
    text = c.get("/biletlerim").text
    toplam = sql("SELECT COUNT(*) FROM Biletler")[0][0]
    assert text.count("ticket-row") <= 101 and f"Toplam {toplam} bilet var" in text
    kod, eid, ad = sql(f"SELECT TOP 1 b.BiletKodu, e.EtkinlikID, e.EtkinlikAd {SIM} JOIN Biletler b ON b.EtkinlikID=e.EtkinlikID ORDER BY b.BiletID")[0]
    bulunan, ozet = db.search_tickets(str(kod))
    assert [str(b["BiletKodu"]).lower() for b in bulunan] == [str(kod).lower()] and ozet["Toplam"] == 1
    assert db.search_tickets("%")[1]["Toplam"] == 0      # joker karakter gibi davranmaz
    assert "bilet bulundu" in c.get("/biletlerim", query_string={"ara": ad}).text
    assert len(db.get_sample_tickets("AKTIF", 3)) == 3 and all(not t["BasladiMi"] for t in db.get_sample_tickets("AKTIF", 3))


# ---------- Etkinlik fotoğrafları (Wikimedia Commons) ----------

ARSIV = main.APP_DIR / "static" / "events" / "arsiv"


def test_every_simulated_event_has_its_own_photo(sql):
    satirlar = sql(f"SELECT e.EtkinlikAd, e.GorselDosya {SIM}")
    dosyalar = [d for _, d in satirlar]
    assert None not in dosyalar and len(set(dosyalar)) == len(dosyalar)
    for ad, dosya in satirlar:
        for yol, boyut in ((ARSIV / dosya.removeprefix("arsiv/"), (1200, 750)), (ARSIV / "kucuk" / dosya.removeprefix("arsiv/"), (640, 400))):
            with Image.open(yol) as img:
                assert img.format == "JPEG" and img.size == boyut, ad
    # Kullanılmayan dosya projede durmaz.
    kullanilan = {r[0].removeprefix("arsiv/") for r in sql("SELECT GorselDosya FROM FotografKaynaklari")}
    assert {p.name for p in ARSIV.glob("*.jpg")} == kullanilan == {p.name for p in (ARSIV / "kucuk").glob("*.jpg")}


def test_elazig_venues_and_events(client, sql):
    """Betik iki kez çalıştı: salonlar ve etkinlikler birer tane, koltuk sayısı bölüm kontenjanıyla aynı."""
    salonlar = sql("""SELECT m.MekanAdi, m.Kapasite, COUNT(k.KoltukID), COUNT(DISTINCT CONCAT(k.BlokAd, '|', k.SiraNo, '|', k.PlanSutun))
                      FROM Mekanlar m JOIN Koltuklar k ON k.MekanID=m.MekanID WHERE m.Sehir=N'Elazığ'
                      GROUP BY m.MekanAdi, m.Kapasite ORDER BY m.MekanAdi""")
    assert [tuple(s) for s in salonlar] == [("Harput Sahnesi", 210, 210, 210), ("Hazar Konser Salonu", 436, 156, 156)]
    etkinlikler = sql("""SELECT e.EtkinlikID, e.EtkinlikAd, e.SatisTipi, e.GorselDosya, m.Kapasite,
                                (SELECT SUM(ToplamKontenjan) FROM BiletBolumleri b WHERE b.EtkinlikID=e.EtkinlikID)
                         FROM Etkinlikler e JOIN Mekanlar m ON m.MekanID=e.MekanID WHERE m.Sehir=N'Elazığ'""")
    assert len(etkinlikler) == 5 and {e[2] for e in etkinlikler} == {"NUMARALI", "KARMA", "KONTENJAN"}
    assert not sql("""SELECT b.BolumID FROM BiletBolumleri b JOIN Etkinlikler e ON e.EtkinlikID=b.EtkinlikID JOIN Mekanlar m ON m.MekanID=e.MekanID
                      WHERE m.Sehir=N'Elazığ' AND b.KoltukluMu=1 AND b.ToplamKontenjan <>
                            (SELECT COUNT(*) FROM Koltuklar k WHERE k.MekanID=m.MekanID AND b.BolumAdi LIKE k.BlokAd + N' %')""")
    web, liste = client(), html.unescape(client().get("/").text)
    for eid, ad, _, dosya, kapasite, kontenjan in etkinlikler:
        assert kontenjan <= kapasite and f"/etkinlik/{eid}" in liste, ad
        with Image.open(ARSIV / dosya.removeprefix("arsiv/")) as img:
            assert img.size == (1200, 750), ad
        detay = html.unescape(web.get(f"/etkinlik/{eid}").text)
        assert ad in detay and f"events/{dosya}" in detay and "commons.wikimedia.org" in detay, ad
    assert sql("SELECT COUNT(*) FROM FotografKaynaklari f JOIN Etkinlikler e ON e.GorselDosya=f.GorselDosya JOIN Mekanlar m ON m.MekanID=e.MekanID WHERE m.Sehir=N'Elazığ'")[0][0] == 5


def test_photo_credits_are_complete_and_shown(client, sql):
    kayit = sql("SELECT Yazar, Lisans, LisansUrl, KaynakUrl FROM FotografKaynaklari")
    for yazar, lisans, url, kaynak in kayit:
        assert yazar.strip() and kaynak.startswith("https://commons.wikimedia.org/"), kaynak
        assert re.match(r"(?i)cc0|kamu malı|cc by(-sa)? \d", lisans), lisans
        assert (url or "").startswith("https://") or not lisans.upper().startswith("CC BY"), kaynak
    eid, yazar, kaynak = sql("SELECT TOP 1 e.EtkinlikID, f.Yazar, f.KaynakUrl FROM Etkinlikler e JOIN FotografKaynaklari f ON f.GorselDosya=e.GorselDosya ORDER BY e.EtkinlikID DESC")[0]
    detay = html.unescape(client().get(f"/etkinlik/{eid}").text)
    assert yazar in detay and kaynak in detay and "events/arsiv/" in detay
    liste = html.unescape(client().get("/fotograflar").text)
    assert liste.count(">Wikimedia Commons</a>") == len(kayit) and yazar in liste
    assert "/fotograflar" in client().get("/").text
    assert "photo-credit" not in client().get("/etkinlik/1").text


def test_archive_photo_is_never_deleted(client, sql):
    eid, dosya = sql(f"SELECT TOP 1 e.EtkinlikID, e.GorselDosya {SIM} WHERE e.Durum='AKTIF' AND e.BaslangicTarihi > DATEADD(DAY,30,SYSDATETIME()) ORDER BY e.EtkinlikID")[0]
    yol = ARSIV / dosya.removeprefix("arsiv/")
    main._delete_photo(dosya)
    assert yol.is_file() and (ARSIV / "kucuk" / yol.name).is_file()
    assert f"events/{dosya}" in client().get(f"/etkinlik/{eid}").text
    assert f"events/arsiv/kucuk/{yol.name}" in client().get("/").text


def test_photo_script_keeps_uploaded_photo(sql):
    eid, dosya = sql(f"SELECT TOP 1 e.EtkinlikID, e.GorselDosya {SIM} ORDER BY e.EtkinlikID DESC")[0]
    betik = (main.APP_DIR.parent / "sql" / "14_fotograflar.sql").read_text(encoding="utf-8")
    guncelle = betik[betik.index("UPDATE e SET GorselDosya"):betik.index("COMMIT TRANSACTION")]
    hazirlik = f"CREATE TABLE #Esleme (KaynakNo INT, EtkinlikAd NVARCHAR(50), GorselDosya NVARCHAR(100)); INSERT INTO #Esleme SELECT KaynakNo, NULL, N'{dosya}' FROM SimulasyonEtkinlikleri WHERE EtkinlikID={eid};"
    try:
        for once, sonra in (("yuklenen.jpg", "yuklenen.jpg"), ("arsiv/eski.jpg", dosya), (None, dosya)):
            sql("UPDATE Etkinlikler SET GorselDosya=? WHERE EtkinlikID=?", once, eid)
            sql(hazirlik + guncelle)
            assert sql("SELECT GorselDosya FROM Etkinlikler WHERE EtkinlikID=?", eid)[0][0] == sonra
    finally:
        sql("UPDATE Etkinlikler SET GorselDosya=? WHERE EtkinlikID=?", dosya, eid)
