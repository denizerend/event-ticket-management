"""TICKIT örnek veri setinden sql/13_simulasyon.sql dosyasını üretir.

TICKIT, Amazon Redshift belgelerindeki hayali bilet satış sitesinin verisidir (2008 yılı, ABD şehirleri).
Etkinlik adı, haftanın günü, saati, bilet fiyatı ve satılan bilet sayısı veriden gelir. Şehir, mekan, hafta,
oturma düzeni ve müşteri rastgele seçilir. Sonuç bir simülasyondur, gerçek etkinlikleri göstermez.

Kaynak:   https://docs.aws.amazon.com/redshift/latest/dg/c_sampledb.html
Dosya:    https://docs.aws.amazon.com/redshift/latest/gsg/samples/tickitdb.zip (10,8 MB, projede tutulmaz)
Kullanım: python simulasyon/tickit_uret.py tickitdb.zip
"""
import random
import sys
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
SABLON = Path(__file__).with_name("simulasyon.sablon.sql")
CIKTI = KOK / "sql" / "13_simulasyon.sql"

rastgele = random.Random(2008)  # sabit tohum: her çalıştırma aynı dosyayı üretir

# TICKIT kategori numarası: (sitedeki kategori, en çok kaç etkinlik, süre dk, kapı dk, yaş sınırı)
KATEGORILER = {
    "9": ("Konser", 110, 150, 60, 13),
    "7": ("Tiyatro", 55, 135, 30, 13),
    "6": ("Müzikal", 41, 150, 45, 7),
    "8": ("Klasik Müzik ve Opera", 34, 180, 45, 7),
}
USD_CARPANI = 3          # verideki dolar fiyatı bu sayıyla çarpılıp en yakın 50 TL'ye yuvarlanır
TUKENEN_ORANI = 0.04     # en çok satan etkinliklerin bu kadarı tükenmiş sayılır
MUSTERI_SAYISI = 200
HAFTALAR = range(-8, 43)  # etkinlikler bugünden 8 hafta öncesi ile 42 hafta sonrası arasına dağıtılır
EN_AZ_SATIS = 5           # neredeyse hiç satmamış gösterimler (çoğu verinin ilk haftalarından) seçilmez

# Sanatçı adı olmayan kayıtlar ile hayatta olmayan veya dağılmış isimler kullanılmaz.
ATLA = set("""Aretha Franklin|B.B. King|Ben E. King|Burt Bacharach|Charlie Daniels Band|David Sanborn|Donna Summer|
Dickey Betts and Great Southern|Eddie Money|Etta James|George Jones|George Michael|Gordon Lightfoot|Isaac Hayes|Jerry Jeff Walker|
Jimmy Buffett|Joe Cocker|John Prine|Kenny Rogers|Loretta Lynn|Merle Haggard|Motorhead|Natalie Cole|Teena Marie|Tina Turner|Toby Keith|
Tom Petty and the Heartbreakers|Tony Bennett|Vicente Fernandez|Armando Manzanero|Allman Brothers Band|Led Zeppelin|Blues Brothers|
Linda Ronstadt|Neville Brothers|Stephenie Meyer|Teen Choice Awards|Tailgate 2008|Rock To Win At the DNC|American Idols Live|Nashville Star|
Country Thunder USA|Country Jam USA|Jamboree in the Hills|Crue Fest|Projekt Revolution|Vans Warped Tour|Lollapalooza|Bamboozle Left|
Hannah Montana|Monsters of Rock|Sunday in the Country|Voodoo Music Experience|Rock The Bayou|Rock the Bells|Soulfest|Calibash|Hippiefest|
70s Soul Jam|Danny Nova|Jesse Lacey|Live|Maze|War|Yaz|Return To Forever|The Rowdy Frynds Tour|
Zumanity|Blue Man Group How To Be A Megastar Tour|Counting Crows and Maroon 5|Reba and Kelly Clarkson|Robert Plant and Alison Krauss""".replace("\n", "").split("|"))

