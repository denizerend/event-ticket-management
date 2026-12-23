"""Siteyi ve veritabanını Azure'a kurar, sonraki çalıştırmalarda yalnızca siteyi günceller.

Önce:        az login
Çalıştırma:  python azure_kur.py
Yarıda kalırsa tekrar çalıştırın, biten adımlar atlanır. Silmek için: az group delete --name biletverse
"""
import http.cookiejar
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pyodbc

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "app"))

import db  # noqa: E402

STATE_FILE = ROOT / ".azure.json"  # adlar, şifre ve anahtar burada durur; .gitignore içindedir
GROUP = "biletverse"
DATABASE = "EtkinlikDB"
SCRIPTS = ("01_schema", "02_seed_data", "03_logic", "05_ek_ozellikler", "06_yonetim_ve_bildirim", "07_koltuk_tutma",
           "08_etkinlik_icerigi", "09_konser_duzenleri", "10_salon_planlari", "11_organizator_takip",
           "12_gecmis_gosterimler", "13_simulasyon", "14_fotograflar", "15_elazig")
# Türkiye'ye yakından uzağa. Öğrenci aboneliği yalnızca birkaç bölgeye izin verir, hangileri olduğu kişiye göre değişir.
REGIONS = ("italynorth", "polandcentral", "austriaeast", "germanywestcentral", "switzerlandnorth", "francecentral",
           "spaincentral", "swedencentral", "norwayeast", "northeurope", "westeurope", "uksouth", "uaenorth")


class SetupError(Exception):
    pass


def find_az() -> str | None:
    candidates = [shutil.which("az"), r"C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\az.cmd"]
    return next((c for c in candidates if c and Path(c).exists()), None)


def az(*args: str) -> Any:
    exe = find_az()
    if exe is None:
        raise SetupError("Azure CLI bulunamadı. Kurmak için: winget install --id Microsoft.AzureCLI")
    result = subprocess.run(
        [exe, *args, "--only-show-errors", "--output", "json"], capture_output=True, encoding="utf-8", errors="replace"
    )
    if result.returncode:
        raise SetupError(result.stderr.strip() or f"az {args[0]} {args[1]} başarısız oldu")
    return json.loads(result.stdout) if result.stdout.strip() else None


def load_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    suffix = secrets.token_hex(3)
    return {
        "server": f"biletverse-{suffix}",
        "app": f"biletverse-{suffix}",
        "user": "biletverse",
        "password": "Bv1" + secrets.token_hex(20),
        "access_key": secrets.token_urlsafe(18),
        "secret_key": secrets.token_hex(32),
        "done": [],
    }


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def connection_env(state: dict[str, Any]) -> dict[str, str]:
    return {
        "DB_SERVER": f"{state['server']}.database.windows.net",
        "DB_NAME": DATABASE,
        "DB_USER": state["user"],
        "DB_PASSWORD": state["password"],
        "DB_WAKE_SECONDS": "90",
    }


def site_settings(state: dict[str, Any]) -> dict[str, str]:
    return {
        **connection_env(state),
        "DEMO_MODE": "0",
        "FLASK_DEBUG": "0",
        "ACCESS_KEY": state["access_key"],
        "FLASK_SECRET_KEY": state["secret_key"],
        "COOKIE_SECURE": "1",
        "PUBLIC_BASE_URL": f"https://{state['host']}",
        "FLASK_HOST": "0.0.0.0",
        "PORT": "8000",
        "TRUSTED_PROXY": "*",
        "TZ": "TRT-3",  # POSIX yazımı: UTC+3
        "PYTHONUNBUFFERED": "1",
        "SCM_DO_BUILD_DURING_DEPLOYMENT": "true",
    }


def allowed_regions() -> list[str]:
    try:
        assignments = az("policy", "assignment", "list") or []
    except SetupError:
        assignments = []
    allowed: set[str] = set()
    for item in assignments:
        for name, parameter in (item.get("parameters") or {}).items():
            if "location" in name.lower() and isinstance(parameter.get("value"), list):
                allowed.update(str(v).lower().replace(" ", "") for v in parameter["value"])
    if not allowed:
        return list(REGIONS)
    return [r for r in REGIONS if r in allowed] + sorted(allowed - set(REGIONS))


