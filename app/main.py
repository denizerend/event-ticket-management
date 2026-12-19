"""Flask Web Uygulaması — Etkinlik ve Bilet Satış / Kontenjan Yönetim Sistemi."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import Flask, flash, jsonify, redirect, render_template, request, url_for

# Hem proje kökünden (`python app/main.py`) hem `app/` dizininden (`python main.py`)
# sorunsuz çalışması için sys.path yapılandırması:
APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent
for _path in (str(PROJECT_ROOT), str(APP_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import db  # noqa: E402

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


@app.template_filter("tr_money")
def tr_money_filter(value: Any) -> str:
    """Sayısal tutarı Türkçe para biçimine (1.250,00) dönüştürür."""
    try:
        amount = float(value or 0.0)
    except (TypeError, ValueError):
        amount = 0.0
    formatted = f"{amount:,.2f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


@app.template_filter("tr_date")
def tr_date_filter(value: Any) -> str:
    """Tarih/saat değerini '18 Temmuz 2026 • 21:00' biçiminde döndürür."""
    if value is None:
        return "-"
    if isinstance(value, datetime):
        month_name = TR_MONTHS.get(value.month, str(value.month))
        return f"{value.day} {month_name} {value.year} • {value.strftime('%H:%M')}"
    return str(value)


@app.template_filter("tr_datetime_short")
def tr_datetime_short_filter(value: Any) -> str:
    """Tarih/saat değerini '01.06.2026 14:15' biçiminde döndürür."""
    if value is None:
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    return str(value)


@app.template_filter("payment_label")
def payment_label_filter(value: Any) -> str:
    """Ödeme yöntemi kodunu okunabilir Türkçe etikete dönüştürür."""
    if not value:
        return "-"
    return PAYMENT_LABELS.get(str(value), str(value))


def _group_seats_by_row(seats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Koltuk listesini SıraNo bazında gruplayarak şablon ve JSON çıktısına hazırlar."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    row_order: list[str] = []
    for seat in seats:
        sira_key = str(seat.get("SiraNo", "1"))
        if sira_key not in grouped:
            grouped[sira_key] = []
            row_order.append(sira_key)
        grouped[sira_key].append(seat)
    return [{"sira_no": sira, "koltuklar": grouped[sira]} for sira in row_order]


# ============================================================================
# 1. EKRAN: ETKİNLİK VİTRİNİ (GET /)
# ============================================================================
@app.route("/", methods=["GET"])
def index():
    stats = db.get_dashboard_stats()
    events = db.get_events(only_active=False)
    return render_template("index.html", stats=stats, events=events)


# ============================================================================
# 2. EKRAN: CANLI BİLET SATIN AL (GET, POST /satin-al) & JSON API UÇLARI
# ============================================================================
@app.route("/satin-al", methods=["GET", "POST"])
def buy_ticket_view():
    if request.method == "POST":
        raw_etkinlik_id = request.form.get("etkinlik_id", "").strip()
        raw_bolum_id = request.form.get("bolum_id", "").strip()
        raw_kullanici_id = request.form.get("kullanici_id", "").strip()
        raw_koltuk_id = request.form.get("koltuk_id", "").strip()
        odeme_yontemi = request.form.get("odeme_yontemi", "KREDI_KARTI").strip() or "KREDI_KARTI"

        try:
            etkinlik_id = int(raw_etkinlik_id)
            bolum_id = int(raw_bolum_id)
            kullanici_id = int(raw_kullanici_id)
            koltuk_id = int(raw_koltuk_id) if raw_koltuk_id else None
        except ValueError:
            flash("Form alanlarında geçersiz sayısal değer gönderildi.", "danger")
            return redirect(url_for("buy_ticket_view"))

        try:
            created = db.buy_ticket(
                etkinlik_id=etkinlik_id,
                bolum_id=bolum_id,
                kullanici_id=kullanici_id,
                koltuk_id=koltuk_id,
                odeme_yontemi=odeme_yontemi,
            )
            fiyat_txt = tr_money_filter(created.get("SatisFiyati", 0))
            koltuk_bilgi = (
                f"KoltukID #{created['KoltukID']}"
                if created.get("KoltukID") is not None
                else "Kontenjanlı (KoltukID = NULL)"
            )
            flash(
                f"Bilet satışı atomik TRANSACTION ile tamamlandı! "
                f"Bilet #{created['BiletID']} • Kod: {created['BiletKodu']} • "
                f"{koltuk_bilgi} • Tutar: {fiyat_txt} ₺ "
                f"(sp_BiletSatinAl + trg_BiletEklendi_KontenjanDus çalıştı).",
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
            flash(f"SQL Server İş Kuralı Engeli: {exc}", "danger")
            return redirect(
                url_for(
                    "buy_ticket_view",
                    etkinlik_id=etkinlik_id,
                    bolum_id=bolum_id,
                    kullanici_id=kullanici_id,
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
        # Varsayılan olarak Etkinlik 1 (Mor ve Ötesi Senfonik Konser - KARMA) seçilir
        selected_event_id = 1
    else:
        selected_event_id = event_ids[0] if event_ids else 0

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
    if requested_kullanici_id in customer_ids:
        selected_kullanici_id = requested_kullanici_id
    else:
        selected_kullanici_id = customer_ids[0] if customer_ids else 0

    seats: list[dict[str, Any]] = []
    seat_rows: list[dict[str, Any]] = []
    if selected_section and selected_section.get("KoltukluMu"):
        seats = db.get_section_seat_map(selected_event_id, selected_bolum_id)
        seat_rows = _group_seats_by_row(seats)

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


# ============================================================================
# 3. EKRAN: BİLETLERİM & İPTAL / İADE (GET /biletlerim, POST /iptal/<bilet_id>)
# ============================================================================
@app.route("/biletlerim", methods=["GET"])
def my_tickets():
    customers = db.get_users(only_customers=True)
    selected_kullanici_id = request.args.get("kullanici_id", type=int)

    valid_customer_ids = {c["KullaniciID"] for c in customers}
    if selected_kullanici_id not in valid_customer_ids:
        selected_kullanici_id = None

    tickets = db.get_tickets(kullanici_id=selected_kullanici_id)

    aktif_sayi = sum(1 for t in tickets if t.get("Durum") == "AKTIF")
    iptal_sayi = sum(1 for t in tickets if t.get("Durum") == "IPTAL")
    aktif_tutar = sum(
        float(t.get("SatisFiyati") or 0.0)
        for t in tickets
        if t.get("Durum") == "AKTIF"
    )

    return render_template(
        "tickets.html",
        customers=customers,
        selected_kullanici_id=selected_kullanici_id,
        tickets=tickets,
        aktif_sayi=aktif_sayi,
        iptal_sayi=iptal_sayi,
        aktif_tutar=aktif_tutar,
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


# ============================================================================
# 4. EKRAN: ORGANİZATÖR CİRO & DOLULUK RAPORU (GET /rapor)
# ============================================================================
@app.route("/rapor", methods=["GET"])
def report_view():
    rows = db.get_event_report()

    toplam_kontenjan = sum(int(r.get("ToplamKontenjan") or 0) for r in rows)
    kalan_kontenjan = sum(int(r.get("KalanKontenjan") or 0) for r in rows)
    satilan_bilet = sum(int(r.get("SatilanBiletAdedi") or 0) for r in rows)
    iptal_bilet = sum(int(r.get("IptalBiletAdedi") or 0) for r in rows)
    toplam_ciro = sum(float(r.get("ToplamCiro") or 0.0) for r in rows)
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
        "genel_doluluk": round(genel_doluluk, 2),
        "satissiz_etkinlik": satissiz_etkinlik,
    }
    return render_template("report.html", rows=rows, totals=totals)


if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes")
    app.run(host=host, port=port, debug=debug)
