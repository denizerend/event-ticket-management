"""Yönetici hesabı açar. Aynı e-postayla tekrar çalıştırılırsa o yöneticinin şifresini yeniler.

Çalıştırma: python yonetici_ekle.py            (bu bilgisayardaki veritabanı)
            python yonetici_ekle.py --azure    (azure_kur.py ile kurulan site)
"""
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))

import db  # noqa: E402


def main() -> int:
    if "--azure" in sys.argv[1:]:
        import azure_kur

        if not azure_kur.STATE_FILE.exists():
            print("Azure kurulumu bulunamadı. Önce şunu çalıştırın: python azure_kur.py")
            return 1
        os.environ.update(azure_kur.connection_env(azure_kur.load_state()))
    ad_soyad = input("Ad soyad: ")
    eposta = input("E-posta (giriş adı olacak): ")
    tel = input("Telefon (boş bırakılabilir): ")
    sifre = getpass.getpass("Şifre (en az 8 karakter, yazarken görünmez): ")
    if sifre != getpass.getpass("Şifre tekrar: "):
        print("Şifreler aynı değil, hesap kaydedilmedi.")
        return 1
    try:
        yeni = db.save_admin(ad_soyad, eposta, tel, sifre)
    except db.DatabaseRuleError as exc:
        print(f"Hesap kaydedilmedi: {exc}")
        return 1
    print("Yönetici hesabı açıldı." if yeni else "Bu yönetici zaten vardı, şifresi yenilendi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
