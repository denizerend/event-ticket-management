"""Doluluk tahmini modelini eğitir.

Girdi : veri/sehir_tiyatrolari.csv (İBB Açık Veri Portalı, Şehir Tiyatroları Veri Seti, CC BY 4.0)
Çıktı : app/doluluk_modeli.json          sitenin okuduğu model ve sınama sonuçları
        sql/12_gecmis_gosterimler.sql    aynı kayıtların veritabanına yüklenmesi

Çalıştırma: pip install -r requirements-dev.txt ve python model/doluluk_egit.py

Yöntem gradyan artırmadır: her biri küçük bir karar ağacı olan yüzlerce adım, bir öncekilerin
hatasını düzeltir. Sınama zaman sırasına göredir: model her sezonda yalnızca önceki sezonları görür.
"""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "app"))
import tahmin  # noqa: E402

BOS = 0.70  # salonun %70'inden azı dolduysa "boş kaldı" sayılır
SEZONLAR = [("2018-08", "2019-08"), ("2019-08", "2020-03-10"), ("2022-08", "2023-10")]


# ---------------------------------------------------------------- Veri

def veriyi_oku() -> pd.DataFrame:
    d = pd.read_csv(KOK / "veri" / "sehir_tiyatrolari.csv")
    d["tarih"] = pd.to_datetime(d.PLAY_DATE.str[:19]) + pd.Timedelta(hours=3)  # dosyadaki saatler UTC
    d["oyun"] = d.PLAY_NAME.str.split().str.join(" ")
    d["salon"] = d.THEATER_NAME.str.strip().str.replace("Celãl", "Celal")
    d["tur"] = d.PLAY_CATEGORY.replace({"Gençlik Oyunu": "Yetişkin"})
    d["seyirci"] = d.NUMBER_OF_AUDIENCE.astype(int)
    d = d.drop_duplicates(["tarih", "oyun", "salon"])
    d = d[d.groupby("salon").salon.transform("size") >= 100].sort_values(["tarih", "salon", "oyun"])

    # Doluluğa bakmadan, yalnızca tarih ve kayıt kurallarıyla ayıklanır. Sıra önemlidir: son yazan kalır.
    d["neden"] = None
    d.loc[d.IS_GUEST_PLAY == 1, "neden"] = "Misafir oyun"
    d.loc[d.groupby(["salon", "tarih"]).oyun.transform("size") > 1, "neden"] = "Aynı salon ve saatte iki oyun"
    d.loc[(d.tarih >= "2023-02-06") & (d.tarih < "2023-03-01"), "neden"] = "Deprem dönemi"
    d.loc[(d.tarih >= "2020-03-10") & (d.tarih < "2022-03-01"), "neden"] = "Salgın dönemi"
    return d.reset_index(drop=True)


def egitim_verisi(d: pd.DataFrame) -> pd.DataFrame:
    e = d[d.neden.isna()].copy()
    e = e[e.groupby("salon").salon.transform("size") >= 60]
    # Dosyada kapasite yok: salonun en kalabalık gösterimleri (%98'lik dilim) dolu kabul edilir.
    e["y"] = (e.seyirci / e.groupby("salon").seyirci.transform(lambda s: s.quantile(0.98))).clip(upper=1)
    e["bos"] = (e.y < BOS).astype(float)
    return e.reset_index(drop=True)


# ---------------------------------------------------------------- Model

