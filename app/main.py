from __future__ import annotations

import calendar
import csv
import io
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import qrcode
import qrcode.image.svg
from flask import (
    Flask,
    Response,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent
for _path in (str(PROJECT_ROOT), str(APP_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import db

app = Flask(
    __name__,
    template_folder=str(APP_DIR / "templates"),
    static_folder=str(APP_DIR / "static"),
)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "etkinlik-bilet-db-sunum-2026-secret")
app.json.ensure_ascii = False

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


@app.before_request
def load_logged_in_user() -> None:
    user_id = session.get("user_id")
    g.current_user = None
    if user_id is not None:
        try:
            g.current_user = db.get_user_by_id(int(user_id))
            if g.current_user is None:
                session.pop("user_id", None)
        except Exception:
            g.current_user = None


@app.context_processor
def inject_global_context() -> dict[str, Any]:
    db_info = db.get_db_info()
    demo_accounts: list[dict[str, Any]] = []
    nav_events: list[dict[str, Any]] = []
    logged_user = getattr(g, "current_user", None)
    favorite_ids: set[int] = set()
    try:
        demo_accounts = db.get_users(only_customers=False)
        nav_events = db.get_events(only_active=True)[:6]
        if logged_user:
            favorite_ids = db.get_favorite_ids(int(logged_user["KullaniciID"]))
    except Exception:
        demo_accounts = []
        nav_events = []
        favorite_ids = set()

    return {
        "db_info": db_info,
        "current_user": logged_user,
        "is_admin": bool(logged_user and logged_user.get("RolAdi") == "ADMIN"),
        "demo_accounts": demo_accounts,
        "nav_events": nav_events,
        "favorite_ids": favorite_ids,
        "favorite_count": len(favorite_ids),
        "role_labels": ROLE_LABELS,
    }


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


@app.template_filter("tr_datetime_short")
def tr_datetime_short_filter(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    return str(value)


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
}

EVENT_BG_BY_CATEGORY: dict[str, str] = {
    "Konser": "ev_6_acikhava.jpg",
    "Tiyatro": "ev_2_tiyatro.jpg",
    "Festival": "ev_3_festival.jpg",
    "Stand-Up": "ev_4_standup.jpg",
    "Teknoloji Zirvesi": "ev_5_teknoloji.jpg",
    "Klasik Müzik ve Opera": "ev_7_bale.jpg",
    "E-Spor Turnuvası": "ev_9_espor.jpg",
}


@app.template_global("event_bg_image")
def event_bg_image(event: dict[str, Any]) -> str:
    eid = int(event.get("EtkinlikID") or 0)
    if eid in EVENT_BG_BY_ID and (APP_DIR / "static" / "events" / EVENT_BG_BY_ID[eid]).exists():
        return f"events/{EVENT_BG_BY_ID[eid]}"

    title_low = str(event.get("EtkinlikAd") or "").lower()
    keyword_map = (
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
    for kw, fname in keyword_map:
        if kw in title_low and (APP_DIR / "static" / "events" / fname).exists():
            return f"events/{fname}"

    cat = str(event.get("KategoriAd") or "")
    cat_file = EVENT_BG_BY_CATEGORY.get(cat, "ev_6_acikhava.jpg")
    if (APP_DIR / "static" / "events" / cat_file).exists():
        return f"events/{cat_file}"

    events_dir = APP_DIR / "static" / "events"
    if events_dir.exists():
        any_img = next(events_dir.glob("*.jpg"), None)
        if any_img is not None:
            return f"events/{any_img.name}"
    return "brand-logo.jpg"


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


@app.route("/", methods=["GET"])
def index():
    stats = db.get_dashboard_stats()
    events = db.get_events(only_active=False)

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
        stats=stats,
        events=events,
        categories=categories,
        cities=cities,
        status_counts=status_counts,
        ratings_by_event=ratings_by_event,
    )


@app.route("/satin-al", methods=["GET", "POST"])
def buy_ticket_view():
    if request.method == "POST":
        raw_etkinlik_id = request.form.get("etkinlik_id", "").strip()
        raw_bolum_id = request.form.get("bolum_id", "").strip()
        raw_kullanici_id = request.form.get("kullanici_id", "").strip()
        raw_koltuk_id = request.form.get("koltuk_id", "").strip()
        raw_koltuk_ids = request.form.get("koltuk_ids", "").strip()
        raw_adet = request.form.get("adet", "").strip()
        odeme_yontemi = request.form.get("odeme_yontemi", "KREDI_KARTI").strip() or "KREDI_KARTI"
        kampanya_kodu = request.form.get("kampanya_kodu", "").strip().upper() or None

        try:
            etkinlik_id = int(raw_etkinlik_id)
            bolum_id = int(raw_bolum_id)
            kullanici_id = int(raw_kullanici_id)

            if raw_koltuk_ids:
                koltuk_list: list[int | None] = [
                    int(x.strip()) for x in raw_koltuk_ids.split(",") if x.strip()
                ]
                if not koltuk_list:
                    koltuk_list = [None]
            elif raw_koltuk_id:
                koltuk_list = [int(raw_koltuk_id)]
            else:
                adet = int(raw_adet) if raw_adet else 1
                if adet < 1:
                    adet = 1
                koltuk_list = [None] * adet
        except ValueError:
            flash("Form alanlarında geçersiz sayısal değer gönderildi.", "danger")
            return redirect(url_for("buy_ticket_view"))

        try:
            created_list = db.buy_tickets_batch(
                etkinlik_id=etkinlik_id,
                bolum_id=bolum_id,
                kullanici_id=kullanici_id,
                koltuk_ids=koltuk_list,
                odeme_yontemi=odeme_yontemi,
                kampanya_kodu=kampanya_kodu,
            )
            toplam_tutar = sum(float(t.get("SatisFiyati") or 0.0) for t in created_list)
            toplam_indirim = sum(float(t.get("IndirimTutari") or 0.0) for t in created_list)
            fiyat_txt = tr_money_filter(toplam_tutar)
            indirim_ek = (
                f" • '{kampanya_kodu}' ile {tr_money_filter(toplam_indirim)} ₺ indirim uygulandı"
                if kampanya_kodu and toplam_indirim > 0
                else ""
            )

            if len(created_list) == 1:
                created = created_list[0]
                flash(
                    f"Bilet satışı tamamlandı! Bilet #{created['BiletID']} • "
                    f"Tutar: {fiyat_txt} ₺{indirim_ek}. Dijital QR biletinizi Biletlerim sayfasında görebilirsiniz.",
                    "success",
                )
            else:
                ids_txt = ", ".join(f"#{t['BiletID']}" for t in created_list)
                flash(
                    f"{len(created_list)} adet biletiniz tek işlemde oluşturuldu! "
                    f"Biletler: {ids_txt} • Toplam Tutar: {fiyat_txt} ₺{indirim_ek}.",
                    "success",
                )
            return redirect(
                url_for(
                    "buy_ticket_view",
                    etkinlik_id=etkinlik_id,
                    bolum_id=bolum_id,
                    kullanici_id=kullanici_id,
                )
            )
        except db.DatabaseRuleError as exc:
            flash(f"İşlem tamamlanamadı: {exc}", "danger")
            return redirect(
                url_for(
                    "buy_ticket_view",
                    etkinlik_id=etkinlik_id,
                    bolum_id=bolum_id,
                    kullanici_id=kullanici_id,
                    kod=kampanya_kodu or "",
                )
            )

    customers = db.get_users(only_customers=True)
    events = db.get_events(only_active=True) or db.get_events(only_active=False)

    requested_event_id = request.args.get("etkinlik_id", type=int)
    requested_bolum_id = request.args.get("bolum_id", type=int)
    requested_kullanici_id = request.args.get("kullanici_id", type=int)

    event_ids = [e["EtkinlikID"] for e in events]
    if requested_event_id in event_ids:
        selected_event_id = requested_event_id
    elif 1 in event_ids:
        selected_event_id = 1
    else:
        available_ev = next((e for e in events if int(e.get("KalanKontenjan") or 0) > 0), None)
        selected_event_id = available_ev["EtkinlikID"] if available_ev else (event_ids[0] if event_ids else 0)

    selected_event = next(
        (e for e in events if e["EtkinlikID"] == selected_event_id),
        None,
    )

    sections = db.get_event_sections(selected_event_id) if selected_event_id else []
    section_ids = [s["BolumID"] for s in sections]
    if requested_bolum_id in section_ids:
        selected_bolum_id = requested_bolum_id
    else:
        selected_bolum_id = section_ids[0] if section_ids else 0

    selected_section = next(
        (s for s in sections if s["BolumID"] == selected_bolum_id),
        None,
    )

    customer_ids = [c["KullaniciID"] for c in customers]
    logged_user = getattr(g, "current_user", None)
    if requested_kullanici_id in customer_ids:
        selected_kullanici_id = requested_kullanici_id
    elif logged_user and logged_user.get("KullaniciID") in customer_ids:
        selected_kullanici_id = int(logged_user["KullaniciID"])
    else:
        selected_kullanici_id = customer_ids[0] if customer_ids else 0

    seats: list[dict[str, Any]] = []
    seat_rows: list[dict[str, Any]] = []
    if selected_section and selected_section.get("KoltukluMu"):
        seats = db.get_section_seat_map(selected_event_id, selected_bolum_id)
        seat_rows = _group_seats_by_row(seats)

    prefill_kod = request.args.get("kod", "").strip().upper()
    valid_campaigns = db.get_campaigns(only_valid=True, etkinlik_id=selected_event_id) if selected_event_id else []

    return render_template(
        "buy.html",
        customers=customers,
        events=events,
        selected_event_id=selected_event_id,
        selected_event=selected_event,
        sections=sections,
        selected_bolum_id=selected_bolum_id,
        selected_section=selected_section,
        selected_kullanici_id=selected_kullanici_id,
        seats=seats,
        seat_rows=seat_rows,
        prefill_kod=prefill_kod,
        valid_campaigns=valid_campaigns,
    )


@app.route("/etkinlik/<int:etkinlik_id>", methods=["GET"])
def event_detail_view(etkinlik_id: int):
    event = db.get_event_detail(etkinlik_id)
    if event is None:
        flash("Aradığınız etkinlik bulunamadı.", "danger")
        return redirect(url_for("index"))

    sections = db.get_event_sections(etkinlik_id)
    all_events = db.get_events(only_active=True)
    related_events = [
        e for e in all_events
        if int(e["EtkinlikID"]) != etkinlik_id
    ]
    same_cat = [e for e in related_events if e.get("KategoriAd") == event.get("KategoriAd")]
    other_cat = [e for e in related_events if e.get("KategoriAd") != event.get("KategoriAd")]
    similar_events = (same_cat + other_cat)[:3]
    review_data = db.get_event_reviews(etkinlik_id)
    review_users = db.get_users(only_customers=False)
    event_campaigns = db.get_campaigns(only_valid=True, etkinlik_id=etkinlik_id)

    return render_template(
        "event_detail.html",
        event=event,
        sections=sections,
        similar_events=similar_events,
        review_data=review_data,
        review_users=review_users,
        event_campaigns=event_campaigns,
    )


@app.route("/etkinlik/<int:etkinlik_id>/yorum", methods=["POST"])
def submit_event_review_action(etkinlik_id: int):
    logged_user = getattr(g, "current_user", None)
    raw_uid = request.form.get("kullanici_id", "").strip()
    raw_puan = request.form.get("puan", "").strip()
    yorum_metni = request.form.get("yorum_metni", "").strip()

    try:
        if logged_user:
            kullanici_id = int(logged_user["KullaniciID"])
        else:
            kullanici_id = int(raw_uid)
        puan = int(raw_puan)
    except ValueError:
        flash("Lütfen geçerli bir kullanıcı ve 1–5 arası yıldız puanı seçiniz.", "danger")
        return redirect(url_for("event_detail_view", etkinlik_id=etkinlik_id) + "#yorumlar")

    try:
        action = db.upsert_event_review(
            etkinlik_id=etkinlik_id,
            kullanici_id=kullanici_id,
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
def delete_event_review_action(etkinlik_id: int, yorum_id: int):
    try:
        db.delete_event_review(yorum_id)
        flash("Yorum başarıyla silindi.", "success")
    except db.DatabaseRuleError as exc:
        flash(f"Yorum silinemedi: {exc}", "danger")
    return redirect(url_for("event_detail_view", etkinlik_id=etkinlik_id) + "#yorumlar")


@app.route("/mekanlar", methods=["GET"])
def venues_view():
    venues = db.get_venues_with_blocks()
    events = db.get_events(only_active=False)

    events_by_venue: dict[str, list[dict[str, Any]]] = {}
    for ev in events:
        m_ad = str(ev.get("MekanAdi") or "")
        events_by_venue.setdefault(m_ad, []).append(ev)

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
        db.get_section_seat_map(etkinlik_id, bolum_id)
        if section.get("KoltukluMu")
        else []
    )
    return jsonify(
        {
            "etkinlik_id": etkinlik_id,
            "bolum_id": bolum_id,
            "koltuklu_mu": bool(section.get("KoltukluMu")),
            "bolum_adi": section["BolumAdi"],
            "koltuklar": seats,
            "siralar": _group_seats_by_row(seats),
        }
    )


@app.route("/api/bilet/<string:bilet_kodu>/qr.svg", methods=["GET"])
def ticket_qr_svg(bilet_kodu: str):
    verify_url = request.host_url.rstrip("/") + url_for("verify_ticket_view", kod=bilet_kodu)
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
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.route("/dogrula", methods=["GET"])
def verify_ticket_view():
    kod = request.args.get("kod", "").strip()
    ticket = db.get_ticket_by_code(kod) if kod else None
    all_tickets = db.get_tickets()
    sample_active = [t for t in all_tickets if t.get("Durum") == "AKTIF"][:3]
    sample_cancelled = [t for t in all_tickets if t.get("Durum") == "IPTAL"][:2]

    return render_template(
        "verify.html",
        kod=kod,
        ticket=ticket,
        sample_active=sample_active,
        sample_cancelled=sample_cancelled,
    )


@app.route("/biletlerim", methods=["GET"])
def my_tickets():
    customers = db.get_users(only_customers=True)
    raw_kid = request.args.get("kullanici_id")
    selected_kullanici_id = request.args.get("kullanici_id", type=int)

    valid_customer_ids = {c["KullaniciID"] for c in customers}
    logged_user = getattr(g, "current_user", None)

    if raw_kid == "all":
        selected_kullanici_id = None
    elif selected_kullanici_id in valid_customer_ids:
        pass
    elif raw_kid is None and logged_user and logged_user.get("KullaniciID") in valid_customer_ids:
        selected_kullanici_id = int(logged_user["KullaniciID"])
    else:
        selected_kullanici_id = None

    tickets = db.get_tickets(kullanici_id=selected_kullanici_id)

    aktif_sayi = sum(1 for t in tickets if t.get("Durum") == "AKTIF")
    iptal_sayi = sum(1 for t in tickets if t.get("Durum") == "IPTAL")
    aktif_tutar = sum(
        float(t.get("SatisFiyati") or 0.0)
        for t in tickets
        if t.get("Durum") == "AKTIF"
    )

    transfer_map = db.get_last_transfer_map()
    campaign_map = db.get_ticket_campaign_map()

    return render_template(
        "tickets.html",
        customers=customers,
        selected_kullanici_id=selected_kullanici_id,
        tickets=tickets,
        aktif_sayi=aktif_sayi,
        iptal_sayi=iptal_sayi,
        aktif_tutar=aktif_tutar,
        transfer_map=transfer_map,
        campaign_map=campaign_map,
    )


@app.route("/bilet/<int:bilet_id>/transfer", methods=["POST"])
def transfer_ticket_action(bilet_id: int):
    return_kullanici_id = request.form.get("return_kullanici_id", type=int)
    alici_id = request.form.get("alici_kullanici_id", type=int)
    transfer_notu = request.form.get("transfer_notu", "").strip()

    if not alici_id:
        flash("Lütfen biletin devredileceği alıcıyı seçiniz.", "danger")
        return redirect(url_for("my_tickets", kullanici_id=return_kullanici_id) if return_kullanici_id else url_for("my_tickets"))

    logged_user = getattr(g, "current_user", None)
    if logged_user and logged_user.get("RolAdi") == "MUSTERI":
        owner_id = db.get_ticket_owner_id(bilet_id)
        if owner_id != int(logged_user["KullaniciID"]):
            flash("Yalnızca kendi adınıza kayıtlı biletleri transfer edebilirsiniz.", "danger")
            return redirect(url_for("my_tickets"))

    try:
        db.transfer_ticket(bilet_id, alici_id, transfer_notu)
        alici = db.get_user_by_id(alici_id)
        alici_ad = alici["AdSoyad"] if alici else f"Kullanıcı #{alici_id}"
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
    return render_template(
        "campaigns.html",
        campaigns=campaigns,
        events=events,
        can_manage=_can_manage_events(),
    )


@app.route("/kampanyalar/ekle", methods=["POST"])
def create_campaign_action():
    if not _can_manage_events():
        flash("Yeni kampanya eklemek için Organizatör veya Yönetici rolünde olmalısınız.", "danger")
        return redirect(url_for("campaigns_view"))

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
        baslangic_dt = datetime.fromisoformat(raw_bas)
        bitis_dt = datetime.fromisoformat(raw_bit)
    except ValueError:
        flash("İndirim oranı, limit veya tarih alanlarında geçersiz değer gönderildi.", "danger")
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
def toggle_campaign_action(kampanya_id: int):
    if not _can_manage_events():
        flash("Kampanya durumunu değiştirmek için Organizatör veya Yönetici rolünde olmalısınız.", "danger")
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
    wants_json = (
        request.headers.get("X-Requested-With") == "fetch"
        or "application/json" in request.headers.get("Accept", "")
    )
    if not logged_user:
        if wants_json:
            return jsonify({"ok": False, "login_required": True, "login_url": url_for("login_view")}), 401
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

    next_url = request.form.get("next") or request.referrer or url_for("index")
    return redirect(next_url)


@app.route("/favorilerim", methods=["GET"])
def favorites_view():
    logged_user = getattr(g, "current_user", None)
    if not logged_user:
        flash("Favori etkinliklerinizi görmek için lütfen giriş yapın.", "danger")
        return redirect(url_for("login_view"))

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

    if req_year and req_month and 1 <= req_month <= 12:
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
def cancel_ticket_view(bilet_id: int):
    return_kullanici_id = request.form.get("kullanici_id", type=int)
    try:
        db.cancel_ticket(bilet_id)
        flash(
            f"Bilet #{bilet_id} başarıyla iptal edildi! "
            f"sp_BiletIptal ile ödeme durumu 'IADE_EDILDI' olarak güncellendi ve "
            f"trg_BiletDurum_KontenjanGuncelle tetikleyicisi kontenjanı/koltuğu otomatik iade etti.",
            "success",
        )
    except db.DatabaseRuleError as exc:
        flash(f"İptal İşlemi Engellendi: {exc}", "danger")

    if return_kullanici_id:
        return redirect(url_for("my_tickets", kullanici_id=return_kullanici_id))
    return redirect(url_for("my_tickets"))


def _is_admin() -> bool:
    logged_user = getattr(g, "current_user", None)
    return bool(logged_user and logged_user.get("RolAdi") == "ADMIN")


@app.route("/rapor", methods=["GET"])
def report_view():
    if not _is_admin():
        flash("Toplam ciro ve gelir raporlarını yalnızca Yönetici (ADMIN) hesabı görüntüleyebilir.", "danger")
        return redirect(url_for("index"))

    rows = db.get_event_report()
    analytics = db.get_report_analytics()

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
    )


@app.route("/rapor/csv", methods=["GET"])
def report_csv_download():
    if not _is_admin():
        flash("Ciro raporunu yalnızca Yönetici (ADMIN) hesabı indirebilir.", "danger")
        return redirect(url_for("index"))

    rows = db.get_event_report()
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
                r.get("EtkinlikAd"),
                r.get("KategoriAd"),
                r.get("MekanAdi"),
                r.get("Sehir"),
                r.get("OrganizatorAdSoyad"),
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


def _can_manage_events() -> bool:
    logged_user = getattr(g, "current_user", None)
    if logged_user is None:
        return True
    return logged_user.get("RolAdi") in ("ADMIN", "ORGANIZATOR")


@app.route("/yonetim", methods=["GET"])
def manage_events_view():
    events = db.get_events(only_active=False)
    categories = db.get_categories()
    venues = db.get_venues_with_blocks()
    organizers = db.get_organizers()

    sections_by_event: dict[int, list[dict[str, Any]]] = {}
    for ev in events:
        eid = int(ev["EtkinlikID"])
        sections_by_event[eid] = db.get_event_sections(eid)

    return render_template(
        "manage.html",
        events=events,
        categories=categories,
        venues=venues,
        organizers=organizers,
        sections_by_event=sections_by_event,
        can_manage=_can_manage_events(),
    )


@app.route("/yonetim/etkinlik-ekle", methods=["POST"])
def create_event_action():
    if not _can_manage_events():
        flash("Etkinlik oluşturmak için ORGANIZATOR veya ADMIN rolünde olmalısınız!", "danger")
        return redirect(url_for("manage_events_view"))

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
        logged_user = getattr(g, "current_user", None)
        if logged_user and logged_user.get("RolAdi") == "ORGANIZATOR":
            organizator_id = int(logged_user["KullaniciID"])
        else:
            organizator_id = int(raw_organizator_id)

        baslangic_dt = datetime.fromisoformat(raw_baslangic)
        bitis_dt = datetime.fromisoformat(raw_bitis)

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
            f"Yeni etkinlik (#{yeni_id} — {etkinlik_ad}) ve {len(sections)} bilet bölümü atomik TRANSACTION ile oluşturuldu!",
            "success",
        )
    except db.DatabaseRuleError as exc:
        flash(f"Etkinlik Oluşturma Engellendi: {exc}", "danger")

    return redirect(url_for("manage_events_view"))


