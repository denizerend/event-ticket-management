"""Etkinlik fotoğraflarını Wikimedia Commons'tan indirir, kırpar ve sql/14_fotograflar.sql betiğini üretir.

Kullanım: python simulasyon/fotograf_hazirla.py

Hangi etkinliğe hangi fotoğrafın konduğu simulasyon/fotograflar.json dosyasındadır (elle seçildi).
Zaten indirilmiş fotoğraf tekrar indirilmez; birini yenilemek için app/static/events/arsiv içinden silin.
"""

from __future__ import annotations

import io
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageOps

KOK = Path(__file__).resolve().parent.parent
SECIM = Path(__file__).with_name("fotograflar.json")
SABLON = Path(__file__).with_name("fotograflar.sablon.sql")
HEDEF_SQL = KOK / "sql" / "14_fotograflar.sql"
ARSIV = KOK / "app" / "static" / "events" / "arsiv"
BASLIK = {"User-Agent": "event-photo-fetcher/1.0 (educational script)"}
BUYUK, KUCUK = (1200, 750), (640, 400)


def indir(url: str) -> bytes:
    for deneme in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=BASLIK), timeout=60) as yanit:
                return yanit.read()
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and exc.code < 500:
                raise
            time.sleep(min(int(exc.headers.get("Retry-After") or 0) or 8 * (deneme + 1), 90))
        except OSError:
            time.sleep(4)
    raise RuntimeError(f"İndirilemedi: {url}")


def kirp(resim: Image.Image, dikey: float) -> Image.Image:
    """16:10 oranına kırpar. dikey: 0 üst kenar, 0.5 orta, 1 alt kenar."""
    return ImageOps.fit(resim, BUYUK, Image.Resampling.LANCZOS, centering=(0.5, dikey))


def hazirla(foto: dict) -> None:
    buyuk, kucuk = ARSIV / foto["dosya"], ARSIV / "kucuk" / foto["dosya"]
    if buyuk.is_file() and kucuk.is_file():
        return
    with Image.open(io.BytesIO(indir(foto["indir"]))) as kaynak:
        resim = kirp(ImageOps.exif_transpose(kaynak).convert("RGB"), foto["dikey"])
    resim.save(buyuk, "JPEG", quality=76, optimize=True, progressive=True)
    resim.resize(KUCUK, Image.Resampling.LANCZOS).save(kucuk, "JPEG", quality=72, optimize=True, progressive=True)


def metin(deger: str | None) -> str:
    return "NULL" if not deger else "N'" + deger.replace("'", "''") + "'"


def sql_uret(fotolar: list[dict]) -> str:
    def ekle(tablo: str, satirlar: list[str]) -> str:
        return "\n".join(
            f"INSERT INTO {tablo} VALUES\n" + ",\n".join(satirlar[i:i + 200]) + ";" for i in range(0, len(satirlar), 200)
        )

    kaynak = [
        f"({metin('arsiv/' + f['dosya'])}, {metin(f['yazar'])}, {metin(f['lisans'])}, {metin(f['lisans_url'])}, {metin(f['sayfa'])})"
        for f in fotolar
    ]
    esleme = [
        f"({f['kaynak_no'] if f.get('kaynak_no') is not None else 'NULL'}, {metin(f.get('etkinlik'))}, {metin('arsiv/' + f['dosya'])})"
        for f in fotolar
    ]
    return (
        SABLON.read_text(encoding="utf-8")
        .replace("--{KAYNAK}", ekle("#Kaynak", kaynak))
        .replace("--{ESLEME}", ekle("#Esleme", esleme))
    )


def main() -> None:
    fotolar = json.loads(SECIM.read_text(encoding="utf-8"))
    (ARSIV / "kucuk").mkdir(parents=True, exist_ok=True)
    # Wikimedia aynı anda en çok iki indirme istiyor.
    with ThreadPoolExecutor(2) as havuz:
        list(havuz.map(hazirla, fotolar))
    HEDEF_SQL.write_text(sql_uret(fotolar), encoding="utf-8", newline="\n")
    print(f"{len(fotolar)} fotoğraf hazır, betik yazıldı: {HEDEF_SQL.name}")


if __name__ == "__main__":
    main()