def in_first_region(regions: list[str], create) -> str:
    """Bölge kapalıysa veya kotası yoksa sıradakini dener."""

    errors = []
    for region in regions:
        try:
            create(region)
            return region
        except SetupError as exc:
            print(f"  {region}: olmadı, sıradaki bölge deneniyor")
            errors.append(f"{region}: {str(exc)[:400]}")
    raise SetupError("Hiçbir bölgede kurulamadı:\n" + "\n".join(errors))


def convert_sql(text: str) -> list[str]:
    """Betiği Azure SQL için hazırlar: saatler Türkiye saatine çevrilir, GO satırlarından bölünür."""

    text = text.replace(f"USE {DATABASE};", "")
    text = re.sub(r"\b(?:SYSDATETIME|GETDATE)\(\)", db.NOW_SQL, text)
    return [batch for batch in re.split(r"(?mi)^\s*GO\s*$", text) if batch.strip()]


def open_database(state: dict[str, Any]) -> pyodbc.Connection:
    """Bağlanır; bu bilgisayarın adresi güvenlik duvarında yoksa ekler."""

    os.environ.update(connection_env(state), DB_WAKE_SECONDS="0")
    added = None
    for _ in range(60):
        try:
            return db.get_connection()
        except pyodbc.Error as exc:
            blocked = re.search(r"IP address '([\d.]+)'", str(exc))
            if exc.args[0] == "28000" and not blocked:
                raise SetupError("Veritabanı şifresi kabul edilmedi.") from exc
            if blocked and blocked[1] != added:
                added = blocked[1]
                az("sql", "server", "firewall-rule", "create", "--resource-group", GROUP, "--server", state["server"],
                   "--name", "kurulum", "--start-ip-address", added, "--end-ip-address", added)
            time.sleep(5)
    raise SetupError("Veritabanına bağlanılamadı. Birkaç dakika sonra tekrar çalıştırın.")


def fill_database(conn: pyodbc.Connection) -> None:
    """Bütün betikler tek işlemde çalışır: biri hata verirse veritabanı boş kalır ve baştan denenebilir."""

    cursor = conn.cursor()
    if cursor.execute("SELECT OBJECT_ID(N'dbo.Etkinlikler');").fetchone()[0] is not None:
        return
    try:
        for name in SCRIPTS:
            print(f"  {name}")
            for batch in convert_sql((ROOT / "sql" / f"{name}.sql").read_text(encoding="utf-8")):
                cursor.execute(batch)
                while cursor.nextset():
                    pass
        conn.commit()
    except pyodbc.Error:
        conn.rollback()
        raise