class GradyanArtirma:
    def __init__(self, kayip, tohum, adim=250, hiz=0.05, derinlik=3, en_az=60, ceza=5.0):
        self.kayip, self.tohum, self.adim, self.hiz = kayip, tohum, adim, hiz
        self.derinlik, self.en_az, self.ceza = derinlik, en_az, ceza

    def egit(self, X, y):
        rast = np.random.default_rng(self.tohum)
        self.esik = [np.unique(np.quantile(X[:, j], np.linspace(0, 1, 33)[1:-1])) for j in range(X.shape[1])]
        B = np.column_stack([np.searchsorted(k, X[:, j]) for j, k in enumerate(self.esik)])
        self.taban = float(y.mean() if self.kayip == "kare" else np.median(y))
        f, self.agaclar = np.full(len(y), self.taban), []
        for _ in range(self.adim):
            artik = y - f
            egim = artik if self.kayip == "kare" else np.sign(artik) / 2
            satir = np.flatnonzero(rast.random(len(y)) < 0.7)
            sutun = np.flatnonzero(rast.random(X.shape[1]) < 0.7)
            agac = []
            self._dallan(B, egim, artik, satir, sutun, 0, agac)
            self.agaclar.append(agac)
            f += self._uygula(agac, B)
        return self

    def _dallan(self, B, egim, artik, satir, sutun, derinlik, agac):
        yer, n, G = len(agac), len(satir), egim[satir].sum()
        agac.append(None)
        en_iyi = (1e-9, None, None)
        if derinlik < self.derinlik and n >= 2 * self.en_az:
            for j in sutun:
                kutu, m = B[satir, j], len(self.esik[j]) + 1
                adet = np.cumsum(np.bincount(kutu, minlength=m))[:-1]
                g = np.cumsum(np.bincount(kutu, egim[satir], minlength=m))[:-1]
                uygun = (adet >= self.en_az) & (n - adet >= self.en_az)
                if uygun.any():
                    kazanc = g**2 / (adet + self.ceza) + (G - g) ** 2 / (n - adet + self.ceza) - G**2 / (n + self.ceza)
                    kazanc[~uygun] = -1
                    a = int(kazanc.argmax())
                    if kazanc[a] > en_iyi[0]:
                        en_iyi = (kazanc[a], int(j), a)
        _, j, a = en_iyi
        if j is None:
            deger = G / (n + self.ceza) if self.kayip == "kare" else np.median(artik[satir])
            agac[yer] = [float(deger) * self.hiz]
        else:
            sol = B[satir, j] <= a
            s = self._dallan(B, egim, artik, satir[sol], sutun, derinlik + 1, agac)
            r = self._dallan(B, egim, artik, satir[~sol], sutun, derinlik + 1, agac)
            agac[yer] = [j, a, s, r]
        return yer

    @staticmethod
    def _uygula(agac, B):
        cikti, kuyruk = np.zeros(len(B)), [(0, np.arange(len(B)))]
        while kuyruk:
            i, satir = kuyruk.pop()
            if len(agac[i]) == 1:
                cikti[satir] = agac[i][0]
            else:
                j, a, s, r = agac[i]
                sol = B[satir, j] <= a
                kuyruk += [(s, satir[sol]), (r, satir[~sol])]
        return cikti

    def tahmin(self, X):
        B = np.column_stack([np.searchsorted(k, X[:, j]) for j, k in enumerate(self.esik)])
        return self.taban + sum(self._uygula(a, B) for a in self.agaclar)


def orman(modeller) -> dict:
    """Aynı işi farklı rastgelelikle öğrenen modellerin ortalaması, sitenin okuyacağı biçimde."""
    k = len(modeller)
    agaclar = [
        [[round(d[0] / k, 7)] if len(d) == 1 else [d[0], round(float(m.esik[d[0]][d[1]]), 6), d[2], d[3]] for d in a]
        for m in modeller for a in m.agaclar
    ]
    return {"taban": sum(m.taban for m in modeller) / k, "agac": agaclar}


# ---------------------------------------------------------------- Eğitim ve sınama

def salon_tablosu(e: pd.DataFrame) -> pd.DataFrame:
    """Salon ve türün geçmişi. Az kayıtlı olanlar genel orana yaklaştırılır (20 kayıt ağırlığında)."""
    t = e.groupby(["salon", "tur"]).agg(adet=("y", "size"), bos=("bos", "sum"), ortanca=("y", "median"))
    t["risk"] = (t.bos + 20 * e.bos.mean()) / (t.adet + 20)
    return t


def bak(tablo, d, sutun, yoksa):
    return tablo[sutun].reindex(pd.MultiIndex.from_frame(d[["salon", "tur"]])).fillna(yoksa).to_numpy()


def matris(d, risk):
    return np.array([tahmin.ozellikler(t.to_pydatetime(), u, r) for t, u, r in zip(d.tarih, d.tur, risk)], float)


