# -*- coding: utf-8 -*-
"""
Eski (1.x) ve yeni (2.x) OCR hattını aynı sentetik karelerde karşılaştırır.

Eski hat, sfe_olcum_betigi.py içindeki adımlardır (her okumada tesseract.exe açılır). Yeni hat, uygulamanın
kullandığı core.ocr.Reader sınıfıdır. Çeviri hizmeti çağrılmaz, config.ini okunmaz.

Kullanım (sfe klasöründen):
  python olcum/karsilastirma.py dogruluk [--grup temel|renkli|kucuk|noktalama] [--cikti dosya.json]
  python olcum/karsilastirma.py sure          # yalnızca süre; bilgisayar boştayken çalıştırın
  python olcum/karsilastirma.py tekillestirme
"""
import argparse, json, os, statistics as st, sys, tempfile, time

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [KOK, os.path.join(KOK, "olcum")]
os.environ.setdefault("SFE_DATA_DIR", tempfile.mkdtemp(prefix="sfe_olcum_"))  # gerçek config.ini'ye dokunma
from core.winapi import find_tesseract
TESS = os.environ.setdefault("TESSERACT_CMD", find_tesseract())
import sfe_olcum_betigi as eski
from config_manager import DEFAULTS
from core import imaging
from core.ocr import Reader
from core.textutil import is_same

ORTAK = dict(DEFAULTS, tesseract_yolu=TESS, renk_alt_sinir_v=84, renk_ust_sinir_s=9)  # eski betikteki filtre
NOKTALAMA = ["It costs 1000 gold coins.", "2 hours later, he came back.", "He is a well-known doctor.",
             "Listen to me: run!", "Room 100 is on the left.", "It is 9:30 already.", "Wait... what was that?",
             "She paid 50% of it.", "Half-brother, not brother.", "10 years ago we were friends."]
RENKLER = {"sari": (255, 220, 40), "camgobegi": (60, 230, 230), "yesil": (90, 230, 90), "turuncu": (255, 150, 30)}


def olc(cumleler, cizim, modlar=("renk_filtresi", "otomatik")):
    """cizim(cümle, i) -> BGRA kare. Her hat için kabul sayısı, karakter hata oranı ve birebir eşleşme."""
    okuyucu, sonuc = Reader(os.environ["SFE_DATA_DIR"]), {}
    kareler = [cizim(c, i) for i, c in enumerate(cumleler)]
    def ozet(metinler):
        # reddedilen satırın tamamı kayıp sayılır (hata = 1)
        hata = [eski.cer(c, m) if m else 1.0 for c, m in zip(cumleler, metinler)]
        return dict(n=len(metinler), kabul=sum(bool(m) for m in metinler), hata=round(st.mean(hata), 4),
                    birebir=sum(m == c for c, m in zip(cumleler, metinler)))
    sonuc["eski_renk"] = ozet([eski.ocr_stage(eski.preprocess(k, "renk_filtresi"))[0] for k in kareler])
    for mod in modlar:
        s = dict(ORTAK, isleme_modu=mod)
        sonuc["yeni_" + mod] = ozet([okuyucu.read(k, s).text for k in kareler])
    return sonuc


def dogruluk(grup):
    if grup == "temel":
        return {sc: olc(eski.SENTENCES, lambda c, i, sc=sc: eski.render(c, sc, seed=i)) for sc in eski.SCENARIOS}
    if grup == "noktalama":
        return {"noktalama": olc(NOKTALAMA, lambda c, i: eski.render(c, "duz_koyu", seed=i))}
    if grup == "renkli":
        def renkli(c, i, rgb):
            eski.SCENARIOS["renkli"] = ("oyun_kutusu", rgb, None)
            return eski.render(c, "renkli", seed=i)
        return {ad: olc(eski.SENTENCES[:15], lambda c, i, rgb=rgb: renkli(c, i, rgb)) for ad, rgb in RENKLER.items()}
    eski.W, eski.H = 700, 60
    return {f"{b} piksel": olc(eski.SENTENCES, lambda c, i, b=b: eski.render(c, "oyun_kutusu", seed=i, size=b),
                               ("renk_filtresi",)) for b in (11, 12, 14)}


def sure():
    kareler = [eski.render(c, "duz_koyu", seed=i) for i, c in enumerate(eski.SENTENCES)]
    s, okuyucu = dict(ORTAK), Reader(os.environ["SFE_DATA_DIR"])
    okuyucu.read(kareler[0], s); eski.ocr_stage(eski.preprocess(kareler[0], "renk_filtresi"))  # ısınma
    def ms(f):
        t = []
        for k in kareler:
            t0 = time.perf_counter(); f(k); t.append(1000 * (time.perf_counter() - t0))
        return dict(n=len(t), medyan=round(st.median(t), 2), ort=round(st.mean(t), 2), maks=round(max(t), 2))
    imza = [okuyucu.signature(k, s) for k in kareler]
    return dict(motor=okuyucu.engine_name,
                eski_tarama_ms=ms(lambda k: eski.ocr_stage(eski.preprocess(k, "renk_filtresi"))),
                yeni_tarama_ms=ms(lambda k: okuyucu.read(k, s)),
                yeni_degismeyen_kare_ms=ms(lambda k: imaging.looks_unchanged(imza[0], okuyucu.signature(k, s))))


def tekillestirme(tarama=5):
    """Gürültülü zeminde her altyazının art arda taranması: kaç çeviri çağrısı yapılıyor, kaç altyazı kaçıyor?"""
    olaylar = eski.SENTENCES[:8] + [c for cift in eski.NEAR_PAIRS for c in cift]
    s, okuyucu = dict(ORTAK), Reader(os.environ["SFE_DATA_DIR"])
    def say(okumalar, ayni):
        son, cagri, gorulen = "", 0, set()
        for i, m in okumalar:
            if m and not ayni(m, son):
                son = m; cagri += 1; gorulen.add(i)
        return dict(altyazi=len(olaylar), tarama=len(okumalar), ceviri_cagrisi=cagri,
                    kacirilan=[olaylar[i] for i in range(len(olaylar)) if i not in gorulen])
    kare = [(i, eski.render(c, "video_dokulu", seed=1000 + i * 17 + k)) for i, c in enumerate(olaylar) for k in range(tarama)]
    e = [(i, eski.ocr_stage(eski.preprocess(k, "renk_filtresi"))[0]) for i, k in kare]
    y, onceki, okuma, atlanan = [], None, None, 0
    for i, k in kare:
        im = okuyucu.signature(k, s)
        if imaging.looks_unchanged(onceki, im): atlanan += 1
        else: onceki, okuma = im, okuyucu.read(k, s).text
        y.append((i, okuma))
    return dict(eski=say(e, lambda a, b: eski.SequenceMatcher(None, a, b).ratio() >= 0.8),
                yeni=dict(say(y, lambda a, b: is_same(a, b, 0.8)), ocr_atlanan_kare=atlanan))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("olcum", choices=("dogruluk", "sure", "tekillestirme"))
    ap.add_argument("--grup", default="temel", choices=("temel", "renkli", "kucuk", "noktalama")); ap.add_argument("--cikti")
    a = ap.parse_args()
    r = dogruluk(a.grup) if a.olcum == "dogruluk" else globals()[a.olcum]()
    print(json.dumps(r, ensure_ascii=False, indent=1))
    if a.cikti:
        with open(a.cikti, "w", encoding="utf-8") as f: json.dump(r, f, ensure_ascii=False, indent=1)