@app.route("/yonetim/bolum-ekle", methods=["POST"])
def add_section_action():
    if not _can_manage_events():
        flash("Bilet bölümü eklemek için ORGANIZATOR veya ADMIN rolünde olmalısınız!", "danger")
        return redirect(url_for("manage_events_view"))

    try:
        etkinlik_id = int(request.form.get("etkinlik_id", "0"))
        bolum_adi = request.form.get("bolum_adi", "").strip()
        koltuklu_mu = request.form.get("koltuklu_mu", "0") == "1"
        birim_fiyat = float(request.form.get("birim_fiyat", "0"))
        toplam_kontenjan = int(request.form.get("toplam_kontenjan", "0"))
    except ValueError:
        flash("Bölüm fiyat veya kontenjan değerleri sayısal olmalıdır.", "danger")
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
def update_event_status_action(etkinlik_id: int):
    if not _can_manage_events():
        flash("Etkinlik durumunu değiştirmek için ORGANIZATOR veya ADMIN rolünde olmalısınız!", "danger")
        return redirect(url_for("manage_events_view"))

    yeni_durum = request.form.get("durum", "").strip().upper()
    try:
        db.update_event_status(etkinlik_id, yeni_durum)
        flash(f"Etkinlik #{etkinlik_id} durumu '{yeni_durum}' olarak güncellendi.", "success")
    except db.DatabaseRuleError as exc:
        flash(f"Durum Güncelleme Hatası: {exc}", "danger")

    return redirect(url_for("manage_events_view"))