def egit(e):
    # Satır, kendi sonucunu salon özetinden görmesin diye özet diğer dört parçadan hesaplanır.
    parca, risk = np.random.default_rng(0).integers(0, 5, len(e)), np.zeros(len(e))
    for i in range(5):
        risk[parca == i] = bak(salon_tablosu(e[parca != i]), e[parca == i], "risk", e.bos.mean())
    X = matris(e, risk)
    return ([GradyanArtirma("kare", s).egit(X, e.bos.to_numpy()) for s in range(3)],
            [GradyanArtirma("mutlak", s).egit(X, e.y.to_numpy()) for s in range(3)])


def auc(puan, gercek):
    sira, a = pd.Series(puan).rank().to_numpy(), gercek.sum()
    return (sira[gercek].sum() - a * (a + 1) / 2) / (a * (len(gercek) - a))


def sina(e):
    parcalar = []
    for bas, bit in SEZONLAR:
        once, s = e[e.tarih < bas], e[(e.tarih >= bas) & (e.tarih < bit)].copy()
        s = s[s.salon.isin(once.salon.value_counts().loc[lambda v: v >= 40].index)]
        tablo, (risk_m, dol_m) = salon_tablosu(once), egit(once)
        s["r0"], s["m0"] = bak(tablo, s, "risk", once.bos.mean()), bak(tablo, s, "ortanca", once.y.median())
        X = matris(s, s.r0)
        s["r"] = (np.clip(np.mean([m.tahmin(X) for m in risk_m], 0), 0, 1) + s.r0) / 2
        s["p"] = (np.clip(np.mean([m.tahmin(X) for m in dol_m], 0), 0, 1) + s.m0) / 2
        s["sabit"] = once.y.median()
        b = s.bos.to_numpy() > 0
        print(f"{bas[:4]}-{int(bas[2:4]) + 1}: eğitim {len(once)}, sınama {len(s)} | doluluk hatası model {100 * (s.p - s.y).abs().mean():.1f}, "
              f"salon geçmişi {100 * (s.m0 - s.y).abs().mean():.1f}, tek sayı {100 * (s.sabit - s.y).abs().mean():.1f} | "
              f"riski ayırma model {auc(s.r, b):.3f}, salon geçmişi {auc(s.r0, b):.3f}")
        parcalar.append(s)
    s = pd.concat(parcalar)
    seviye = s.r.map(tahmin.risk_seviyesi)
    sonuc = {
        "gosterim": len(s),
        "hata": round(100 * (s.p - s.y).abs().mean(), 1),
        "hata_tek_sayi": round(100 * (s.sabit - s.y).abs().mean(), 1),
        "seviye": {k: {"adet": int((seviye == k).sum()), "bos_yuzde": round(100 * s.bos[seviye == k].mean())}
                   for k in ("Düşük", "Orta", "Yüksek")},
    }
    print("Üç sezon birlikte:", json.dumps(sonuc, ensure_ascii=False))
    return sonuc


def yeni_salon_parcasi(once_ve_sonra):
    once, s = once_ve_sonra
    X, Xs = (matris(d, np.zeros(len(d))) for d in (once, s))  # salonun geçmişi bilinmiyor
    s = s.assign(sabit=once.y.median())
    for sutun, kayip, y in (("r", "kare", once.bos), ("p", "mutlak", once.y)):
        s[sutun] = np.clip(np.mean([GradyanArtirma(kayip, t).egit(X, y.to_numpy()).tahmin(Xs) for t in range(3)], 0), 0, 1)
    return s


def yeni_salon_sina(e):
    """Hiç geçmişi olmayan salona genel tahmin verilebilir mi? Her salon sırayla tamamen dışarıda bırakılır;
    model onu yalnızca diğer salonların önceki sezonlarından tahmin eder."""
    isler = []
    for bas, bit in SEZONLAR:
        for salon in e.salon.unique():
            s = e[(e.tarih >= bas) & (e.tarih < bit) & (e.salon == salon)]
            if len(s) >= 10:
                isler.append((e[(e.tarih < bas) & (e.salon != salon)], s))
    with ProcessPoolExecutor(4) as havuz:
        s = pd.concat(havuz.map(yeni_salon_parcasi, isler))
    salon_bos = 100 * s.groupby("salon").bos.mean()
    sonuc = {
        "gosterim": len(s),
        "hata": round(100 * (s.p - s.y).abs().mean(), 1),
        "hata_tek_sayi": round(100 * (s.sabit - s.y).abs().mean(), 1),
        "dusuk_bos_yuzde": round(100 * s.bos[s.r.map(tahmin.risk_seviyesi) == "Düşük"].mean()),
        "en_az_bos": round(salon_bos.min()),
        "en_cok_bos": round(salon_bos.max()),
    }
    print("Geçmişi olmayan salon:", json.dumps(sonuc, ensure_ascii=False))
    return sonuc