# Türkçede yerleşik adı olan eserler. Listede olmayanlar özgün adıyla kalır.
TURKCE = {
    "A Midsummer Night's Dream": "Bir Yaz Gecesi Rüyası", "A Tale of Two Cities": "İki Şehrin Hikayesi",
    "A Doll's House": "Nora: Bir Bebek Evi", "A Streetcar Named Desire": "Arzu Tramvayı", "A Christmas Carol": "Bir Noel Şarkısı",
    "A Man For All Seasons": "Her Devrin Adamı", "All My Sons": "Bütün Oğullarım", "As You Like It": "Nasıl Hoşunuza Giderse",
    "Endgame": "Oyun Sonu", "Iphigenia": "İphigenia", "Julius Caesar": "Jül Sezar", "King Lear": "Kral Lear",
    "Look Back in Anger": "Öfke", "Miss Julie": "Matmazel Julie", "Oedipus the King": "Kral Oidipus", "Our Town": "Bizim Şehir",
    "Rhinoceros": "Gergedanlar", "Romeo and Juliet": "Romeo ve Juliet", "The 39 Steps": "39 Basamak", "The Bacchae": "Bakkhalar",
    "The Caretaker": "Kapıcı", "The Caucasian Chalk Circle": "Kafkas Tebeşir Dairesi", "The Cherry Orchard": "Vişne Bahçesi",
    "The Frogs": "Kurbağalar", "The Glass Menagerie": "Sırça Hayvan Koleksiyonu", "The Homecoming": "Eve Dönüş",
    "The Seagull": "Martı", "The Tempest": "Fırtına", "To Be or Not To Be": "Olmak ya da Olmamak", "Uncle Vanya": "Vanya Dayı",
    "Waiting for Godot": "Godot'yu Beklerken", "Electra": "Elektra",
    "Rosencrantz and Guildenstern Are Dead": "Rosencrantz ve Guildenstern Öldüler",
    "Beatles LOVE": "The Beatles LOVE", "Billy Elliot the Musical": "Billy Elliot", "Fiddler on the Roof": "Damdaki Kemancı",
    "Les Miserables": "Sefiller", "Shrek the Musical": "Shrek Müzikali", "South Pacific": "Güney Pasifik",
    "The King and I": "Kral ve Ben", "The Lion King": "Aslan Kral", "The Little Mermaid": "Küçük Deniz Kızı",
    "The Phantom of the Opera": "Operadaki Hayalet", "Phantom of the Opera": "Operadaki Hayalet",
    "West Side Story": "Batı Yakasının Hikayesi", "Seven Brides for Seven Brothers": "Yedi Kardeşe Yedi Gelin",
    "White Christmas": "Beyaz Noel", "Mystere Cirque du Soleil": "Cirque du Soleil: Mystère", "O - Cirque du Soleil": "Cirque du Soleil: O",
    "Cavalleria Rusticana and Pagliacci": "Cavalleria Rusticana ve Palyaço", "Das Rheingold": "Ren Altını",
    "Die Walkure": "Valkürler", "Gotterdammerung": "Tanrıların Alacakaranlığı", "Eugene Onegin": "Yevgeni Onegin",
    "Il Trovatore": "İl Trovatore", "L Elisir d Amore": "Aşk İksiri", "La Boheme": "La Bohème",
    "La Cenerentola (Cinderella)": "Külkedisi (La Cenerentola)", "La Damnation de Faust": "Faust'un Lanetlenmesi",
    "Madama Butterfly": "Madam Butterfly", "Orfeo ed Euridice": "Orfeo ve Euridice", "Ring Cycle": "Nibelung Yüzüğü",
    "The Birds (Die Vogel)": "Kuşlar", "The Fly": "Sinek", "The Magic Flute": "Sihirli Flüt",
    "The Queen of Spades": "Maça Kızı", "Tristan und Isolde": "Tristan ve Isolde",
}