@app.route("/giris", methods=["GET", "POST"])
def login_view():
    if request.method == "POST":
        eposta = request.form.get("eposta", "").strip()
        sifre = request.form.get("sifre", "")
        user = db.authenticate_user(eposta, sifre)
        if user is None:
            flash("E-posta adresi veya şifre hatalı! (Demo hesap şifrelerini aşağıdan görebilir veya tek tıkla geçiş yapabilirsiniz.)", "danger")
            return redirect(url_for("login_view"))

        session["user_id"] = int(user["KullaniciID"])
        rol_txt = ROLE_LABELS.get(user.get("RolAdi", ""), user.get("RolAdi", ""))
        flash(f"Hoş geldiniz, {user['AdSoyad']}! ({rol_txt} oturumu açıldı)", "success")
        if user.get("RolAdi") in ("ADMIN", "ORGANIZATOR"):
            return redirect(url_for("manage_events_view"))
        return redirect(url_for("index"))

    users = db.get_users(only_customers=False)
    return render_template("login.html", users=users)


@app.route("/kayit", methods=["POST"])
def register_action():
    ad_soyad = request.form.get("ad_soyad", "").strip()
    eposta = request.form.get("eposta", "").strip()
    tel = request.form.get("tel", "").strip()
    sifre = request.form.get("sifre", "")

    try:
        user = db.register_customer(ad_soyad=ad_soyad, eposta=eposta, tel=tel, password=sifre)
        session["user_id"] = int(user["KullaniciID"])
        flash(
            f"Yeni müşteri hesabınız oluşturuldu (#{user['KullaniciID']} — {user['AdSoyad']}) ve oturumunuz açıldı!",
            "success",
        )
        return redirect(url_for("buy_ticket_view"))
    except db.DatabaseRuleError as exc:
        flash(f"Kayıt İşlemi Engellendi: {exc}", "danger")
        return redirect(url_for("login_view"))


@app.route("/demo-giris/<int:kullanici_id>", methods=["POST"])
def demo_switch_action(kullanici_id: int):
    user = db.get_user_by_id(kullanici_id)
    if user is None:
        flash("Seçilen demo kullanıcı bulunamadı.", "danger")
        return redirect(url_for("login_view"))

    session["user_id"] = int(user["KullaniciID"])
    rol_txt = ROLE_LABELS.get(user.get("RolAdi", ""), user.get("RolAdi", ""))
    flash(f"Hızlı Demo Geçişi: {user['AdSoyad']} ({rol_txt}) hesabına geçildi.", "success")
    next_url = request.form.get("next") or request.referrer or url_for("index")
    return redirect(next_url)


@app.route("/cikis", methods=["POST", "GET"])
def logout_action():
    session.pop("user_id", None)
    flash("Oturum kapatıldı (Genel Demo görünümüne dönüldü).", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes")
    app.run(host=host, port=port, debug=debug)