# ---------------------------------------------------------------- Çıktılar

def model_dosyasi(e, sinama):
    risk_m, dol_m = egit(e)
    salon: dict = {}
    for (s, t), v in salon_tablosu(e).iterrows():
        salon.setdefault(s, {})[t] = {"adet": int(v.adet), "risk": round(v.risk, 5), "ortanca": round(v.ortanca, 5)}
    veri = {"egitim_sayisi": len(e), "ilk_yil": int(e.tarih.min().year), "son_yil": int(e.tarih.max().year),
            "sinama": sinama, "salon": salon, "risk": orman(risk_m), "doluluk": orman(dol_m)}
    tahmin.MODEL_FILE.write_text(json.dumps(veri, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # Sitenin saf Python hesabı ile eğitimdeki hesap aynı sonucu vermeli.
    tahmin.model.cache_clear()
    o = e.sample(200, random_state=1)
    X = matris(o, bak(salon_tablosu(e), o, "risk", 0))
    fark = np.abs(np.mean([m.tahmin(X) for m in risk_m], 0) - [tahmin.agaclari_topla(veri["risk"], list(x)) for x in X]).max()
    assert fark < 1e-3, fark


def sql_dosyasi(d, e):
    q = lambda s: "N'" + s.replace("'", "''") + "'"
    salonlar = list(e.salon.value_counts().index)
    d = d[d.salon.isin(salonlar)]
    oyunlar = list(d[["oyun", "tur"]].drop_duplicates().itertuples(index=False, name=None))
    nedenler = sorted(d.neden.dropna().unique())
    no = {o: i for i, o in enumerate(oyunlar, 1)}
    kapasite = d.groupby("salon").seyirci.max()

    def blok(tablo, satirlar):
        return "\n".join(f"INSERT INTO {tablo} VALUES\n" + ",\n".join(satirlar[i:i + 900]) + ";\nGO"
                         for i in range(0, len(satirlar), 900))

    def dar(satirlar, n=6):  # kısa satırları yan yana yazar
        return [",".join(satirlar[i:i + n]) for i in range(0, len(satirlar), n)]

    kayitlar = [f"({salonlar.index(r.salon) + 1},{no[(r.oyun, r.tur)]},'{r.tarih:%Y%m%d %H:%M}',{r.seyirci},"
                f"{nedenler.index(r.neden) + 1 if r.neden else 'NULL'})" for r in d.itertuples()]
    kayit_sql = "\n".join("INSERT INTO #Kayit VALUES\n" + ",\n".join(dar(kayitlar[i:i + 900])) + ";\nGO"
                          for i in range(0, len(kayitlar), 900))
    sablon = (KOK / "model" / "gecmis_gosterimler.sablon.sql").read_text(encoding="utf-8")
    metin = (sablon
             .replace("--{SALON}", blok("#Salon", [f"({i},{q(s)},{q(s.split()[0] if not s.startswith('Müze') else 'Kadıköy')},{kapasite[s]})"
                                                   for i, s in enumerate(salonlar, 1)]))
             .replace("--{NEDEN}", blok("#Neden", [f"({i},{q(s)})" for i, s in enumerate(nedenler, 1)]))
             .replace("--{OYUN}", blok("#Oyun", [f"({i},{q(o)},{q(t)})" for (o, t), i in no.items()]))
             .replace("--{KAYIT}", kayit_sql))
    (KOK / "sql" / "12_gecmis_gosterimler.sql").write_text(metin, encoding="utf-8", newline="\n")
    print(f"SQL: {len(salonlar)} salon, {len(oyunlar)} oyun, {len(kayitlar)} gösterim ({len(e)} tanesi eğitimde)")


if __name__ == "__main__":
    ham = veriyi_oku()
    temiz = egitim_verisi(ham)
    print(ham.neden.fillna("Kullanılan").value_counts().to_string())
    model_dosyasi(temiz, {**sina(temiz), "yeni_salon": yeni_salon_sina(temiz)})
    sql_dosyasi(ham, temiz)
