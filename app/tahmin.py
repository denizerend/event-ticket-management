"""Doluluk tahmini: model/doluluk_egit.py ile eğitilen modeli okur ve hesaplar. Ek kütüphane gerektirmez."""

from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

MODEL_FILE = Path(__file__).with_name("doluluk_modeli.json")
TURLER = ("Yetişkin", "Çocuk", "Müzikal")
EN_AZ_KAYIT = 20  # salonda bu türden daha az geçmiş varsa tahmin verilmez


@lru_cache(maxsize=1)
def model() -> dict[str, Any]:
    return json.loads(MODEL_FILE.read_text(encoding="utf-8"))


def ozellikler(zaman: datetime, tur: str, salon_riski: float) -> list[float]:
    """Modelin baktığı bilgiler. Eğitim betiği de aynı işlevi kullanır; sıra değişirse model yeniden eğitilmelidir."""

    return [
        zaman.weekday(),
        zaman.hour + zaman.minute / 60,
        (zaman.timetuple().tm_yday - 244) % 365,  # sezonun kaçıncı günü (1 Eylül'den)
        float(zaman.weekday() >= 5),
        float(tur == "Müzikal"),
        float(tur == "Çocuk"),
        salon_riski,
    ]


def agaclari_topla(orman: dict[str, Any], x: list[float]) -> float:
    toplam = 0.0
    for agac in orman["agac"]:
        dal = agac[0]
        while len(dal) == 4:  # [özellik, eşik, sol, sağ]; yaprak ise [değer]
            dal = agac[dal[2] if x[dal[0]] <= dal[1] else dal[3]]
        toplam += dal[0]
    return orman["taban"] + toplam


def salon_ozeti(mekan_adi: str, tur: str) -> dict[str, Any] | None:
    ozet = model()["salon"].get(mekan_adi, {}).get(tur)
    return ozet if ozet and ozet["adet"] >= EN_AZ_KAYIT else None


def risk_seviyesi(risk: float) -> str:
    risk = round(risk, 2)  # ekranda aynı yüzdeyi gösteren iki oyun aynı seviyede olmalı
    return "Düşük" if risk < 0.10 else "Orta" if risk < 0.25 else "Yüksek"


def tahmin_et(mekan_adi: str, tur: str, zaman: datetime) -> dict[str, Any] | None:
    """Boş kalma riskini ve beklenen doluluğu döndürür; salonun yeterli geçmişi yoksa None."""

    ozet = salon_ozeti(mekan_adi, tur)
    if ozet is None:
        return None
    x = ozellikler(zaman, tur, ozet["risk"])
    # Sınamada en iyi sonucu modelin ve salonun kendi geçmişinin ortalaması verdi.
    risk = (min(max(agaclari_topla(model()["risk"], x), 0), 1) + ozet["risk"]) / 2
    doluluk = (min(max(agaclari_topla(model()["doluluk"], x), 0), 1) + ozet["ortanca"]) / 2
    # Sınamada en güvenli görünen oyunların bile %3-5'i boş kaldı; daha küçük sayı yazmak yanıltır.
    metin = "%5'ten az" if risk < 0.05 else f"%{round(100 * risk)}"
    return {"risk": round(100 * risk), "risk_metni": metin, "seviye": risk_seviyesi(risk), "doluluk": round(100 * doluluk)}