def build_package(target: Path) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as package:
        for name in ("requirements.txt", "azure_baslat.sh"):
            package.writestr(name, (ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
        for path in sorted((ROOT / "app").rglob("*")):
            relative = path.relative_to(ROOT)
            if path.is_file() and "__pycache__" not in relative.parts and "uploads" not in relative.parts:
                package.write(path, relative.as_posix())


def wait_for_site(link: str, seconds: int = 900) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        try:
            with opener.open(link, timeout=120) as response:
                if "BiletVerse" in response.read().decode("utf-8", "replace"):
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(10)
    return False


def register_services(state: dict[str, Any]) -> None:
    """Yeni abonelikte hizmetler bir kez kaydedilmeden sunucu ve site açılamaz."""

    for namespace in ("Microsoft.Sql", "Microsoft.Web"):
        az("provider", "register", "--namespace", namespace, "--wait")


def create_database(state: dict[str, Any]) -> None:
    """Her bölge veritabanı açmaya izin vermiyor; sunucu ve veritabanı aynı bölgede birlikte denenir."""

    def create(region: str) -> None:
        # Silinen sunucunun adı bir süre başka bölgede kullanılamadığı için ada bölge de eklenir.
        server = f"{state['app']}-{region}"
        az("sql", "server", "create", "--resource-group", GROUP, "--name", server, "--location", region,
           "--admin-user", state["user"], "--admin-password", state["password"], "--minimal-tls-version", "1.2")
        try:
            # Ücretsiz veritabanı öğrenci aboneliğinin bölgelerinde açılamadığı için en küçük ücretli plan kullanılır.
            az("sql", "db", "create", "--resource-group", GROUP, "--server", server, "--name", DATABASE,
               "--edition", "Basic", "--capacity", "5",
               "--backup-storage-redundancy", "Local", "--collation", "Turkish_CI_AS")
        except SetupError:
            az("sql", "server", "delete", "--resource-group", GROUP, "--name", server, "--yes")
            raise
        state["server"] = server

    regions = allowed_regions()
    az("group", "create", "--name", GROUP, "--location", regions[0])
    state["region"] = in_first_region(regions, create)
    # 0.0.0.0 kuralı yalnızca Azure içinden (sitemizden) gelen bağlantılara izin verir.
    az("sql", "server", "firewall-rule", "create", "--resource-group", GROUP, "--server", state["server"],
       "--name", "azure", "--start-ip-address", "0.0.0.0", "--end-ip-address", "0.0.0.0")


def load_database(state: dict[str, Any]) -> None:
    conn = open_database(state)
    try:
        fill_database(conn)
    finally:
        conn.close()


def create_site(state: dict[str, Any]) -> None:
    def create(region: str) -> None:
        az("appservice", "plan", "create", "--resource-group", GROUP, "--name", f"{state['app']}-plan",
           "--location", region, "--is-linux", "--sku", "F1")

    regions = allowed_regions()
    in_first_region([state["region"], *(r for r in regions if r != state["region"])], create)
    site = az("webapp", "create", "--resource-group", GROUP, "--plan", f"{state['app']}-plan",
              "--name", state["app"], "--runtime", "PYTHON:3.11")
    state["host"] = site["defaultHostName"]
    az("webapp", "update", "--resource-group", GROUP, "--name", state["app"], "--https-only", "true")


def deploy_site(state: dict[str, Any]) -> None:
    with tempfile.TemporaryDirectory() as folder:
        settings = Path(folder) / "ayarlar.json"
        settings.write_text(json.dumps(site_settings(state)), encoding="utf-8")
        az("webapp", "config", "appsettings", "set", "--resource-group", GROUP, "--name", state["app"],
           "--settings", f"@{settings}")
        az("webapp", "config", "set", "--resource-group", GROUP, "--name", state["app"],
           "--startup-file", "sh azure_baslat.sh")
        package = Path(folder) / "site.zip"
        build_package(package)
        try:
            az("webapp", "deploy", "--resource-group", GROUP, "--name", state["app"],
               "--src-path", str(package), "--type", "zip")
        except SetupError as exc:
            # Ücretsiz planda kurulum uzun sürünce az beklemeyi bırakabiliyor; son sözü site denemesi söyler.
            print(f"  Uyarı: {str(exc)[-300:]}")


STEPS = (
    ("Azure hizmetleri", register_services),
    ("SQL sunucusu ve veritabanı", create_database),
    ("Tablolar ve veriler", load_database),
    ("Site", create_site),
)


def main() -> int:
    try:
        account = az("account", "show")
    except SetupError as exc:
        print(exc if "bulunamadı" in str(exc) else "Azure'a giriş yapılmamış. Önce şunu çalıştırın: az login")
        return 1
    state = load_state()
    if not state["done"]:
        print(f"Abonelik: {account['name']}")
        print(f"'{GROUP}' grubunda Basic SQL veritabanı (ayda yaklaşık 5 dolar) ve ücretsiz (F1) bir web sitesi açılacak.")
        if input("Devam edilsin mi? (e/h): ").strip().lower() != "e":
            print("Hiçbir şey kurulmadı.")
            return 1
    try:
        for name, step in STEPS:
            if name in state["done"]:
                continue
            print(f"{name}...", flush=True)
            save_state(state)
            step(state)
            state["done"].append(name)
            save_state(state)
        print("Site dosyaları gönderiliyor (birkaç dakika sürebilir)...", flush=True)
        deploy_site(state)
    except (SetupError, pyodbc.Error) as exc:
        print(f"\nKurulum durdu: {exc}\n\nBiten adımlar kaydedildi, aynı komutla devam edebilirsiniz.")
        return 1
    link = f"https://{state['host']}/?anahtar={state['access_key']}"
    print("Sitenin açılması bekleniyor...", flush=True)
    opened = wait_for_site(link)
    print("\nSite açıldı." if opened else "\nSite henüz cevap vermiyor. Günlük için: "
          f"az webapp log tail --resource-group {GROUP} --name {state['app']}")
    print(f"\nPaylaşım linki:\n{link}")
    return 0 if opened else 1


if __name__ == "__main__":
    raise SystemExit(main())
