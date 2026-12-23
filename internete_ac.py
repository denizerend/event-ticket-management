"""Siteyi Tailscale Funnel ile internete açar ve özel paylaşım linkini yazdırır.

Çalıştırma: python internete_ac.py      Kapatma: Ctrl+C
Link her açılışta aynıdır. Site yalnızca bu pencere açık ve bilgisayar uyanıkken erişilebilir.
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KEY_FILE = ROOT / ".access_key"
LINK_FILE = ROOT / ".paylasim_linki.txt"
PORT = 5001


def find_tailscale() -> str | None:
    candidates = [shutil.which("tailscale"), r"C:\Program Files\Tailscale\tailscale.exe"]
    return next((c for c in candidates if c and Path(c).exists()), None)


def site_address(status: str) -> str | None:
    """`tailscale status --json` çıktısından sitenin adresini bulur; giriş yapılmamışsa None döner."""

    try:
        data = json.loads(status)
    except ValueError:
        return None
    name = ((data.get("Self") or {}).get("DNSName") or "").rstrip(".")
    return f"https://{name}" if data.get("BackendState") == "Running" and name else None


def access_key() -> str:
    """Linki yenilemek için .access_key dosyasını silmek yeterlidir."""

    if KEY_FILE.exists():
        saved = KEY_FILE.read_text(encoding="utf-8").strip()
        if saved:
            return saved
    key = secrets.token_urlsafe(18)
    KEY_FILE.write_text(key, encoding="utf-8")
    return key


def publish_settings(address: str, key: str) -> dict[str, str]:
    # DEMO_MODE=0: tek tıkla hesap geçişini ve örnek hesapların bilinen şifrelerini kapatır.
    return {"DEMO_MODE": "0", "FLASK_DEBUG": "0", "ACCESS_KEY": key, "COOKIE_SECURE": "1", "PUBLIC_BASE_URL": address}


def main() -> int:
    exe = find_tailscale()
    if exe is None:
        print("Tailscale bulunamadı. Kurmak için: winget install --id Tailscale.Tailscale")
        return 1
    status = subprocess.run([exe, "status", "--json"], capture_output=True, encoding="utf-8", errors="replace")
    address = site_address(status.stdout)
    if address is None:
        print("Tailscale'e giriş yapılmamış. Önce şunu çalıştırın: tailscale up --hostname=biletverse")
        return 1

    key = access_key()
    os.environ.update(publish_settings(address, key))
    sys.path.insert(0, str(ROOT / "app"))
    from main import app, proxy_options
    from waitress import create_server

    try:
        server = create_server(app, host="127.0.0.1", port=PORT, threads=8, **proxy_options("127.0.0.1"))
    except OSError:
        print(f"{PORT} numaralı port dolu. Site başka bir pencerede zaten açık olabilir.")
        return 1
    threading.Thread(target=server.run, daemon=True).start()

    link = f"{address}/?anahtar={key}"
    opened = False
    print("Site açılıyor...", flush=True)
    tunnel = subprocess.Popen(
        [exe, "funnel", str(PORT)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    try:
        for line in tunnel.stdout:
            if not opened and address in line:
                opened = True
                LINK_FILE.write_text(link + "\n", encoding="utf-8")
                print(f"\nPaylaşım linki:\n{link}\n\nKapatmak için Ctrl+C", flush=True)
            elif not opened and line.strip():
                # İlk açılıştaki onay adresi ve olası hatalar.
                print(line.rstrip(), flush=True)
        print("\nTailscale bağlantısı kapandı, site artık internetten açılmıyor.")
    except KeyboardInterrupt:
        print("\nSite internete kapatıldı.")
        return 0
    finally:
        tunnel.terminate()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