# Hayali mekanlar: her ilde bir sahne (koltuklu) ve bir konser salonu (tribün ile ayakta alan).
# İstanbul'da sahne eklenmez, 12 betiğindeki on üç Şehir Tiyatroları salonu kullanılır.
SEHIRLER = {
    "Adana": ("Seyhan Sahnesi", "Toros Konser Salonu"), "Ankara": ("Ankara Perde Sahnesi", "Bozkır Konser Salonu"),
    "Antalya": ("Falez Sahnesi", "Portakal Konser Salonu"), "Bursa": ("Yeşil Perde Sahnesi", "Uludağ Konser Salonu"),
    "Çanakkale": ("Boğaz Sahnesi", "Troya Konser Salonu"), "Denizli": ("Traverten Sahnesi", "Horoz Konser Salonu"),
    "Diyarbakır": ("Hevsel Sahnesi", "Surlar Konser Salonu"), "Erzurum": ("Palandöken Sahnesi", "Kar Tanesi Konser Salonu"),
    "Eskişehir": ("Porsuk Sahnesi", "Lületaşı Konser Salonu"), "Gaziantep": ("Zeugma Sahnesi", "Fıstık Konser Salonu"),
    "İstanbul": (None, "Yedi Tepe Konser Salonu"), "İzmir": ("Körfez Sahnesi", "İmbat Konser Salonu"),
    "Kayseri": ("Erciyes Sahnesi", "Pastırma Hanı Konser Salonu"), "Konya": ("Alaaddin Sahnesi", "Bozdağ Konser Salonu"),
    "Malatya": ("Beydağı Sahnesi", "Kayısı Konser Salonu"), "Mersin": ("Narenciye Sahnesi", "Akdeniz Konser Salonu"),
    "Muğla": ("Begonvil Sahnesi", "Gökova Konser Salonu"), "Samsun": ("Amazon Sahnesi", "Kızılırmak Konser Salonu"),
    "Trabzon": ("Boztepe Sahnesi", "Fırtına Konser Salonu"), "Van": ("Göl Sahnesi", "Akdamar Konser Salonu"),
}
ISTANBUL_SALONLARI = {
    "Fatih Reşat Nuri Sahnesi": 354, "Harbiye Muhsin Ertuğrul Sahnesi": 619, "Üsküdar Musahipzade Celal Sahnesi": 391,
    "Kağıthane Sadabad Sahnesi": 604, "Ümraniye Sahnesi": 430, "Gaziosmanpaşa Sahnesi": 272, "Kadıköy Haldun Taner Sahnesi": 331,
    "Üsküdar Kerem Yılmazer Sahnesi": 248, "Sultangazi Hoca Ahmet Yesevi Sahnesi": 642,
    "Müze Gazhane Prof. Dr. Sevda Şener Sahnesi": 317, "Müze Gazhane Meydan Sahne": 103,
    "Kağıthane Küçük Kemal Çocuk Tiyatrosu Sahnesi": 172, "Gaziosmanpaşa Ferih Egemen Çocuk Tiyatrosu Sahnesi": 306,
}
ORGANIZATORLER = ("Derya Güneş", "Onur Tekin", "Melis Acar", "Serkan Uysal")
ADLAR = """Ahmet Ali Aslı Aylin Barış Berk Beyza Burcu Can Cansu Cem Ceren Defne Derin Doruk Ece Efe Ege Elçin Emine Eylül Fatma Furkan
Gizem Gökhan Hakan Halil Hande İlker İpek Kemal Leyla Levent Merve Murat Nazlı Nehir Nil Ozan Ömer Pelin Pınar Rüya Seda Selim Sena Serdar
Sinem Tolga Tuna Umut Volkan Yasemin Yiğit Zeki""".split()
SOYADLAR = """Akın Aktaş Altun Ateş Avcı Aydemir Balcı Bayrak Bilgin Bozkurt Bulut Ceylan Çakır Çetin Çınar Demirel Duran Er Erdem Eren
Genç Gök Güler Gündüz Işık Kaplan Kara Karataş Keskin Korkmaz Kurt Özcan Özer Özkan Pekcan Sarı Sezer Şen Şimşek Taş Toprak Tunç Turan Uçar
Uslu Ünal Yavuz Yıldırım Yurt Zengin""".split()


def oku(arsiv: zipfile.ZipFile, ad: str, ayrac: str) -> list[list[str]]:
    return [s.split(ayrac) for s in arsiv.read(ad).decode("utf-8").splitlines() if s]


def metin(deger) -> str:
    return "NULL" if deger is None else "N'" + str(deger).replace("'", "''") + "'"


