from __future__ import annotations

import calendar
import csv
import hashlib
import io
import os
import secrets
import sys
import time
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import pyodbc
import qrcode
import qrcode.image.svg
from PIL import Image, ImageOps
from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from markupsafe import Markup

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent
for _path in (str(PROJECT_ROOT), str(APP_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import db
import tahmin

app = Flask(
    __name__,
    template_folder=str(APP_DIR / "templates"),
    static_folder=str(APP_DIR / "static"),
)


def _load_secret_key() -> str:
    """Anahtar ortam değişkeninden, yoksa ilk açılışta üretilen yerel dosyadan okunur."""

    env_key = os.getenv("FLASK_SECRET_KEY")
    if env_key:
        return env_key
    key_file = PROJECT_ROOT / ".secret_key"
    try:
        if key_file.exists():
            saved = key_file.read_text(encoding="utf-8").strip()
            if saved:
                return saved
        key = secrets.token_hex(32)
        key_file.write_text(key, encoding="utf-8")
        return key
    except OSError:
        return secrets.token_hex(32)


def _env_flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


# Okul sunumu için tek tıkla hesap geçişi ve hazır test kartları. Kapatmak için DEMO_MODE=0.
DEMO_MODE = _env_flag("DEMO_MODE", "1")

# Doluysa siteye yalnızca ?anahtar=... içeren paylaşım linkiyle girilebilir.
ACCESS_KEY = os.getenv("ACCESS_KEY", "").strip()

app.secret_key = _load_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=_env_flag("COOKIE_SECURE", "0"),
    MAX_CONTENT_LENGTH=1024 * 1024,
)
app.json.ensure_ascii = False

# Organizatörlerin yüklediği etkinlik fotoğrafları.
UPLOAD_DIR = APP_DIR / "static" / "uploads" / "events"
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MIN_PHOTO_WIDTH = 600
MAX_PHOTO_PIXELS = 40_000_000

AGE_LABELS = {0: "Her yaşa uygun", 7: "7 yaş ve üzeri", 13: "13 yaş ve üzeri", 16: "16 yaş ve üzeri", 18: "18 yaş ve üzeri"}
DOOR_CHOICES = (30, 45, 60, 90, 120)

TR_DAYS = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
TR_MONTHS = {
    1: "Ocak",
    2: "Şubat",
    3: "Mart",
    4: "Nisan",
    5: "Mayıs",
    6: "Haziran",
    7: "Temmuz",
    8: "Ağustos",
    9: "Eylül",
    10: "Ekim",
    11: "Kasım",
    12: "Aralık",
}

PAYMENT_LABELS = {
    "KREDI_KARTI": "Kredi Kartı",
    "BANKA_KARTI": "Banka Kartı",
    "HAVALE": "Havale / EFT",
}

ROLE_LABELS = {
    "ADMIN": "Sistem Yöneticisi",
    "ORGANIZATOR": "Organizatör",
    "MUSTERI": "Müşteri",
}


def _access_mark() -> str:
    return hashlib.sha256(ACCESS_KEY.encode("utf-8")).hexdigest()


@app.before_request
def require_share_link():
    if not ACCESS_KEY or session.get("access") == _access_mark():
        return None
    sent = request.args.get("anahtar", "")
    if request.method == "GET" and secrets.compare_digest(sent.encode(), ACCESS_KEY.encode()):
        session["access"] = _access_mark()
        # Anahtar adres çubuğunda ve yönlendirme kayıtlarında kalmasın.
        args = {k: v for k, v in request.args.items() if k != "anahtar"}
        return redirect(request.path + (f"?{urlencode(args)}" if args else ""))
    return Response(
        "<!DOCTYPE html><html lang='tr'><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width'><title>Özel site</title>"
        "<body style='font-family:sans-serif;text-align:center;padding:20vh 1rem'>"
        "<h1>Bu site özeldir</h1><p>Girmek için size gönderilen paylaşım linkini kullanın.</p></body></html>",
        status=403,
        mimetype="text/html",
    )


def _clear_session() -> None:
    """Oturumu sıfırlar, paylaşım linki iznini korur."""

    access = session.get("access")
    session.clear()
    if access:
        session["access"] = access


@app.before_request
def load_logged_in_user() -> None:
    g.current_user = None
    db.current_actor.set(None)
    if request.endpoint == "static":
        return
    user_id = session.get("user_id")
    if user_id is not None:
        g.current_user = db.get_user_by_id(int(user_id))
        if g.current_user is None:
            session.pop("user_id", None)
        else:
            db.current_actor.set(int(user_id))


def csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.before_request
def verify_csrf():
    if request.method != "POST":
        return None
    if request.endpoint == "edit_event_view" and _can_manage_events():
        # Form okunmadan önce ayarlanmalı: yalnızca fotoğraf yüklenen sayfada sınır yükselir.
        request.max_content_length = MAX_PHOTO_BYTES + 256 * 1024
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    expected = session.get("csrf_token") or ""
    if expected and secrets.compare_digest(sent.encode(), expected.encode()):
        return None
    if _wants_json():
        return jsonify({"ok": False, "hata": "Oturum doğrulanamadı. Sayfayı yenileyip tekrar deneyin."}), 400
    flash("Form süresi doldu. Lütfen işlemi tekrar deneyin.", "danger")
    return redirect(url_for("index"))


@app.after_request
def add_security_headers(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if ACCESS_KEY:
        response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
    if request.endpoint != "static":
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def _error_page(code: int, title: str, message: str):
    # Bilinçli olarak base.html kullanmaz: veritabanı kapalıyken de açılabilmelidir.
    if _wants_json() or request.path.startswith("/api/"):
        return jsonify({"ok": False, "hata": message}), code
    return render_template("error.html", code=code, title=title, message=message), code


@app.errorhandler(404)
def handle_not_found(_exc):
    return _error_page(404, "Sayfa bulunamadı", "Aradığınız sayfa taşınmış veya hiç var olmamış olabilir.")


@app.errorhandler(405)
def handle_bad_method(_exc):
    return _error_page(405, "Geçersiz istek", "Bu adres doğrudan açılamaz. Ana sayfadan devam edebilirsiniz.")


@app.errorhandler(413)
def handle_too_large(_exc):
    return _error_page(413, "Dosya çok büyük", "Fotoğraf en fazla 5 MB olabilir. Geri dönüp daha küçük bir dosya seçin.")


@app.errorhandler(pyodbc.Error)
def handle_database_down(exc):
    app.logger.error("Veritabanı hatası: %s", exc)
    return _error_page(
        503, "Veritabanına ulaşılamıyor", "SQL Server şu anda yanıt vermiyor. Lütfen biraz sonra tekrar deneyin."
    )


@app.errorhandler(500)
def handle_server_error(_exc):
    return _error_page(500, "Beklenmeyen bir hata oluştu", "Hata kaydedildi. Lütfen tekrar deneyin.")


def _wants_json() -> bool:
    return request.headers.get("X-Requested-With") == "fetch"


def _safe_path(target: str | None) -> str | None:
    """Adres bu siteye aitse yolunu döndürür, değilse None."""

    if not target:
        return None
    parts = urlsplit(target)
    path = parts.path
    if parts.netloc and parts.netloc != request.host:
        return None
    if not path.startswith("/") or path.startswith("//") or "\\" in path:
        return None
    return path + (f"?{parts.query}" if parts.query else "")


def _safe_next(default: str) -> str:
    return _safe_path(request.form.get("next")) or _safe_path(request.referrer) or default


def _login_redirect():
    # Giriş yapınca kaldığı sayfaya dönebilsin.
    return redirect(url_for("login_view", next=request.full_path.rstrip("?") if request.method == "GET" else None))


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.current_user is None:
            flash("Bu işlem için lütfen giriş yapın.", "danger")
            return _login_redirect()
        return view(*args, **kwargs)

    return wrapper


def staff_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not _can_manage_events():
            flash("Bu işlem için Organizatör veya Yönetici hesabıyla giriş yapmalısınız.", "danger")
            return _login_redirect() if g.current_user is None else redirect(url_for("index"))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not _is_admin():
            flash("Bu sayfayı yalnızca Yönetici hesabı kullanabilir.", "danger")
            return _login_redirect() if g.current_user is None else redirect(url_for("index"))
        return view(*args, **kwargs)

    return wrapper


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=None)


def _current_user_id() -> int:
    return int(g.current_user["KullaniciID"])


def _is_admin() -> bool:
    return bool(g.current_user and g.current_user.get("RolAdi") == "ADMIN")


def _can_manage_events() -> bool:
    return bool(g.current_user and g.current_user.get("RolAdi") in ("ADMIN", "ORGANIZATOR"))


def _can_edit_event(etkinlik_id: int | None) -> bool:
    """Yönetici her etkinliği, organizatör yalnızca kendi etkinliğini yönetir."""

    if _is_admin():
        return True
    if not _can_manage_events() or etkinlik_id is None:
        return False
    return db.get_event_owner_id(etkinlik_id) == _current_user_id()


@app.context_processor
def inject_global_context() -> dict[str, Any]:
    user = getattr(g, "current_user", None)
    context: dict[str, Any] = {
        "current_user": user,
        "is_admin": _is_admin() if user else False,
        "is_staff": _can_manage_events() if user else False,
        "demo_mode": DEMO_MODE,
        "csrf_token": csrf_token,
        "role_labels": ROLE_LABELS,
        "nav_events": [],
        "favorite_ids": set(),
        "favorite_count": 0,
        "unread_count": 0,
    }
    if request.endpoint is None:
        return context
    try:
        context["nav_events"] = db.get_events(only_active=True, limit=6)
        if user:
            context["favorite_ids"] = db.get_favorite_ids(int(user["KullaniciID"]))
            context["favorite_count"] = len(context["favorite_ids"])
            context["unread_count"] = db.get_unread_count(int(user["KullaniciID"]))
    except pyodbc.Error as exc:
        # Hata sayfası da bu bağlamı kullanır; veritabanı kapalıyken açılabilmeli.
        app.logger.error("Menü verileri okunamadı: %s", exc)
    return context


@app.template_filter("tr_money")
def tr_money_filter(value: Any) -> str:
    try:
        amount = float(value or 0.0)
    except (TypeError, ValueError):
        amount = 0.0
    formatted = f"{amount:,.2f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


@app.template_filter("tr_date")
def tr_date_filter(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, datetime):
        month_name = TR_MONTHS.get(value.month, str(value.month))
        return f"{value.day} {month_name} {value.year} • {value.strftime('%H:%M')}"
    return str(value)


@app.template_global("ikon")
def ikon(ad: str) -> Markup:
    """static/ikonlar.svg içindeki simgeyi basar. Rengi ve boyu yazıdan alır, ekran okuyucu atlar."""
    kaynak = url_for("static", filename="ikonlar.svg")
    return Markup('<svg class="ikon" aria-hidden="true"><use href="{}#{}"/></svg>').format(kaynak, ad)


@app.template_filter("row_letter")
def row_letter_filter(sira: Any) -> str:
    """Sıra numarasını harfe çevirir: 1 → A, 26 → Z, 27 → AA. Sayı olmayan sıra adı aynen kalır."""
    metin = str(sira)
    if not metin.isdecimal() or int(metin) < 1:
        return metin
    n, harf = int(metin), ""
    while n:
        n, kalan = divmod(n - 1, 26)
        harf = chr(65 + kalan) + harf
    return harf


@app.template_filter("age_label")
def age_label_filter(value: Any) -> str:
    return AGE_LABELS.get(value, f"{value} yaş ve üzeri")


@app.template_global("event_duration")
def event_duration(baslangic: datetime, bitis: datetime) -> str:
    """Örn: '2 saat 45 dakika', '3 gün'."""
    dakika = int((bitis - baslangic).total_seconds() // 60)
    gun, saat, dakika = dakika // 1440, dakika % 1440 // 60, dakika % 60
    parcalar = [(gun, "gün"), (saat, "saat"), (dakika, "dakika")]
    return " ".join(f"{n} {ad}" for n, ad in parcalar if n) or "1 dakikadan kısa"


@app.template_global("door_time")
def door_time(event: dict[str, Any]) -> str | None:
    if event.get("KapiOnceDakika") is None:
        return None
    return (event["BaslangicTarihi"] - timedelta(minutes=event["KapiOnceDakika"])).strftime("%H:%M")


@app.template_filter("tr_datetime_short")
def tr_datetime_short_filter(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    return str(value)


SALE_TYPE_LABELS = {
    "KARMA": "Karışık",
    "NUMARALI": "Oturmalı",
    "KONTENJAN": "Ayakta",
}
STATUS_LABELS = {
    "AKTIF": "Aktif",
    "IPTAL": "İptal edildi",
    "BITTI": "Sona erdi",
    "TAMAMLANDI": "Ödendi",
    "IADE_EDILDI": "İade edildi",
}


@app.template_filter("sale_label")
def sale_label_filter(value: Any) -> str:
    return SALE_TYPE_LABELS.get(str(value), str(value))


@app.template_filter("sale_hint")
def sale_hint_filter(value: Any) -> str:
    return {
        "KARMA": "Bazı bölümlerde koltuk seçilir, bazı bölümler ayaktadır.",
        "NUMARALI": "Bütün biletler numaralı koltuk içindir.",
        "KONTENJAN": "Bütün bölümler ayaktadır, koltuk seçilmez.",
    }.get(str(value), "")


@app.template_filter("status_label")
def status_label_filter(value: Any) -> str:
    return STATUS_LABELS.get(str(value), str(value)) if value else "-"


@app.template_filter("payment_label")
def payment_label_filter(value: Any) -> str:
    if not value:
        return "-"
    return PAYMENT_LABELS.get(str(value), str(value))


EVENT_BG_BY_ID: dict[int, str] = {
    1: "ev_1_senfonik.jpg",
    2: "ev_2_tiyatro.jpg",
    3: "ev_3_festival.jpg",
    4: "ev_4_standup.jpg",
    5: "ev_5_teknoloji.jpg",
    6: "ev_6_acikhava.jpg",
    7: "ev_7_bale.jpg",
    8: "ev_8_rock.jpg",
    9: "ev_9_espor.jpg",
    10: "ev_10_caz.jpg",
    12: "ev_6_acikhava.jpg",
}

# Birden çok fotoğraf varsa etkinlik numarasına göre dağıtılır, listelerde aynı görsel art arda gelmez.
EVENT_BG_BY_CATEGORY: dict[str, tuple[str, ...]] = {
    "Konser": ("ev_11_ayakta.jpg", "ev_10_caz.jpg", "ev_9_espor.jpg"),
    "Tiyatro": ("ev_2_tiyatro.jpg", "ev_4_standup.jpg"),
    "Müzikal": ("ev_7_bale.jpg", "ev_4_standup.jpg", "ev_2_tiyatro.jpg"),
    "Festival": ("ev_3_festival.jpg",),
    "Stand-Up": ("ev_4_standup.jpg",),
    "Teknoloji Zirvesi": ("ev_5_teknoloji.jpg",),
    "Klasik Müzik ve Opera": ("ev_7_bale.jpg", "ev_2_tiyatro.jpg"),
    "E-Spor Turnuvası": ("ev_9_espor.jpg",),
}


@app.template_global("event_bg_image")
def event_bg_image(event: dict[str, Any]) -> str:
    yuklenen = event.get("GorselDosya")
    # "arsiv/..." projeyle gelen serbest lisanslı fotoğraflardır, diğerleri organizatörün yükledikleri.
    if yuklenen and yuklenen.startswith("arsiv/") and (APP_DIR / "static" / "events" / yuklenen).is_file():
        return f"events/{yuklenen}"
    if yuklenen and (UPLOAD_DIR / yuklenen).is_file():
        return f"uploads/events/{yuklenen}"
    eid = int(event.get("EtkinlikID") or 0)
    if eid in EVENT_BG_BY_ID and (APP_DIR / "static" / "events" / EVENT_BG_BY_ID[eid]).exists():
        return f"events/{EVENT_BG_BY_ID[eid]}"

    title_low = str(event.get("EtkinlikAd") or "").lower()
    keyword_map = (
        ("gece konseri", "ev_11_ayakta.jpg"),
        ("akustik", "ev_10_caz.jpg"),
        ("caz", "ev_10_caz.jpg"),
        ("rock", "ev_8_rock.jpg"),
        ("senfoni", "ev_1_senfonik.jpg"),
        ("bale", "ev_7_bale.jpg"),
        ("kuğu", "ev_7_bale.jpg"),
        ("valorant", "ev_9_espor.jpg"),
        ("e-spor", "ev_9_espor.jpg"),
        ("stand-up", "ev_4_standup.jpg"),
        ("yapay zeka", "ev_5_teknoloji.jpg"),
        ("tiyatro", "ev_2_tiyatro.jpg"),
        ("festival", "ev_3_festival.jpg"),
    )
    cat = str(event.get("KategoriAd") or "")
    for kw, fname in keyword_map:
        # Sahne eserinde ad yanıltır: "Rock 'n' Roll" bir tiyatro oyunudur.
        if cat not in ("Tiyatro", "Müzikal") and kw in title_low and (APP_DIR / "static" / "events" / fname).exists():
            return f"events/{fname}"

    secenekler = EVENT_BG_BY_CATEGORY.get(cat, ("ev_6_acikhava.jpg",))
    cat_file = secenekler[eid % len(secenekler)]
    if (APP_DIR / "static" / "events" / cat_file).exists():
        return f"events/{cat_file}"

    events_dir = APP_DIR / "static" / "events"
    if events_dir.exists():
        any_img = next(events_dir.glob("*.jpg"), None)
        if any_img is not None:
            return f"events/{any_img.name}"
    return "logo.svg"


@app.template_global("event_thumb")
def event_thumb(event: dict[str, Any]) -> str:
    """Kart ve listeler için 640 piksellik küçük kopya. Yoksa büyük görsel kullanılır."""
    klasor, _, ad = event_bg_image(event).rpartition("/")
    kok = UPLOAD_DIR if klasor.startswith("uploads") else APP_DIR / "static" / klasor
    if klasor and (kok / "kucuk" / ad).is_file():
        return f"{klasor}/kucuk/{ad}"
    return f"{klasor}/{ad}" if klasor else ad


def _viewer_id() -> int | None:
    return _current_user_id() if g.current_user else None


def _group_seats_by_row(seats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    row_order: list[str] = []
    for seat in seats:
        sira_key = str(seat.get("SiraNo", "1"))
        if sira_key not in grouped:
            grouped[sira_key] = []
            row_order.append(sira_key)
        grouped[sira_key].append(seat)
    return [{"sira_no": sira, "koltuklar": grouped[sira]} for sira in row_order]


def _place_seats(rows: list[dict[str, Any]]) -> int:
    """Koltuklara plandaki sütunlarını (X, yarım koltuk biriminde) yazar, planın toplam sütun sayısını döndürür."""

    widest = max((len(row["koltuklar"]) for row in rows), default=0)
    for row in rows:
        indent = widest - len(row["koltuklar"])  # planı olmayan blokta sıra ortalanır
        for i, seat in enumerate(row["koltuklar"]):
            seat["X"] = seat["PlanSutun"] or indent + 2 * i + 1
        row["koltuklar"].sort(key=lambda seat: seat["X"])
    return max((seat["X"] + 1 for row in rows for seat in row["koltuklar"]), default=0)


def _date_options(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tarih filtresinin seçenekleri. İçinde etkinlik olmayan aralık hiç gösterilmez."""

    bugun = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    cumartesi = bugun + timedelta(days=5 - bugun.weekday()) if bugun.weekday() < 5 else bugun
    pazartesi = bugun + timedelta(days=7 - bugun.weekday())
    araliklar = [
        ("Bu hafta sonu", cumartesi, pazartesi),
        ("Önümüzdeki 30 gün", bugun, bugun + timedelta(days=31)),
    ]
    tarihler = [e["BaslangicTarihi"] for e in events if e["BaslangicTarihi"] >= bugun]
    for yil, ay in sorted({(t.year, t.month) for t in tarihler}):
        araliklar.append((f"{TR_MONTHS[ay]} {yil}", datetime(yil, ay, 1), datetime(yil + ay // 12, ay % 12 + 1, 1)))
    secenekler = []
    for ad, bas, bit in araliklar:
        adet = sum(bas <= t < bit for t in tarihler)
        if adet:
            secenekler.append({"ad": ad, "deger": f"{bas:%Y-%m-%d}_{bit:%Y-%m-%d}", "adet": adet})
    return secenekler


def _recommend_events(satistakiler: list[dict[str, Any]], puanlar: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """Giriş yapan kullanıcıya, takip ettiği organizatörlere ve sevdiği kategorilere göre en çok 4 etkinlik önerir."""

    if not g.current_user:
        return []
    uid = _current_user_id()
    biletler = db.get_tickets(uid)
    favoriler = db.get_favorite_events(uid)
    takip = {o["OrganizatorID"] for o in db.get_followed_organizers(uid)}
    bilinen = {b["EtkinlikID"] for b in biletler if b["Durum"] == "AKTIF"} | {f["EtkinlikID"] for f in favoriler}
    kategoriler = {e["EtkinlikID"]: e["KategoriAd"] for e in db.get_events(only_active=False)}
    ilgi = Counter(kategoriler.get(eid) for eid in bilinen)

    oneriler = []
    for e in satistakiler:
        if e["EtkinlikID"] in bilinen:
            continue
        if e["OrganizatorID"] in takip:
            puan, neden = 100, f"{e['OrganizatorAdSoyad']} takibinizde"
        elif ilgi[e["KategoriAd"]]:
            puan, neden = 10 * ilgi[e["KategoriAd"]], f"{e['KategoriAd']} sevdiğiniz için"
        else:
            continue
        ozet = puanlar.get(e["EtkinlikID"])
        oneriler.append((puan + float(ozet["OrtalamaPuan"] if ozet else 0), neden, e))
    oneriler.sort(key=lambda o: -o[0])
    return [{"etkinlik": e, "neden": neden} for _, neden, e in oneriler[:4]]


@app.route("/", methods=["GET"])
def index():
    # Satış özeti yalnızca yönetim rollerine gösterilir.
    stats = db.get_dashboard_stats() if _can_manage_events() else None
    events = db.get_events(only_active=False)

    def satista(e: dict[str, Any]) -> bool:
        return e["Durum"] == "AKTIF" and int(e.get("KalanKontenjan") or 0) > 0

    # Önce bilet alınabilenler, sonra tükenenler, en sonda biten ve iptal edilenler (kendi içinde tarih sırası).
    events.sort(key=lambda e: 0 if satista(e) else 1 if e["Durum"] == "AKTIF" else 2)
    featured_events = [e for e in events if satista(e) and e["BaslangicTarihi"] > datetime.now()]
    featured_events = sorted(featured_events, key=lambda e: e["SimulasyonMu"])[:5]  # kapakta önce kendi etkinliklerimiz

    categories = sorted({str(e.get("KategoriAd")) for e in events if e.get("KategoriAd")})
    cities = sorted({str(e.get("Sehir")) for e in events if e.get("Sehir")})

    status_counts = {
        "all": len(events),
        "satista": sum(
            1 for e in events if e.get("Durum") == "AKTIF" and int(e.get("KalanKontenjan") or 0) > 0
        ),
        "tukendi": sum(
            1 for e in events if e.get("Durum") == "AKTIF" and int(e.get("KalanKontenjan") or 0) <= 0
        ),
        "bitti": sum(1 for e in events if e.get("Durum") == "BITTI"),
        "iptal": sum(1 for e in events if e.get("Durum") == "IPTAL"),
    }

    ratings_by_event = db.get_event_rating_summaries()

    return render_template(
        "index.html",
        recommended=_recommend_events([e for e in events if satista(e) and e["BaslangicTarihi"] > datetime.now()], ratings_by_event),
        date_options=_date_options(events),
        stats=stats,
        events=events,
        featured_events=featured_events,
        categories=categories,
        cities=cities,
        status_counts=status_counts,
        ratings_by_event=ratings_by_event,
    )


def _parse_order(form) -> list[tuple[int, int | None]]:
    """Sipariş formunu (bölüm, koltuk) listesine çevirir. Koltuksuz biletlerde koltuk None olur.

    Salon planı "koltuklar=1:8,2:20" ve "adet_3=2" gönderir. Tek bölümlük kısa biçim de
    (bolum_id ile koltuk_id, koltuk_ids veya adet) geçerlidir.
    """
    if "koltuklar" in form:
        secimler: list[tuple[int, int | None]] = []
        for parca in filter(None, form["koltuklar"].split(",")):
            bolum, koltuk = parca.split(":")
            secimler.append((int(bolum), int(koltuk)))
        for alan, deger in form.items():
            if alan.startswith("adet_") and deger.strip():
                secimler += [(int(alan[5:]), None)] * _ticket_quantity(deger, en_az=0)
        return secimler
    bolum_id = int(form.get("bolum_id", ""))
    koltuklar = form.get("koltuk_ids", "").strip() or form.get("koltuk_id", "").strip()
    if koltuklar:
        return [(bolum_id, int(x)) for x in koltuklar.split(",") if x.strip()]
    return [(bolum_id, None)] * _ticket_quantity(form.get("adet", "").strip() or "1")


def _ticket_quantity(raw: str, en_az: int = 1) -> int:
    adet = int(raw)
    if not en_az <= adet <= db.MAX_TICKETS_PER_ORDER:
        raise db.DatabaseRuleError(f"Bilet adedi {en_az}–{db.MAX_TICKETS_PER_ORDER} arasında olmalıdır.")
    return adet


def _hall_order(section: dict[str, Any]) -> tuple[int, float]:
    """Plandaki sıra: sahne önü en üstte, balkon ve açık alanlar en altta, aradakiler pahalıdan ucuza."""
    ad = section["BolumAdi"].lower()
    yer = 0 if ad.startswith("sahne önü") else 2 if ad.startswith(("balkon", "çim", "avlu")) else 1
    return yer, -float(section["BirimFiyat"])


@app.route("/satin-al", methods=["GET", "POST"])
def buy_ticket_view():
    if request.method == "POST":
        if g.current_user is None:
            flash("Bilet satın almak için lütfen giriş yapın.", "danger")
            return redirect(url_for("login_view", next=_safe_path(request.referrer)))
        raw_etkinlik_id = request.form.get("etkinlik_id", "").strip()
        raw_kullanici_id = request.form.get("kullanici_id", "").strip()
        odeme_yontemi = request.form.get("odeme_yontemi", "KREDI_KARTI").strip() or "KREDI_KARTI"
        kampanya_kodu = request.form.get("kampanya_kodu", "").strip().upper() or None

        try:
            etkinlik_id = int(raw_etkinlik_id)
            # Yalnızca yönetici başka bir müşteri adına bilet alabilir.
            kullanici_id = int(raw_kullanici_id) if _is_admin() else _current_user_id()

            secimler = _parse_order(request.form)
        except ValueError:
            flash("Form alanlarında geçersiz sayısal değer gönderildi.", "danger")
            return redirect(url_for("buy_ticket_view"))
        except db.DatabaseRuleError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("buy_ticket_view", etkinlik_id=etkinlik_id))

        try:
            created_list = db.buy_tickets_batch(
                etkinlik_id=etkinlik_id,
                kullanici_id=kullanici_id,
                secimler=secimler,
                odeme_yontemi=odeme_yontemi,
                kampanya_kodu=kampanya_kodu,
            )
            return redirect(
                url_for("order_done_view", bilet=",".join(str(t["BiletID"]) for t in created_list))
            )
        except db.DatabaseRuleError as exc:
            flash(f"İşlem tamamlanamadı: {exc}", "danger")
            return redirect(
                url_for(
                    "buy_ticket_view",
                    etkinlik_id=etkinlik_id,
                    adet=",".join(f"{b}:{n}" for b, n in Counter(b for b, k in secimler if k is None).items()) or None,
                    kullanici_id=kullanici_id,
                    kod=kampanya_kodu or "",
                )
            )

    if _is_admin():
        customers = db.get_users(only_customers=True)
    else:
        customers = [g.current_user] if g.current_user else []
    events = db.get_events(only_active=True)

    requested_event_id = request.args.get("etkinlik_id", type=int)
    requested_kullanici_id = request.args.get("kullanici_id", type=int)

    event_ids = [e["EtkinlikID"] for e in events]
    if requested_event_id in event_ids:
        selected_event_id = requested_event_id
    else:
        available_ev = next((e for e in events if int(e.get("KalanKontenjan") or 0) > 0), None)
        selected_event_id = available_ev["EtkinlikID"] if available_ev else (event_ids[0] if event_ids else 0)

    selected_event = next(
        (e for e in events if e["EtkinlikID"] == selected_event_id),
        None,
    )

    sections = sorted(db.get_event_sections(selected_event_id), key=_hall_order) if selected_event_id else []
    seats = db.get_section_seat_map(selected_event_id, None, _viewer_id()) if selected_event_id else []
    for section in sections:
        section["siralar"] = _group_seats_by_row([s for s in seats if s["BolumID"] == section["BolumID"]])
        section["sutun"] = _place_seats(section["siralar"])

    customer_ids = [c["KullaniciID"] for c in customers]
    logged_user = getattr(g, "current_user", None)
    if requested_kullanici_id in customer_ids:
        selected_kullanici_id = requested_kullanici_id
    elif logged_user and logged_user.get("KullaniciID") in customer_ids:
        selected_kullanici_id = int(logged_user["KullaniciID"])
    else:
        selected_kullanici_id = customer_ids[0] if customer_ids else 0

    prefill_kod = request.args.get("kod", "").strip().upper()
    valid_campaigns = db.get_campaigns(only_valid=True, etkinlik_id=selected_event_id) if selected_event_id else []

    return render_template(
        "buy.html",
        customers=customers,
        events=events,
        selected_event_id=selected_event_id,
        selected_event=selected_event,
        sections=sections,
        selected_kullanici_id=selected_kullanici_id,
        max_adet=db.MAX_TICKETS_PER_ORDER,
        prefill_kod=prefill_kod,
        valid_campaigns=valid_campaigns,
    )


@app.route("/satin-al/tamam", methods=["GET"])
@login_required
def order_done_view():
    istenen = {int(x) for x in request.args.get("bilet", "").split(",") if x.isdecimal()}
    sahip = None if _is_admin() else _current_user_id()
    biletler = [t for t in db.get_tickets(sahip) if t["BiletID"] in istenen and t["Durum"] == "AKTIF"]
    if not biletler:
        return redirect(url_for("my_tickets"))
    biletler.reverse()
    indirimler = db.get_ticket_campaign_map()
    return render_template(
        "order_done.html",
        biletler=biletler,
        toplam=sum(float(t["SatisFiyati"]) for t in biletler),
        indirim=sum(float(indirimler[t["BiletID"]]["IndirimTutari"]) for t in biletler if t["BiletID"] in indirimler),
        baskasi_adina=biletler[0]["KullaniciID"] != _current_user_id(),
    )


@app.route("/api/koltuk/tut", methods=["POST"])
@app.route("/api/koltuk/birak", methods=["POST"])
def seat_hold_action():
    if g.current_user is None:
        return jsonify({"ok": False, "hata": "Oturumunuz kapanmış. Lütfen yeniden giriş yapın."}), 401
    koltuk_id = request.form.get("koltuk_id", type=int)
    if request.path.endswith("/birak"):
        db.release_seats(_current_user_id(), koltuk_id)
        return jsonify({"ok": True})
    etkinlik_id = request.form.get("etkinlik_id", type=int)
    bolum_id = request.form.get("bolum_id", type=int)
    if None in (etkinlik_id, bolum_id, koltuk_id):
        return jsonify({"ok": False, "hata": "Koltuk bilgisi eksik."}), 400
    try:
        kalan = db.hold_seat(etkinlik_id, bolum_id, koltuk_id, _current_user_id())
    except db.DatabaseRuleError as exc:
        return jsonify({"ok": False, "hata": str(exc)}), 409
    return jsonify({"ok": True, "kalan_saniye": kalan})


@app.route("/etkinlik/<int:etkinlik_id>", methods=["GET"])
def event_detail_view(etkinlik_id: int):
    event = db.get_event_detail(etkinlik_id)
    if event is None:
        flash("Aradığınız etkinlik bulunamadı.", "danger")
        return redirect(url_for("index"))

    sections = db.get_event_sections(etkinlik_id)
    all_events = db.get_events(only_active=True)
    # Önce aynı kategori, onun içinde aynı şehir; gerisi tarih sırasıyla.
    similar_events = sorted(
        (e for e in all_events if int(e["EtkinlikID"]) != etkinlik_id),
        key=lambda e: (e["KategoriAd"] != event["KategoriAd"], e["Sehir"] != event["Sehir"]),
    )[:3]
    review_data = db.get_event_reviews(etkinlik_id)
    event_campaigns = db.get_campaigns(only_valid=True, etkinlik_id=etkinlik_id)

    return render_template(
        "event_detail.html",
        event=event,
        sections=sections,
        similar_events=similar_events,
        review_data=review_data,
        event_campaigns=event_campaigns,
        satista=event["Durum"] == "AKTIF" and event["BaslangicTarihi"] > datetime.now(),
        bekleme=db.get_waitlist_status(etkinlik_id, _current_user_id() if g.current_user else None),
        takipci=db.get_follower_count(event["OrganizatorID"]),
        takipte=bool(g.current_user)
        and event["OrganizatorID"] in {o["OrganizatorID"] for o in db.get_followed_organizers(_current_user_id())},
    )


def _utc_stamp(value: datetime) -> str:
    # Türkiye saati yıl boyunca UTC+3'tür.
    return (value - timedelta(hours=3)).strftime("%Y%m%dT%H%M%SZ")


@app.template_global("google_calendar_url")
def google_calendar_url(event: dict[str, Any]) -> str:
    return "https://calendar.google.com/calendar/render?" + urlencode(
        {
            "action": "TEMPLATE",
            "text": event["EtkinlikAd"],
            "dates": f"{_utc_stamp(event['BaslangicTarihi'])}/{_utc_stamp(event['BitisTarihi'])}",
            "location": f"{event['MekanAdi']}, {event['Adres']}, {event['Sehir']}",
        }
    )


@app.route("/etkinlik/<int:etkinlik_id>/takvim.ics", methods=["GET"])
def event_calendar_file(etkinlik_id: int):
    """Telefon ve bilgisayar takvimlerinin açabildiği etkinlik dosyası (RFC 5545)."""

    event = db.get_event_detail(etkinlik_id)
    if event is None:
        abort(404)

    def metin(deger: str) -> str:
        for eski, yeni in (("\\", "\\\\"), (";", "\\;"), (",", "\\,"), ("\r", ""), ("\n", "\\n")):
            deger = deger.replace(eski, yeni)
        return deger

    kapi = door_time(event)
    satirlar = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//BiletVerse//TR",
        "BEGIN:VEVENT",
        f"UID:etkinlik-{etkinlik_id}@biletverse",
        f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",
        f"DTSTART:{_utc_stamp(event['BaslangicTarihi'])}",
        f"DTEND:{_utc_stamp(event['BitisTarihi'])}",
        f"SUMMARY:{metin(event['EtkinlikAd'])}",
        f"LOCATION:{metin(', '.join((event['MekanAdi'], event['Adres'], event['Sehir'])))}",
        f"DESCRIPTION:{metin(f'Kapı açılışı {kapi}. ' if kapi else '')}Bilet QR kodunuz BiletVerse hesabınızdadır.",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    # Standart, bir satırın 75 baytı geçmemesini ister; uzun satır boşlukla başlayan yeni satırda sürer.
    parcalar = []
    for satir in satirlar:
        parca = ""
        for harf in satir:
            if len((parca + harf).encode("utf-8")) > 74:
                parcalar.append(parca)
                parca = " "
            parca += harf
        parcalar.append(parca)
    return Response(
        "\r\n".join(parcalar) + "\r\n",
        mimetype="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="etkinlik-{etkinlik_id}.ics"'},
    )


@app.route("/organizator/<int:organizator_id>/takip", methods=["POST"])
@login_required
def follow_action(organizator_id: int):
    try:
        if db.toggle_follow(_current_user_id(), organizator_id):
            flash("Takip ediyorsunuz. Yeni etkinlik açınca bildirim alacaksınız.", "success")
        else:
            flash("Takibi bıraktınız.", "success")
    except db.DatabaseRuleError as exc:
        flash(str(exc), "danger")
    return redirect(_safe_next(url_for("index")))


@app.route("/etkinlik/<int:etkinlik_id>/bekleme", methods=["POST"])
@login_required
def waitlist_action(etkinlik_id: int):
    if request.form.get("islem") == "ayril":
        if db.leave_waitlist(etkinlik_id, _current_user_id()):
            flash("Bekleme listesinden çıktınız.", "success")
    else:
        try:
            sira = db.join_waitlist(etkinlik_id, _current_user_id())
            flash(f"Bekleme listesine eklendiniz, sıranız: {sira}. Yer açılınca bildirim alacaksınız.", "success")
        except db.DatabaseRuleError as exc:
            flash(str(exc), "danger")
    return redirect(url_for("event_detail_view", etkinlik_id=etkinlik_id))


@app.route("/bildirimler", methods=["GET"])
@login_required
def notifications_view():
    return render_template("notifications.html", bildirimler=db.get_notifications(_current_user_id()))


@app.route("/bildirimler/oku", methods=["POST"])
@login_required
def notifications_read_action():
    db.mark_notifications_read(_current_user_id())
    return redirect(url_for("notifications_view"))


@app.route("/profil", methods=["GET", "POST"])
@login_required
def profile_view():
    if request.method == "POST":
        try:
            db.update_profile(
                _current_user_id(),
                request.form.get("ad_soyad", ""),
                request.form.get("eposta", ""),
                request.form.get("tel", ""),
            )
            flash("Bilgileriniz güncellendi.", "success")
        except db.DatabaseRuleError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("profile_view"))
    return render_template("profile.html", takip_edilenler=db.get_followed_organizers(_current_user_id()))


@app.route("/profil/sifre", methods=["POST"])
@login_required
def change_password_action():
    yeni = request.form.get("yeni_sifre", "")
    try:
        if yeni != request.form.get("yeni_sifre_tekrar", ""):
            raise db.DatabaseRuleError("Yeni şifreler birbiriyle aynı değil!")
        db.change_password(_current_user_id(), request.form.get("mevcut_sifre", ""), yeni)
        flash("Şifreniz değiştirildi.", "success")
    except db.DatabaseRuleError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("profile_view"))


@app.route("/etkinlik/<int:etkinlik_id>/yorum", methods=["POST"])
@login_required
def submit_event_review_action(etkinlik_id: int):
    yorum_metni = request.form.get("yorum_metni", "").strip()
    puan = request.form.get("puan", type=int)
    if puan is None:
        flash("Lütfen 1–5 arası yıldız puanı seçiniz.", "danger")
        return redirect(url_for("event_detail_view", etkinlik_id=etkinlik_id) + "#yorumlar")

    try:
        action = db.upsert_event_review(
            etkinlik_id=etkinlik_id,
            kullanici_id=_current_user_id(),
            puan=puan,
            yorum_metni=yorum_metni,
        )
        if action == "updated":
            flash(f"Değerlendirmeniz ({puan}/5 ★) güncellendi!", "success")
        else:
            flash(f"Yorumunuz ve puanınız ({puan}/5 ★) başarıyla kaydedildi!", "success")
    except db.DatabaseRuleError as exc:
        flash(f"Değerlendirme Kaydedilemedi: {exc}", "danger")

    return redirect(url_for("event_detail_view", etkinlik_id=etkinlik_id) + "#yorumlar")


@app.route("/etkinlik/<int:etkinlik_id>/yorum/<int:yorum_id>/sil", methods=["POST"])
@login_required
def delete_event_review_action(etkinlik_id: int, yorum_id: int):
    if not _is_admin() and db.get_review_owner_id(yorum_id) != _current_user_id():
        flash("Yalnızca kendi yorumunuzu silebilirsiniz.", "danger")
        return redirect(url_for("event_detail_view", etkinlik_id=etkinlik_id) + "#yorumlar")
    try:
        db.delete_event_review(yorum_id)
        flash("Yorum başarıyla silindi.", "success")
    except db.DatabaseRuleError as exc:
        flash(f"Yorum silinemedi: {exc}", "danger")
    return redirect(url_for("event_detail_view", etkinlik_id=etkinlik_id) + "#yorumlar")


@app.route("/fotograflar", methods=["GET"])
def photo_credits_view():
    return render_template("photo_credits.html", fotograflar=db.get_photo_credits())


@app.route("/mekanlar", methods=["GET"])
def venues_view():
    venues = db.get_venues_with_blocks()
    events = db.get_events(only_active=False)

    events_by_venue: dict[str, list[dict[str, Any]]] = {}
    for ev in events:
        m_ad = str(ev.get("MekanAdi") or "")
        events_by_venue.setdefault(m_ad, []).append(ev)

    venues.sort(key=lambda v: v["MekanAdi"] not in events_by_venue)  # etkinliği olan mekanlar önde

    cities = sorted({str(v.get("Sehir")) for v in venues if v.get("Sehir")})
    return render_template(
        "venues.html",
        venues=venues,
        events_by_venue=events_by_venue,
        cities=cities,
    )


@app.route("/api/etkinlik/<int:etkinlik_id>/bolumler", methods=["GET"])
def api_event_sections(etkinlik_id: int):
    event = db.get_event_detail(etkinlik_id)
    if event is None:
        return jsonify({"hata": "Etkinlik bulunamadı."}), 404

    sections = db.get_event_sections(etkinlik_id)
    return jsonify(
        {
            "etkinlik_id": etkinlik_id,
            "etkinlik": {
                "EtkinlikID": event["EtkinlikID"],
                "EtkinlikAd": event["EtkinlikAd"],
                "KategoriAd": event["KategoriAd"],
                "MekanAdi": event["MekanAdi"],
                "Sehir": event["Sehir"],
                "SatisTipi": event["SatisTipi"],
                "BaslangicTarihiText": tr_date_filter(event["BaslangicTarihi"]),
                "ToplamKontenjan": event["ToplamKontenjan"],
                "KalanKontenjan": event["KalanKontenjan"],
                "BgImageUrl": url_for("static", filename=event_bg_image(event)),
            },
            "bolumler": sections,
        }
    )


@app.route("/api/etkinlik/<int:etkinlik_id>/koltuklar", methods=["GET"])
def api_hall_state(etkinlik_id: int):
    """Salon planının canlı durumu: bütün koltuklar ve bölümlerde kalan biletler."""
    return jsonify(
        {
            "koltuklar": [
                {alan: s[alan] for alan in ("BolumID", "KoltukID", "Durum", "KalanSaniye")}
                for s in db.get_section_seat_map(etkinlik_id, None, _viewer_id())
            ],
            "bolumler": [
                {"BolumID": b["BolumID"], "KalanKontenjan": b["KalanKontenjan"]}
                for b in db.get_event_sections(etkinlik_id)
            ],
        }
    )


@app.route(
    "/api/etkinlik/<int:etkinlik_id>/bolum/<int:bolum_id>/koltuklar",
    methods=["GET"],
)
def api_section_seats(etkinlik_id: int, bolum_id: int):
    sections = db.get_event_sections(etkinlik_id)
    section = next((s for s in sections if s["BolumID"] == bolum_id), None)
    if section is None:
        return jsonify({"hata": "Bilet bölümü bulunamadı."}), 404

    seats = (
        db.get_section_seat_map(etkinlik_id, bolum_id, _viewer_id())
        if section.get("KoltukluMu")
        else []
    )
    return jsonify(
        {
            "etkinlik_id": etkinlik_id,
            "bolum_id": bolum_id,
            "koltuklu_mu": bool(section.get("KoltukluMu")),
            "bolum_adi": section["BolumAdi"],
            "siralar": _group_seats_by_row(seats),
        }
    )


@app.route("/api/bilet/<string:bilet_kodu>/qr.svg", methods=["GET"])
def ticket_qr_svg(bilet_kodu: str):
    try:
        bilet_kodu = str(uuid.UUID(bilet_kodu))
    except ValueError:
        abort(404)
    base_url = os.getenv("PUBLIC_BASE_URL") or request.host_url
    verify_url = base_url.rstrip("/") + url_for(
        "verify_ticket_view", kod=bilet_kodu, anahtar=ACCESS_KEY or None
    )
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(verify_url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return Response(
        buf.getvalue(),
        mimetype="image/svg+xml",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.route("/dogrula", methods=["GET"])
def verify_ticket_view():
    kod = request.args.get("kod", "").strip()
    ticket = db.get_ticket_by_code(kod) if kod else None
    can_check_in = bool(ticket) and (
        _is_admin() or (_can_manage_events() and int(ticket["OrganizatorID"]) == _current_user_id())
    )
    is_owner = bool(ticket and g.current_user and int(ticket["KullaniciID"]) == _current_user_id())

    # Hazır örnekler gerçek bilet kodu içerdiğinden yalnızca demo modunda ve yöneticiye gösterilir.
    sample_active: list[dict[str, Any]] = []
    sample_cancelled: list[dict[str, Any]] = []
    if DEMO_MODE and _is_admin():
        sample_active = db.get_sample_tickets("AKTIF", 3)
        sample_cancelled = db.get_sample_tickets("IPTAL", 2)

    return render_template(
        "verify.html",
        kod=kod,
        ticket=ticket,
        can_check_in=can_check_in,
        show_details=can_check_in or is_owner,
        sample_active=sample_active,
        sample_cancelled=sample_cancelled,
    )


@app.route("/dogrula/giris", methods=["POST"])
@staff_required
def check_in_action():
    kod = request.form.get("kod", "").strip()
    ticket = db.get_ticket_by_code(kod)
    if ticket is None:
        flash("Bilet bulunamadı.", "danger")
        return redirect(url_for("verify_ticket_view"))
    if not _can_edit_event(int(ticket["EtkinlikID"])):
        flash("Yalnızca kendi etkinliğinizin biletlerini onaylayabilirsiniz.", "danger")
        return redirect(url_for("verify_ticket_view", kod=kod))
    try:
        db.use_ticket(int(ticket["BiletID"]))
        flash(f"Bilet #{ticket['BiletID']} için giriş kaydedildi. Bu QR kod tekrar kullanılamaz.", "success")
    except db.DatabaseRuleError as exc:
        flash(f"Giriş onaylanamadı: {exc}", "danger")
    return redirect(url_for("verify_ticket_view", kod=kod))


@app.route("/biletlerim", methods=["GET"])
@login_required
def my_tickets():
    if _is_admin():
        customers = db.get_users(only_customers=True)
        requested = request.args.get("kullanici_id", type=int)
        valid_ids = {c["KullaniciID"] for c in customers}
        selected_kullanici_id = requested if requested in valid_ids else None
    else:
        customers = []
        selected_kullanici_id = _current_user_id()

    ara = request.args.get("ara", "").strip()[:60]
    if selected_kullanici_id is None:
        # Bütün müşteriler: yalnızca son biletler listelenir, sayılar tamamını anlatır.
        tickets, ozet = db.search_tickets(ara)
    else:
        tickets = db.get_tickets(selected_kullanici_id)
        aktifler = [float(t["SatisFiyati"] or 0) for t in tickets if t["Durum"] == "AKTIF"]
        ozet = {"Toplam": len(tickets), "Aktif": len(aktifler), "Iptal": len(tickets) - len(aktifler), "Tutar": sum(aktifler)}

    transfer_map = db.get_last_transfer_map()
    campaign_map = db.get_ticket_campaign_map()

    return render_template(
        "tickets.html",
        customers=customers,
        selected_kullanici_id=selected_kullanici_id,
        tickets=tickets,
        ozet=ozet,
        ara=ara,
        transfer_map=transfer_map,
        campaign_map=campaign_map,
    )


@app.route("/bilet/<int:bilet_id>/transfer", methods=["POST"])
@login_required
def transfer_ticket_action(bilet_id: int):
    return_kullanici_id = request.form.get("return_kullanici_id", type=int)
    transfer_notu = request.form.get("transfer_notu", "").strip()

    if not _is_admin() and db.get_ticket_owner_id(bilet_id) != _current_user_id():
        flash("Yalnızca kendi adınıza kayıtlı biletleri transfer edebilirsiniz.", "danger")
        return redirect(url_for("my_tickets"))

    alici = db.get_user_by_email(request.form.get("alici_eposta", ""))
    if alici is None:
        flash("Bu e-posta adresiyle kayıtlı bir kullanıcı bulunamadı.", "danger")
        return redirect(url_for("my_tickets", kullanici_id=return_kullanici_id))
    alici_id = int(alici["KullaniciID"])

    try:
        db.transfer_ticket(bilet_id, alici_id, transfer_notu)
        alici_ad = alici["AdSoyad"]
        flash(
            f"Bilet #{bilet_id} başarıyla {alici_ad} adına transfer edildi! "
            f"Güvenlik için yeni QR bilet kodu oluşturuldu ve eski kod geçersiz kılındı.",
            "success",
        )
    except db.DatabaseRuleError as exc:
        flash(f"Transfer işlemi tamamlanamadı: {exc}", "danger")

    if return_kullanici_id:
        return redirect(url_for("my_tickets", kullanici_id=return_kullanici_id))
    return redirect(url_for("my_tickets"))


@app.route("/kampanyalar", methods=["GET"])
def campaigns_view():
    campaigns = db.get_campaigns(only_valid=False)
    events = db.get_events(only_active=True)
    own_event_ids = {
        int(e["EtkinlikID"])
        for e in db.get_events(only_active=False)
        if g.current_user and e["OrganizatorID"] == _current_user_id()
    }
    if not _is_admin():
        events = [e for e in events if int(e["EtkinlikID"]) in own_event_ids]
    return render_template(
        "campaigns.html",
        varsayilan_bas=datetime.now().strftime("%Y-%m-%dT00:00"),
        varsayilan_bit=(datetime.now() + timedelta(days=40)).strftime("%Y-%m-%dT23:59"),
        own_event_ids=own_event_ids,
        campaigns=campaigns,
        events=events,
        can_manage=_can_manage_events(),
    )


@app.route("/kampanyalar/ekle", methods=["POST"])
@staff_required
def create_campaign_action():
    kod = request.form.get("kampanya_kodu", "").strip().upper()
    baslik = request.form.get("baslik", "").strip()
    aciklama = request.form.get("aciklama", "").strip()
    raw_etkinlik = request.form.get("etkinlik_id", "").strip()
    raw_bas = request.form.get("baslangic_tarihi", "").strip()
    raw_bit = request.form.get("bitis_tarihi", "").strip()

    try:
        indirim_yuzde = int(request.form.get("indirim_yuzde", "0"))
        kullanim_limiti = int(request.form.get("kullanim_limiti", "0"))
        etkinlik_id = int(raw_etkinlik) if raw_etkinlik else None
        baslangic_dt = _parse_datetime(raw_bas)
        bitis_dt = _parse_datetime(raw_bit)
    except ValueError:
        flash("İndirim oranı, limit veya tarih alanlarında geçersiz değer gönderildi.", "danger")
        return redirect(url_for("campaigns_view"))

    if not _can_edit_event(etkinlik_id):
        flash("Organizatörler yalnızca kendi etkinlikleri için kampanya oluşturabilir.", "danger")
        return redirect(url_for("campaigns_view"))

    try:
        db.create_campaign(
            kampanya_kodu=kod,
            baslik=baslik,
            aciklama=aciklama,
            indirim_yuzde=indirim_yuzde,
            etkinlik_id=etkinlik_id,
            baslangic_tarihi=baslangic_dt,
            bitis_tarihi=bitis_dt,
            kullanim_limiti=kullanim_limiti,
        )
        flash(f"'{kod}' (%{indirim_yuzde} indirim) kampanyası oluşturuldu!", "success")
    except db.DatabaseRuleError as exc:
        flash(f"Kampanya oluşturulamadı: {exc}", "danger")

    return redirect(url_for("campaigns_view"))


@app.route("/kampanyalar/<int:kampanya_id>/durum", methods=["POST"])
@staff_required
def toggle_campaign_action(kampanya_id: int):
    if not _can_edit_event(db.get_campaign_event_id(kampanya_id)):
        flash("Yalnızca kendi etkinliğinizin kampanyasını değiştirebilirsiniz.", "danger")
        return redirect(url_for("campaigns_view"))
    try:
        aktif = db.toggle_campaign(kampanya_id)
        durum_txt = "aktif" if aktif else "pasif"
        flash(f"Kampanya durumu '{durum_txt}' olarak güncellendi.", "success")
    except db.DatabaseRuleError as exc:
        flash(f"Durum güncellenemedi: {exc}", "danger")
    return redirect(url_for("campaigns_view"))


@app.route("/api/kampanya/dogrula", methods=["GET"])
def api_check_campaign():
    kod = request.args.get("kod", "").strip().upper()
    etkinlik_id = request.args.get("etkinlik_id", type=int) or 0
    adet = request.args.get("adet", type=int) or 1
    if not kod:
        return jsonify({"gecerli": False, "hata": "Lütfen bir indirim kodu girin."}), 400
    try:
        camp = db.check_campaign(kod, etkinlik_id, adet=max(1, adet))
        return jsonify(
            {
                "gecerli": True,
                "kod": camp["KampanyaKodu"],
                "baslik": camp["Baslik"],
                "indirim_yuzde": int(camp["IndirimYuzde"]),
                "kalan": int(camp["KalanKullanim"]),
            }
        )
    except db.DatabaseRuleError as exc:
        return jsonify({"gecerli": False, "hata": str(exc)}), 400


@app.route("/favori/<int:etkinlik_id>", methods=["POST"])
def toggle_favorite_action(etkinlik_id: int):
    logged_user = getattr(g, "current_user", None)
    wants_json = _wants_json()
    if not logged_user:
        if wants_json:
            return jsonify({"ok": False, "login_required": True, "login_url": url_for("login_view", next=_safe_path(request.referrer))}), 401
        flash("Etkinlikleri favorilerinize eklemek için lütfen giriş yapın.", "danger")
        return redirect(url_for("login_view"))

    uid = int(logged_user["KullaniciID"])
    try:
        added = db.toggle_favorite(uid, etkinlik_id)
        count = db.get_favorite_count(uid)
        if wants_json:
            return jsonify({"ok": True, "favori": added, "count": count})
        flash(
            "Etkinlik favorilerinize eklendi." if added else "Etkinlik favorilerinizden çıkarıldı.",
            "success",
        )
    except db.DatabaseRuleError as exc:
        if wants_json:
            return jsonify({"ok": False, "hata": str(exc)}), 400
        flash(f"Favori güncellenemedi: {exc}", "danger")

    next_url = _safe_next(url_for("index"))
    return redirect(next_url)


@app.route("/favorilerim", methods=["GET"])
def favorites_view():
    logged_user = getattr(g, "current_user", None)
    if not logged_user:
        flash("Favori etkinliklerinizi görmek için lütfen giriş yapın.", "danger")
        return _login_redirect()

    events = db.get_favorite_events(int(logged_user["KullaniciID"]))
    ratings_by_event = db.get_event_rating_summaries()
    return render_template(
        "favorites.html",
        events=events,
        ratings_by_event=ratings_by_event,
    )


@app.route("/takvim", methods=["GET"])
def calendar_view():
    events = db.get_events(only_active=False)

    events_by_ym: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for ev in events:
        dt = ev.get("BaslangicTarihi")
        if isinstance(dt, datetime):
            events_by_ym.setdefault((dt.year, dt.month), []).append(ev)

    req_year = request.args.get("yil", type=int)
    req_month = request.args.get("ay", type=int)

    if req_year and req_month and 2000 <= req_year <= 2100 and 1 <= req_month <= 12:
        year, month = req_year, req_month
    else:
        now = datetime.now()
        if (now.year, now.month) in events_by_ym:
            year, month = now.year, now.month
        else:
            first_active = next(
                (
                    e for e in events
                    if e.get("Durum") == "AKTIF" and isinstance(e.get("BaslangicTarihi"), datetime)
                ),
                None,
            )
            if first_active:
                dt0 = first_active["BaslangicTarihi"]
                year, month = dt0.year, dt0.month
            elif events_by_ym:
                year, month = sorted(events_by_ym.keys())[0]
            else:
                year, month = now.year, now.month

    month_events = events_by_ym.get((year, month), [])
    events_by_day: dict[int, list[dict[str, Any]]] = {}
    for ev in month_events:
        dt = ev.get("BaslangicTarihi")
        if isinstance(dt, datetime):
            events_by_day.setdefault(dt.day, []).append(ev)

    cal = calendar.Calendar(firstweekday=0)
    weeks: list[list[dict[str, Any]]] = []
    for week in cal.monthdayscalendar(year, month):
        week_cells: list[dict[str, Any]] = []
        for day_num in week:
            week_cells.append(
                {
                    "day": day_num,
                    "events": events_by_day.get(day_num, []) if day_num > 0 else [],
                }
            )
        weeks.append(week_cells)

    prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)

    populated_months = [
        {
            "year": y,
            "month": m,
            "label": f"{TR_MONTHS.get(m, str(m))} {y}",
            "count": len(evs),
        }
        for (y, m), evs in sorted(events_by_ym.items())
    ]

    return render_template(
        "calendar.html",
        year=year,
        month=month,
        month_name=TR_MONTHS.get(month, str(month)),
        weeks=weeks,
        month_events=month_events,
        prev_year=prev_year,
        prev_month=prev_month,
        next_year=next_year,
        next_month=next_month,
        populated_months=populated_months,
    )


@app.route("/iptal/<int:bilet_id>", methods=["POST"])
@login_required
def cancel_ticket_view(bilet_id: int):
    return_kullanici_id = request.form.get("kullanici_id", type=int)
    if not _is_admin() and db.get_ticket_owner_id(bilet_id) != _current_user_id():
        flash("Yalnızca kendi biletinizi iptal edebilirsiniz.", "danger")
        return redirect(url_for("my_tickets"))
    try:
        db.cancel_ticket(bilet_id)
        flash(
            f"Bilet #{bilet_id} iptal edildi, ücreti iade edildi. Yeriniz yeniden satışa açıldı.",
            "success",
        )
    except db.DatabaseRuleError as exc:
        flash(f"İptal İşlemi Engellendi: {exc}", "danger")

    if return_kullanici_id:
        return redirect(url_for("my_tickets", kullanici_id=return_kullanici_id))
    return redirect(url_for("my_tickets"))


@app.route("/rapor", methods=["GET"])
@staff_required
def report_view():
    # Organizatör yalnızca kendi etkinliklerini görür.
    sahip = None if _is_admin() else _current_user_id()
    aylik = request.args.get("donem") != "30g"
    rows = db.get_event_report(sahip)
    analytics = db.get_report_analytics(sahip)

    toplam_kontenjan = sum(int(r.get("ToplamKontenjan") or 0) for r in rows)
    kalan_kontenjan = sum(int(r.get("KalanKontenjan") or 0) for r in rows)
    satilan_bilet = sum(int(r.get("SatilanBiletAdedi") or 0) for r in rows)
    iptal_bilet = sum(int(r.get("IptalBiletAdedi") or 0) for r in rows)
    toplam_ciro = sum(float(r.get("ToplamCiro") or 0.0) for r in rows)
    max_ciro = max((float(r.get("ToplamCiro") or 0.0) for r in rows), default=0.0)
    genel_doluluk = (
        (satilan_bilet * 100.0 / toplam_kontenjan) if toplam_kontenjan > 0 else 0.0
    )
    satissiz_etkinlik = sum(
        1 for r in rows if int(r.get("SatilanBiletAdedi") or 0) == 0
    )

    totals = {
        "etkinlik_sayisi": len(rows),
        "toplam_kontenjan": toplam_kontenjan,
        "kalan_kontenjan": kalan_kontenjan,
        "satilan_bilet": satilan_bilet,
        "iptal_bilet": iptal_bilet,
        "toplam_ciro": toplam_ciro,
        "max_ciro": max_ciro,
        "genel_doluluk": round(genel_doluluk, 2),
        "satissiz_etkinlik": satissiz_etkinlik,
    }
    return render_template(
        "report.html",
        rows=rows,
        totals=totals,
        analytics=analytics,
        satis_grafigi=_sales_series(aylik, sahip),
        aylik=aylik,
    )


def _sales_series(aylik: bool, organizator_id: int | None) -> list[dict[str, Any]]:
    """Son 12 ayın veya son 30 günün satışını, satış olmayan dönemler 0 olacak şekilde döndürür."""

    bugun = date.today()
    if aylik:
        ay_no = bugun.year * 12 + bugun.month - 1
        donemler = [date(n // 12, n % 12 + 1, 1) for n in range(ay_no - 11, ay_no + 1)]
    else:
        donemler = [bugun - timedelta(days=n) for n in range(29, -1, -1)]
    satis = db.get_sales_by_date(datetime(*donemler[0].timetuple()[:3]), aylik, organizator_id)
    seri = []
    for d in donemler:
        kayit = satis.get(d, {})
        ay = TR_MONTHS[d.month]
        seri.append(
            {
                "kisa": ay[:3] if aylik else str(d.day),
                "etiket": f"{ay} {d.year}" if aylik else f"{d.day} {ay} {d.year}",
                "ciro": float(kayit.get("Ciro") or 0),
                "adet": int(kayit.get("Adet") or 0),
            }
        )
    return seri


def _csv_text(value: Any) -> str:
    """Excel'in =, +, -, @ ile başlayan metni formül olarak çalıştırmasını engeller."""

    text = str(value or "")
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@app.route("/rapor/csv", methods=["GET"])
@staff_required
def report_csv_download():
    rows = db.get_event_report(None if _is_admin() else _current_user_id())
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(
        [
            "EtkinlikID",
            "EtkinlikAd",
            "Kategori",
            "Mekan",
            "Sehir",
            "Organizator",
            "SatisTipi",
            "BaslangicTarihi",
            "Durum",
            "ToplamKontenjan",
            "KalanKontenjan",
            "SatilanBiletAdedi",
            "IptalBiletAdedi",
            "DolulukOraniYuzde",
            "ToplamCiroTL",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.get("EtkinlikID"),
                _csv_text(r.get("EtkinlikAd")),
                _csv_text(r.get("KategoriAd")),
                _csv_text(r.get("MekanAdi")),
                _csv_text(r.get("Sehir")),
                _csv_text(r.get("OrganizatorAdSoyad")),
                r.get("SatisTipi"),
                tr_datetime_short_filter(r.get("BaslangicTarihi")),
                r.get("Durum"),
                r.get("ToplamKontenjan"),
                r.get("KalanKontenjan"),
                r.get("SatilanBiletAdedi"),
                r.get("IptalBiletAdedi"),
                f"{float(r.get('DolulukOraniYuzde') or 0):.2f}".replace(".", ","),
                f"{float(r.get('ToplamCiro') or 0):.2f}".replace(".", ","),
            ]
        )

    filename = f"etkinlik_ciro_raporu_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _own_events() -> list[dict[str, Any]]:
    """Yöneticiye bütün etkinlikler, organizatöre yalnızca kendi etkinlikleri."""

    events = db.get_events(only_active=False)
    return events if _is_admin() else [e for e in events if e["OrganizatorID"] == _current_user_id()]


@app.route("/yonetim", methods=["GET"])
@staff_required
def manage_events_view():
    events = _own_events()
    categories = db.get_categories()
    venues = db.get_venues_with_blocks()
    organizers = db.get_organizers()

    sections_by_event = db.get_sections_by_event()

    return render_template(
        "manage.html",
        varsayilan_bas=(datetime.now() + timedelta(days=30)).strftime("%Y-%m-%dT20:30"),
        varsayilan_bit=(datetime.now() + timedelta(days=30)).strftime("%Y-%m-%dT23:15"),
        events=events,
        categories=categories,
        venues=venues,
        organizers=organizers,
        sections_by_event=sections_by_event,
        waitlist_counts=db.get_waitlist_counts(),
        tahminler={s["etkinlik"]["EtkinlikID"]: s for s in _upcoming_estimates(events)},
        tahmin_turleri=tahmin.TURLER,
        kategori_turu=KATEGORI_TURU,
        simdi=datetime.now(),
    )


def _save_photo(upload) -> str:
    """Yüklenen fotoğrafı doğrular, küçültür ve rastgele adla JPEG olarak kaydeder.

    Dosya olduğu gibi saklanmaz, baştan üretilir: resim gibi görünen başka dosyalar elenir,
    telefonun fotoğrafa yazdığı konum bilgisi de silinir.
    """
    data = upload.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise db.DatabaseRuleError("Fotoğraf en fazla 5 MB olabilir!")
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as kaynak:
            if kaynak.width * kaynak.height > MAX_PHOTO_PIXELS:
                raise db.DatabaseRuleError("Fotoğrafın çözünürlüğü çok yüksek. Lütfen küçültüp tekrar deneyin.")
            resim = ImageOps.exif_transpose(kaynak).convert("RGBA")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise db.DatabaseRuleError("Dosya okunamadı. JPG, PNG veya WebP biçiminde bir fotoğraf seçin.") from exc
    if resim.width < MIN_PHOTO_WIDTH:
        raise db.DatabaseRuleError(f"Fotoğraf en az {MIN_PHOTO_WIDTH} piksel genişliğinde olmalıdır!")
    zemin = Image.new("RGB", resim.size, "#181818")
    zemin.paste(resim, mask=resim.getchannel("A"))
    zemin.thumbnail((1600, 1600))
    (UPLOAD_DIR / "kucuk").mkdir(parents=True, exist_ok=True)
    ad = f"{uuid.uuid4().hex}.jpg"
    zemin.save(UPLOAD_DIR / ad, "JPEG", quality=82, optimize=True, progressive=True)
    zemin.thumbnail((640, 800))
    zemin.save(UPLOAD_DIR / "kucuk" / ad, "JPEG", quality=74, optimize=True, progressive=True)
    return ad


def _delete_photo(ad: str | None) -> None:
    if ad and not ad.startswith("arsiv/"):
        try:
            (UPLOAD_DIR / Path(ad).name).unlink(missing_ok=True)
            (UPLOAD_DIR / "kucuk" / Path(ad).name).unlink(missing_ok=True)
        except OSError as exc:
            app.logger.warning("Eski fotoğraf silinemedi: %s", exc)


def _optional_int(name: str) -> int | None:
    raw = request.form.get(name, "").strip()
    return int(raw) if raw else None


@app.route("/yonetim/etkinlik/<int:etkinlik_id>", methods=["GET", "POST"])
@staff_required
def edit_event_view(etkinlik_id: int):
    if not _can_edit_event(etkinlik_id):
        flash("Yalnızca kendi etkinliğinizi düzenleyebilirsiniz.", "danger")
        return redirect(url_for("manage_events_view"))
    hatali = False
    if request.method == "POST":
        yeni_gorsel = None
        kaydedildi = False
        try:
            foto = request.files.get("fotograf")
            if foto and foto.filename:
                yeni_gorsel = _save_photo(foto)
            eski_gorsel = db.update_event(
                etkinlik_id,
                request.form.get("etkinlik_ad", ""),
                int(request.form.get("kategori_id", "")),
                _parse_datetime(request.form.get("baslangic_tarihi", "")),
                _parse_datetime(request.form.get("bitis_tarihi", "")),
                {
                    "aciklama": request.form.get("aciklama"),
                    "sanatcilar": request.form.get("sanatcilar"),
                    "yas_siniri": _optional_int("yas_siniri"),
                    "kapi_once_dakika": _optional_int("kapi_once_dakika"),
                },
                gorsel=yeni_gorsel,
                gorseli_kaldir=request.form.get("fotografi_kaldir") == "1",
            )
            kaydedildi = True
            _delete_photo(eski_gorsel)
            flash("Etkinlik güncellendi.", "success")
            return redirect(url_for("edit_event_view", etkinlik_id=etkinlik_id))
        except db.DatabaseRuleError as exc:
            flash(str(exc), "danger")
        except ValueError:
            flash("Kategori, tarih, yaş veya kapı alanı geçersiz.", "danger")
        finally:
            if not kaydedildi:
                _delete_photo(yeni_gorsel)
        hatali = True

    event = db.get_event_for_edit(etkinlik_id)
    if event is None:
        abort(404)
    duzenlenebilir = event["Durum"] == "AKTIF" and event["BaslangicTarihi"] > datetime.now()
    if hatali:
        # Yazılanlar kaybolmasın: form, gönderilen değerlerle yeniden açılır.
        for alan, sutun in (("etkinlik_ad", "EtkinlikAd"), ("aciklama", "Aciklama"), ("sanatcilar", "Sanatcilar")):
            event[sutun] = request.form.get(alan, "")
        for alan, sutun, cevir in (
            ("kategori_id", "KategoriID", int),
            ("yas_siniri", "YasSiniri", int),
            ("kapi_once_dakika", "KapiOnceDakika", int),
            ("baslangic_tarihi", "BaslangicTarihi", _parse_datetime),
            ("bitis_tarihi", "BitisTarihi", _parse_datetime),
        ):
            try:
                event[sutun] = cevir(request.form.get(alan, ""))
            except ValueError:
                pass
    return (
        render_template(
            "event_edit.html",
            event=event,
            sections=db.get_event_sections(etkinlik_id),
            categories=db.get_categories(),
            duzenlenebilir=duzenlenebilir,
            yas_secenekleri=AGE_LABELS,
            kapi_secenekleri=DOOR_CHOICES,
            max_foto_bayt=MAX_PHOTO_BYTES,
            tahmin_turleri=tahmin.TURLER,
            kategori_turu=KATEGORI_TURU,
        ),
        400 if hatali else 200,
    )


@app.route("/yonetim/etkinlik/<int:etkinlik_id>/bolum/<int:bolum_id>", methods=["POST"])
@staff_required
def edit_section_action(etkinlik_id: int, bolum_id: int):
    if not _can_edit_event(etkinlik_id):
        flash("Yalnızca kendi etkinliğinizi düzenleyebilirsiniz.", "danger")
        return redirect(url_for("manage_events_view"))
    try:
        db.update_section(
            etkinlik_id,
            bolum_id,
            request.form.get("bolum_adi", ""),
            Decimal(request.form.get("birim_fiyat", "")),
            int(request.form.get("toplam_kontenjan", "")),
        )
        flash("Bölüm güncellendi. Satılmış biletlerin fiyatı değişmedi.", "success")
    except (ValueError, InvalidOperation):
        flash("Fiyat ve kontenjan sayı olmalıdır.", "danger")
    except db.DatabaseRuleError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("edit_event_view", etkinlik_id=etkinlik_id))


@app.route("/yonetim/mekanlar", methods=["GET", "POST"])
@admin_required
def admin_venues_view():
    if request.method == "POST":
        try:
            db.create_venue(
                request.form.get("mekan_adi", ""),
                request.form.get("sehir", ""),
                request.form.get("adres", ""),
                int(request.form.get("kapasite", "")),
            )
            flash("Mekan eklendi. Numaralı satış için koltuk bloğu da ekleyebilirsiniz.", "success")
        except ValueError:
            flash("Kapasite sayı olmalıdır.", "danger")
        except db.DatabaseRuleError as exc:
            flash(str(exc), "danger")
        return redirect(url_for("admin_venues_view"))
    return render_template("admin_venues.html", venues=db.get_venues_with_blocks())


@app.route("/yonetim/mekanlar/blok", methods=["POST"])
@admin_required
def add_seat_block_action():
    try:
        adet = db.add_seat_block(
            int(request.form.get("mekan_id", "")),
            request.form.get("blok_ad", ""),
            int(request.form.get("sira_sayisi", "")),
            int(request.form.get("koltuk_sayisi", "")),
        )
        flash(f"{adet} koltuk eklendi.", "success")
    except ValueError:
        flash("Sıra ve koltuk sayısı sayı olmalıdır.", "danger")
    except db.DatabaseRuleError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin_venues_view"))


@app.route("/yonetim/kullanicilar", methods=["GET"])
@admin_required
def admin_users_view():
    return render_template("admin_users.html", users=db.get_users(), simulasyon_sayisi=db.get_simulation_user_count())


@app.route("/yonetim/kullanicilar/<int:kullanici_id>/rol", methods=["POST"])
@admin_required
def change_role_action(kullanici_id: int):
    # Kendi rolünü düşüremediği için sistemde her zaman en az bir yönetici kalır.
    if kullanici_id == _current_user_id():
        flash("Kendi rolünüzü değiştiremezsiniz.", "danger")
        return redirect(url_for("admin_users_view"))
    try:
        db.change_user_role(kullanici_id, request.form.get("rol", ""))
        flash("Kullanıcının rolü güncellendi.", "success")
    except db.DatabaseRuleError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin_users_view"))


AUDIT_TABLES = {
    "Biletler": "Bilet",
    "Etkinlikler": "Etkinlik",
    "BiletBolumleri": "Bölüm",
    "Kullanicilar": "Kullanıcı",
}
AUDIT_ACTIONS = {
    "EKLENDI": "Eklendi",
    "AD": "Ad değişti",
    "KATEGORI": "Kategori değişti",
    "BASLANGIC": "Başlangıç tarihi değişti",
    "ACIKLAMA": "Açıklama değişti",
    "SANATCILAR": "Sanatçı bilgisi değişti",
    "YAS_SINIRI": "Yaş sınırı değişti",
    "KAPI": "Kapı açılışı değişti",
    "GORSEL": "Fotoğraf değişti",
    "BITIS": "Bitiş tarihi değişti",
    "DURUM": "Durum değişti",
    "FIYAT": "Fiyat değişti",
    "KONTENJAN": "Kontenjan değişti",
    "SATIS": "Satıldı",
    "INDIRIM": "Kupon indirimi",
    "TRANSFER": "Devredildi",
    "GIRIS": "Kapıda kullanıldı",
    "KAYIT": "Üye oldu",
    "EPOSTA": "E-posta değişti",
    "TELEFON": "Telefon değişti",
    "SIFRE": "Şifre değişti",
    "ROL": "Rol değişti",
}


@app.route("/yonetim/gecmis", methods=["GET"])
@admin_required
def audit_log_view():
    tablo = request.args.get("tablo", "")
    if tablo not in AUDIT_TABLES:
        tablo = ""
    sayfa = min(max(request.args.get("sayfa", 1, type=int), 1), 100000)
    kayitlar, toplam = db.get_audit_log(tablo, sayfa)
    return render_template(
        "audit_log.html",
        kayitlar=kayitlar,
        toplam=toplam,
        tablo=tablo,
        sayfa=sayfa,
        sayfa_sayisi=max(1, -(-toplam // db.AUDIT_PAGE_SIZE)),
        tablolar=AUDIT_TABLES,
        islemler=AUDIT_ACTIONS,
    )


RISK_SINIFI = {"Düşük": "low", "Orta": "mid", "Yüksek": "high"}
KATEGORI_TURU = {"Tiyatro": "Yetişkin", "Müzikal": "Müzikal"}  # modelin tanıdığı kategoriler ve varsayılan oyun türü


def _estimate(mekan: dict[str, Any], tur: str, zaman: datetime) -> tuple[dict[str, Any] | None, str]:
    """(tahmin, "") veya tahmin verilemiyorsa (None, nedeni)."""

    turler = tahmin.model()["salon"].get(mekan["MekanAdi"])
    if turler is None:
        return None, "Bu mekanın geçmiş kaydı yok, doluluk tahmini yapılamıyor."
    if zaman <= datetime.now():
        return None, "Tahmin için ileri bir tarih seçin."
    sonuc = tahmin.tahmin_et(mekan["MekanAdi"], tur, zaman)
    if sonuc is None:
        olan = " veya ".join(t.lower() for t in turler if tahmin.salon_ozeti(mekan["MekanAdi"], t))
        return None, f"Bu salonda {tur.lower()} oyunu için yeterli geçmiş yok. {olan.capitalize()} oyunu seçebilirsiniz."
    return {**sonuc, "sinif": RISK_SINIFI[sonuc["seviye"]]}, ""


def _upcoming_estimates(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Yaklaşan oyun ve müzikallerin tahmini; riskli olan önce, tahmini olmayan (sonuc=None) sonda."""

    satirlar = [
        {"etkinlik": e, "tur": tur, "sonuc": _estimate(e, tur, e["BaslangicTarihi"])[0]}
        for e in events
        if (tur := KATEGORI_TURU.get(e["KategoriAd"])) and e["Durum"] == "AKTIF" and e["BaslangicTarihi"] > datetime.now()
    ]
    return sorted(satirlar, key=lambda s: -s["sonuc"]["risk"] if s["sonuc"] else 1)


def _estimate_args(mekanlar: list[dict[str, Any]]) -> tuple[dict[str, Any], str, datetime]:
    """Adresteki salon, tür ve zamanı okur; hatalıysa ValueError."""

    mekan_id = int(request.args["mekan_id"])
    mekan = next((m for m in mekanlar if m["MekanID"] == mekan_id), None)
    tur = request.args.get("tur", "")
    if mekan is None or tur not in tahmin.TURLER:
        raise ValueError
    zaman = _parse_datetime(request.args.get("zaman", ""))
    if not 2000 <= zaman.year <= 2100:
        raise ValueError
    return mekan, tur, zaman


@app.route("/api/doluluk-tahmini", methods=["GET"])
@staff_required
def api_occupancy():
    try:
        mekan, tur, zaman = _estimate_args(db.get_venues_with_blocks())
    except (KeyError, ValueError):
        return jsonify({"hata": "Mekan, oyun türü veya tarih geçersiz."}), 400
    sonuc, neden = _estimate(mekan, tur, zaman)
    return jsonify(sonuc or {"neden": neden})


@app.route("/yonetim/doluluk", methods=["GET"])
@staff_required
def occupancy_view():
    mekanlar = [m for m in db.get_venues_with_blocks() if m["MekanAdi"] in tahmin.model()["salon"]]
    veri: dict[str, Any] = {
        "mekanlar": mekanlar,
        "turler": tahmin.TURLER,
        "model": tahmin.model(),
        "mekan": None,
        "tur": tahmin.TURLER[0],
        "zaman": (datetime.now() + timedelta(days=30)).replace(hour=20, minute=30, second=0, microsecond=0),
    }
    if "mekan_id" not in request.args:
        satirlar = _upcoming_estimates(_own_events())
        yaklasan = [s for s in satirlar if s["sonuc"]]
        return render_template("occupancy.html", **veri, yaklasan=yaklasan, tahminsiz=len(satirlar) - len(yaklasan))
    try:
        mekan, tur, zaman = _estimate_args(mekanlar)
    except ValueError:
        return render_template("occupancy.html", **veri, hata="Salon, oyun türü ve tarihi yeniden seçin."), 400
    veri.update(mekan=mekan, tur=tur, zaman=zaman)
    sonuc, hata = _estimate(mekan, tur, zaman)
    if sonuc is None:
        return render_template("occupancy.html", **veri, hata=hata)

    gecmis, aylar = db.get_hall_history(mekan["MekanID"], tur)
    saatler = db.get_hall_slots(mekan["MekanID"], tur)
    pazartesi = datetime.combine(zaman.date() - timedelta(days=zaman.weekday()), datetime.min.time())
    zamanlar = {pazartesi + timedelta(days=s["Gun"], minutes=s["Dakika"]) for s in saatler} | {zaman}
    secenekler = [
        {**_estimate(mekan, tur, z)[0], "zaman": z, "gun": TR_DAYS[z.weekday()]} for z in sorted(zamanlar) if z > datetime.now()
    ]
    uyari = ""
    if sum(a["Adet"] for a in aylar if a["Ay"] == zaman.month) < 10:
        uyari = f"{TR_MONTHS[zaman.month]} ayında bu salonun geçmiş kaydı çok az. Tahmin zayıf olabilir."
    elif not any(abs(s["Dakika"] - zaman.hour * 60 - zaman.minute) <= 90 for s in saatler):
        uyari = "Bu saatte geçmiş gösterim çok az. Tahmin zayıf olabilir."
    return render_template(
        "occupancy.html",
        **veri,
        sonuc=sonuc,
        gecmis=gecmis,
        aylar=[{**a, "ad": TR_MONTHS[a["Ay"]]} for a in aylar],
        secenekler=secenekler if len(secenekler) > 1 else [],
        uyari=uyari,
    )


@app.route("/yonetim/etkinlik-ekle", methods=["POST"])
@staff_required
def create_event_action():
    etkinlik_ad = request.form.get("etkinlik_ad", "").strip()
    raw_kategori_id = request.form.get("kategori_id", "").strip()
    raw_mekan_id = request.form.get("mekan_id", "").strip()
    raw_organizator_id = request.form.get("organizator_id", "").strip()
    raw_baslangic = request.form.get("baslangic_tarihi", "").strip()
    raw_bitis = request.form.get("bitis_tarihi", "").strip()

    bolum_adlari = request.form.getlist("bolum_adi[]")
    bolum_tipleri = request.form.getlist("koltuklu_mu[]")
    bolum_fiyatlari = request.form.getlist("birim_fiyat[]")
    bolum_kontenjanlari = request.form.getlist("toplam_kontenjan[]")

    try:
        kategori_id = int(raw_kategori_id)
        mekan_id = int(raw_mekan_id)
        organizator_id = int(raw_organizator_id) if _is_admin() else _current_user_id()

        baslangic_dt = _parse_datetime(raw_baslangic)
        bitis_dt = _parse_datetime(raw_bitis)

        sections: list[dict[str, Any]] = []
        for idx, b_adi in enumerate(bolum_adlari):
            b_adi_clean = b_adi.strip()
            if not b_adi_clean:
                continue
            tip_val = bolum_tipleri[idx] if idx < len(bolum_tipleri) else "0"
            fiyat_val = float(bolum_fiyatlari[idx]) if idx < len(bolum_fiyatlari) else 0.0
            kont_val = int(bolum_kontenjanlari[idx]) if idx < len(bolum_kontenjanlari) else 0
            sections.append(
                {
                    "bolum_adi": b_adi_clean,
                    "koltuklu_mu": tip_val == "1",
                    "birim_fiyat": fiyat_val,
                    "toplam_kontenjan": kont_val,
                }
            )
    except ValueError:
        flash("Tarih, fiyat veya kontenjan alanlarında geçersiz format gönderildi.", "danger")
        return redirect(url_for("manage_events_view"))

    try:
        yeni_id = db.create_event_with_sections(
            etkinlik_ad=etkinlik_ad,
            kategori_id=kategori_id,
            mekan_id=mekan_id,
            organizator_id=organizator_id,
            baslangic_tarihi=baslangic_dt,
            bitis_tarihi=bitis_dt,
            sections=sections,
        )
        flash(
            f"{etkinlik_ad} ve {len(sections)} bilet bölümü oluşturuldu. Şimdi açıklama ve fotoğraf ekleyebilirsiniz.",
            "success",
        )
        return redirect(url_for("edit_event_view", etkinlik_id=yeni_id))
    except db.DatabaseRuleError as exc:
        flash(f"Etkinlik Oluşturma Engellendi: {exc}", "danger")

    return redirect(url_for("manage_events_view"))


@app.route("/yonetim/bolum-ekle", methods=["POST"])
@staff_required
def add_section_action():
    try:
        etkinlik_id = int(request.form.get("etkinlik_id", "0"))
        bolum_adi = request.form.get("bolum_adi", "").strip()
        koltuklu_mu = request.form.get("koltuklu_mu", "0") == "1"
        birim_fiyat = float(request.form.get("birim_fiyat", "0"))
        toplam_kontenjan = int(request.form.get("toplam_kontenjan", "0"))
    except ValueError:
        flash("Bölüm fiyat veya kontenjan değerleri sayısal olmalıdır.", "danger")
        return redirect(url_for("manage_events_view"))

    if not _can_edit_event(etkinlik_id):
        flash("Yalnızca kendi etkinliğinize bölüm ekleyebilirsiniz.", "danger")
        return redirect(url_for("manage_events_view"))

    try:
        yeni_bolum_id = db.add_event_section(
            etkinlik_id=etkinlik_id,
            bolum_adi=bolum_adi,
            koltuklu_mu=koltuklu_mu,
            birim_fiyat=birim_fiyat,
            toplam_kontenjan=toplam_kontenjan,
        )
        flash(
            f"Etkinlik #{etkinlik_id} için '{bolum_adi}' bölümü (BolumID #{yeni_bolum_id}) eklendi ve satış tipi otomatik senkronize edildi!",
            "success",
        )
    except db.DatabaseRuleError as exc:
        flash(f"Bölüm Ekleme Engellendi: {exc}", "danger")

    return redirect(url_for("manage_events_view"))


@app.route("/yonetim/etkinlik-durum/<int:etkinlik_id>", methods=["POST"])
@staff_required
def update_event_status_action(etkinlik_id: int):
    yeni_durum = request.form.get("durum", "").strip().upper()
    if not _can_edit_event(etkinlik_id):
        flash("Yalnızca kendi etkinliğinizin durumunu değiştirebilirsiniz.", "danger")
        return redirect(url_for("manage_events_view"))
    try:
        iade = db.update_event_status(etkinlik_id, yeni_durum)
        iade_ek = f" {iade} aktif bilet iptal edilip iade edildi." if iade else ""
        flash(f"Etkinlik #{etkinlik_id} durumu '{status_label_filter(yeni_durum)}' olarak güncellendi.{iade_ek}", "success")
    except db.DatabaseRuleError as exc:
        flash(f"Durum Güncelleme Hatası: {exc}", "danger")

    return redirect(url_for("manage_events_view"))


LOGIN_MAX_FAILURES = 8
LOGIN_WINDOW_SECONDS = 300
_login_failures: dict[tuple[str, str], list[float]] = {}


def _login_blocked(key: tuple[str, str]) -> bool:
    now = time.monotonic()
    for old_key in list(_login_failures):
        recent = [t for t in _login_failures.get(old_key, []) if now - t < LOGIN_WINDOW_SECONDS]
        if recent:
            _login_failures[old_key] = recent
        else:
            _login_failures.pop(old_key, None)
    return len(_login_failures.get(key, [])) >= LOGIN_MAX_FAILURES


def _start_session(user_id: int) -> None:
    _clear_session()
    session["user_id"] = user_id


def _render_login(sekme: str = "giris", hata: str | None = None, status: int = 200):
    users = db.get_users(only_customers=False)[:8] if DEMO_MODE else []
    return (
        render_template(
            "login.html",
            users=users,
            sekme=sekme,
            hata=hata,
            form=request.form,
            next_path=_safe_path(request.values.get("next")) or "",
        ),
        status,
    )


@app.route("/giris", methods=["GET", "POST"])
def login_view():
    if request.method == "GET":
        if g.current_user and not DEMO_MODE:
            return redirect(url_for("profile_view"))
        return _render_login("kayit" if request.args.get("sekme") == "kayit" else "giris")

    eposta = request.form.get("eposta", "").strip()
    sifre = request.form.get("sifre", "")
    key = (request.remote_addr or "", eposta.lower())
    if _login_blocked(key):
        return _render_login(hata="Çok fazla hatalı deneme yapıldı. Lütfen 5 dakika sonra tekrar deneyin.", status=429)
    # Site internete açıkken herkesin bildiği örnek şifrelerle girilemez.
    sample = not DEMO_MODE and db.is_sample_password(sifre)
    user = None if sample else db.authenticate_user(eposta, sifre)
    if user is None:
        _login_failures.setdefault(key, []).append(time.monotonic())
        return _render_login(hata="E-posta adresi veya şifre hatalı.", status=401)

    _login_failures.pop(key, None)
    next_path = _safe_path(request.form.get("next"))
    _start_session(int(user["KullaniciID"]))
    flash(f"Hoş geldiniz, {user['AdSoyad']}!", "success")
    if next_path:
        return redirect(next_path)
    is_staff = user.get("RolAdi") in ("ADMIN", "ORGANIZATOR")
    return redirect(url_for("manage_events_view" if is_staff else "index"))


@app.route("/kayit", methods=["POST"])
def register_action():
    try:
        user = db.register_customer(
            ad_soyad=request.form.get("ad_soyad", ""),
            eposta=request.form.get("eposta", ""),
            tel=request.form.get("tel", ""),
            password=request.form.get("sifre", ""),
        )
    except db.DatabaseRuleError as exc:
        return _render_login("kayit", hata=str(exc), status=400)
    next_path = _safe_path(request.form.get("next"))
    _start_session(int(user["KullaniciID"]))
    flash(f"Hesabınız oluşturuldu. Hoş geldiniz, {user['AdSoyad']}!", "success")
    return redirect(next_path or url_for("index"))


@app.route("/demo-giris/<int:kullanici_id>", methods=["POST"])
def demo_switch_action(kullanici_id: int):
    if not DEMO_MODE:
        abort(404)
    user = db.get_user_by_id(kullanici_id)
    if user is None:
        flash("Seçilen demo kullanıcı bulunamadı.", "danger")
        return redirect(url_for("login_view"))

    _start_session(int(user["KullaniciID"]))
    rol_txt = ROLE_LABELS.get(user.get("RolAdi", ""), user.get("RolAdi", ""))
    flash(f"Hızlı Demo Geçişi: {user['AdSoyad']} ({rol_txt}) hesabına geçildi.", "success")
    return redirect(_safe_path(request.form.get("next")) or url_for("index"))


@app.route("/cikis", methods=["POST"])
def logout_action():
    _clear_session()
    flash("Oturum kapatıldı.", "success")
    return redirect(url_for("index"))


def proxy_options(trusted_proxy: str | None) -> dict[str, Any]:
    """Site bir ara sunucunun arkasındaysa ziyaretçinin adresi ve https bilgisi onun başlıklarından okunur."""

    if not trusted_proxy:
        return {}
    return {
        "trusted_proxy": trusted_proxy,
        "trusted_proxy_count": 1,
        "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto"},
    }


if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "127.0.0.1")
    port = int(os.getenv("PORT") or os.getenv("FLASK_PORT") or "5000")
    if _env_flag("FLASK_DEBUG", "0"):
        app.run(host=host, port=port, debug=True)
    else:
        from waitress import serve

        print(f"BiletVerse çalışıyor: http://{host}:{port}")
        serve(app, host=host, port=port, threads=8, **proxy_options(os.getenv("TRUSTED_PROXY")))