def ekle(tablo: str, satirlar: list[tuple]) -> str:
    """INSERT komutları. SQL Server tek komutta en çok 1000 satır kabul eder."""
    parcalar = []
    for i in range(0, len(satirlar), 900):
        degerler = ",\n".join("    (" + ", ".join(str(d) if isinstance(d, int) else metin(d) for d in s) + ")" for s in satirlar[i:i + 900])
        parcalar.append(f"INSERT INTO {tablo} VALUES\n{degerler};")
    return "\n".join(parcalar)


def blok(ad: str, ilk_sira: int, sira_sayisi: int, yan: int, orta: int, buyume: int) -> list[tuple]:
    """Bir bloğun sıraları: (blok, sıra, sol, orta, sağ, en geniş yan). Yanlar arkaya doğru genişler."""
    yanlar = [yan + i // buyume for i in range(sira_sayisi)]
    return [(ad, ilk_sira + i, y, orta, y, yanlar[-1]) for i, y in enumerate(yanlar)]


def mekanlari_uret() -> dict[str, dict]:
    mekanlar = {}
    for sehir, (sahne, konser) in SEHIRLER.items():
        if sahne:
            parter = blok("Parter", 1, rastgele.randint(7, 11), rastgele.randint(3, 5), rastgele.randint(6, 9), rastgele.randint(2, 3))
            balkon = blok("Balkon", 1, rastgele.randint(2, 3), rastgele.randint(4, 6), rastgele.randint(6, 9), 3)
            mekanlar[sahne] = {"sehir": sehir, "tur": "sahne", "sira": parter + balkon, "ayakta": 0}
        tribun = blok("Tribün", 1, rastgele.randint(4, 7), rastgele.randint(4, 7), rastgele.randint(10, 14), 2)
        mekanlar[konser] = {"sehir": sehir, "tur": "konser", "sira": tribun, "ayakta": rastgele.randrange(120, 281, 20)}
    for m in mekanlar.values():
        m["blok"] = defaultdict(int)
        for ad, _, sol, orta, sag, _ in m["sira"]:
            m["blok"][ad] += sol + orta + sag
        m["yeni"] = True
    for ad, koltuk in ISTANBUL_SALONLARI.items():
        mekanlar[ad] = {"sehir": "İstanbul", "tur": "sahne", "sira": [], "ayakta": 0, "blok": {"Salon": koltuk}, "yeni": False}
    return mekanlar


def bolumleri_uret(mekan: dict, fiyat: int) -> tuple[str, list[list]]:
    """(oturma düzeni, [[bölüm adı, koltuklu mu, fiyat, kontenjan]])"""
    ucuz = max(200, round(fiyat * 0.7 / 50) * 50)
    koltuklu = [[f"{ad} Numaralı", 1, ucuz if ad == "Balkon" else fiyat, adet] for ad, adet in mekan["blok"].items()]
    if mekan["tur"] == "sahne":
        return "NUMARALI", koltuklu
    if rastgele.random() < 0.65:
        return "KARMA", [["Sahne Önü Ayakta", 0, ucuz, mekan["ayakta"]]] + koltuklu
    on = mekan["ayakta"] * 3 // 10
    return "KONTENJAN", [["Sahne Önü Ayakta", 0, fiyat, on], ["Genel Giriş Ayakta", 0, ucuz, mekan["ayakta"] - on]]


def main(zip_yolu: str) -> None:
    with zipfile.ZipFile(zip_yolu) as arsiv:
        etkinlikler = oku(arsiv, "allevents_pipe.txt", "|")
        yerler = {y[0]: y for y in oku(arsiv, "venue_pipe.txt", "|")}
        satilan, tutar = defaultdict(int), defaultdict(float)
        for s in oku(arsiv, "sales_tab.txt", "\t"):
            satilan[s[4]] += int(s[6])
            tutar[s[4]] += float(s[7])

    gruplar = defaultdict(lambda: defaultdict(list))  # kategori -> ad -> gösterimler
    for e in etkinlikler:
        no, yer, kategori, _, kaynak_ad, _ = e
        ad = TURKCE.get(kaynak_ad, kaynak_ad)
        # Bazı etkinliklerin mekan kaydı dosyada yok, onlar da atlanır.
        if satilan[no] >= EN_AZ_SATIS and yer in yerler and kaynak_ad not in ATLA and len(ad) <= 50:
            gruplar[kategori][ad].append(e)

    mekanlar = mekanlari_uret()
    sehir_agirlik = [3 if s == "İstanbul" else 1 for s in SEHIRLER]
    secilen, dolu = [], set()
    for kategori, (kategori_ad, adet, sure, kapi, yas) in KATEGORILER.items():
        adlar = sorted(gruplar[kategori])
        for ad in rastgele.sample(adlar, min(adet, len(adlar))):
            no, yer, _, _, kaynak_ad, tarih = rastgele.choice(gruplar[kategori][ad])
            while True:  # aynı mekanda aynı güne iki etkinlik düşmesin
                sehir = rastgele.choices(list(SEHIRLER), sehir_agirlik)[0]
                tur = "konser" if kategori == "9" and rastgele.random() < 0.85 else "sahne"
                mekan = rastgele.choice([m for m, v in mekanlar.items() if v["sehir"] == sehir and v["tur"] == tur])
                hafta = rastgele.choice(HAFTALAR)
                gun = (mekan, hafta, date.fromisoformat(tarih[:10]).weekday())
                if gun not in dolu:
                    break
            dolu.add(gun)
            fiyat = min(2500, max(300, round(tutar[no] / satilan[no] * USD_CARPANI / 50) * 50))
            duzen, bolumler = bolumleri_uret(mekanlar[mekan], fiyat)
            secilen.append({"no": int(no), "ad": ad, "kategori": kategori_ad, "sehir": sehir, "mekan": mekan, "tarih": tarih, "hafta": hafta,
                            "sure": sure, "kapi": kapi, "yas": yas, "duzen": duzen, "bolumler": bolumler, "satilan": satilan[no],
                            "kaynak": (kaynak_ad, yerler[yer][1], f"{yerler[yer][2]}, {yerler[yer][3]}")})

    esik = sorted((e["satilan"] for e in secilen), reverse=True)[int(len(secilen) * TUKENEN_ORANI)]
    etkinlik_satir, bolum_satir = [], []
    for e in sorted(secilen, key=lambda e: e["no"]):
        etkinlik_satir.append((e["no"], e["ad"], e["kategori"], e["mekan"], e["sehir"], e["tarih"], e["hafta"], e["sure"], e["duzen"], e["yas"],
                               e["kapi"], rastgele.randrange(len(ORGANIZATORLER)), *e["kaynak"], e["satilan"]))
        toplam = sum(b[3] for b in e["bolumler"])
        for ad, koltuklu, fiyat, kontenjan in e["bolumler"]:
            adet = kontenjan if e["satilan"] > esik else min(kontenjan, round(e["satilan"] * kontenjan / toplam))
            bolum_satir.append((e["no"], ad, koltuklu, fiyat, kontenjan, adet))

    isimler = rastgele.sample([f"{a} {s}" for a in ADLAR for s in SOYADLAR], MUSTERI_SAYISI)
    yeni = [(ad, m) for ad, m in mekanlar.items() if m["yeni"]]
    parcalar = {
        "MEKAN": ekle("#Mekan", [(ad, m["sehir"], f"Merkez / {m['sehir']} (hayali mekan)", sum(m["blok"].values()) + m["ayakta"]) for ad, m in yeni]),
        "SIRA": ekle("#Sira", [(ad, *s) for ad, m in yeni for s in m["sira"]]),
        "KISI": ekle("#Kisi", [(i, ad, 1) for i, ad in enumerate(ORGANIZATORLER)] + [(i, ad, 0) for i, ad in enumerate(isimler)]),
        "ETKINLIK": ekle("#Etkinlik", etkinlik_satir),
        "BOLUM": ekle("#Bolum", bolum_satir),
    }
    sql = SABLON.read_text(encoding="utf-8")
    for ad, icerik in parcalar.items():
        assert sql.count(f"--{{{ad}}}") == 1
        sql = sql.replace(f"--{{{ad}}}", icerik)
    CIKTI.write_text(sql, encoding="utf-8", newline="\n")
    print(f"{CIKTI.name}: {len(secilen)} etkinlik, {len({e['sehir'] for e in secilen})} il, {len(yeni)} yeni mekan, "
          f"{sum(sum(m['blok'].values()) for _, m in yeni)} koltuk, {sum(b[5] for b in bolum_satir)} bilet, {CIKTI.stat().st_size // 1024} KB")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
