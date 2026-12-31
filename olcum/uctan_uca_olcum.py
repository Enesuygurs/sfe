# -*- coding: utf-8 -*-
"""
Bir SFE sürümünü gerçek ekranda uçtan uca ölçer: altyazı ekranda değiştikten kaç ms sonra çevirisi göründü,
kaç altyazı kaçtı, kaç çeviri çağrısı yapıldı, ne kadar işlemci harcandı?

Çeviri hizmeti sahtedir (sabit gecikme; ölçülen DeepL medyanına yakın), kota ve anahtar kullanılmaz. config.ini
okunsa bile ayarlar yalnızca bellekte değişir. Aynı betik 1.x ve 2.x klasörlerinde çalışır.

Kullanım:  python olcum/uctan_uca_olcum.py --kok <sfe klasörü> [--cikti dosya.json]
Ölçüm sırasında (yaklaşık 35 s) ekrandaki siyah altyazı şeridinin üzerine pencere getirmeyin.
"""
import argparse, json, os, runpy, statistics as st, subprocess, sys, tempfile, threading, time
from difflib import SequenceMatcher

BURASI = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, BURASI)
ap = argparse.ArgumentParser()
ap.add_argument("--kok", default=os.path.dirname(BURASI)); ap.add_argument("--cikti"); ap.add_argument("--goster")
ap.add_argument("--adet", type=int, default=15); ap.add_argument("--sure", type=float, default=2.0)
ap.add_argument("--gecikme", type=float, default=0.24)
ap.add_argument("--mod", default="renk_filtresi")
# 1.x bölge gölgesini kendi görüntüsünde de görür (beyaz 255 -> 115); varsayılan V alt sınırı 180 ile hiç metin okuyamaz
ap.add_argument("--v", type=int, default=84); ap.add_argument("--s", type=int, default=30)
a = ap.parse_args()
X, Y, W, H = 410, 900, 1100, 70
from sfe_olcum_betigi import NEAR_PAIRS, SENTENCES
# birbirine yakın cümleler de art arda gelir ("It is over." -> "It is not over.")
SIRA = (SENTENCES[:a.adet - 4] + list(NEAR_PAIRS[3]) + list(NEAR_PAIRS[0]))[:a.adet]

if a.goster:  # ayrı süreç: altyazıyı gösterir, her değişimin zamanını yazar
    import ctypes, tkinter as tk
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    r = tk.Tk(); r.overrideredirect(True); r.attributes("-topmost", True); r.geometry(f"{W}x{H}+{X}+{Y}"); r.configure(bg="black")
    l = tk.Label(r, fg="white", bg="black", font=("Arial", -38)); l.pack(expand=True); kayit = []
    def adim(i=0):
        if i == len(SIRA):
            l.config(text=""); r.update(); r.after(2500, r.destroy); return
        l.config(text=SIRA[i]); r.update(); kayit.append(time.time())
        with open(a.goster, "w") as f: json.dump(kayit, f)
        r.after(int(a.sure * 1000), adim, i + 1)
    r.after(4000, adim); r.mainloop(); sys.exit()

import psutil, pytesseract, deepl
import sfe_olcum_betigi as ob
pytesseract.pytesseract.subprocess.Popen = ob._OlcenPopen
if not os.environ.get("SFE_DATA_DIR"):
    os.environ["SFE_DATA_DIR"] = tempfile.mkdtemp(prefix="sfe_olcum_")
os.chdir(a.kok); sys.path.insert(0, os.path.abspath(a.kok))
CAGRI, GORULEN = [], {}
class SahteIstemci:
    def __init__(self, *k, **kw): pass
    def translate_text(self, metin, **kw):
        CAGRI.append(metin); time.sleep(a.gecikme); return type("Sonuc", (), {"text": "[TR] " + metin})
    def close(self): pass
deepl.Translator = deepl.DeepLClient = SahteIstemci
import config_manager as cm
TESS = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
cm.SETTINGS.update(tesseract_yolu=TESS, api_anahtari="sahte", top=Y, left=X, width=W, height=H, baslangicta_baslat=True,
                   ceviri_servis="deepl", isleme_modu=a.mod, ekran_ust_bosluk=300,
                   renk_alt_sinir_v=a.v, renk_ust_sinir_s=a.s,
                   tepside_baslat=True)  # 2.x: ana pencere kapalıyken ölçülür
cm.save_settings = lambda: None
if hasattr(cm, "FIRST_RUN"): cm.FIRST_RUN = False

def izle(sinif, islev, metinler):
    """Katman yeniden çizildikten hemen sonra ekrandaki metinlerin ilk görülme zamanını yazar."""
    eski = getattr(sinif, islev)
    def yeni(self, *k, **kw):
        s = eski(self, *k, **kw)
        for m in metinler(self): GORULEN.setdefault(m, time.time())
        return s
    setattr(sinif, islev, yeni)
if os.path.isdir("ui"):
    from ui.overlay import TranslationOverlay as T
    izle(T, "redraw", lambda s: s.texts)
else:
    import gui
    izle(gui.OverlayGUI, "update_display_loop", lambda s: [l.cget("text") for l in s.translation_labels])

def olcum():
    p = psutil.Process(); dosya = tempfile.mktemp(suffix=".json")
    g = subprocess.Popen([sys.executable, os.path.join(BURASI, "uctan_uca_olcum.py"), "--goster", dosya,
                          "--adet", str(a.adet), "--sure", str(a.sure)])
    while not os.path.exists(dosya): time.sleep(0.05)
    ob.TESS.update(cpu_s=0.0, tepe_mb=0.0, surec=0); c0 = sum(p.cpu_times()[:2]); t0 = time.time()
    time.sleep(a.sure * len(SIRA)); gecen = time.time() - t0
    cpu = sum(p.cpu_times()[:2]) - c0 + ob.TESS["cpu_s"]; bellek = p.memory_info().rss / 1e6; time.sleep(1.5)
    with open(dosya) as f: zaman = json.load(f)
    gecikme, kacan, birebir = [], [], 0
    for i, (c, t) in enumerate(zip(SIRA, zaman)):
        aday = [(SequenceMatcher(None, m[5:], c).ratio(), z, m[5:]) for m, z in GORULEN.items() if t <= z < t + a.sure + 1]
        iyi = max(aday, default=(0, 0, ""))
        if iyi[0] < 0.9 or (i and c in NEAR_PAIRS[3][1:] + NEAR_PAIRS[0][1:] and iyi[2] == SIRA[i - 1]): kacan.append(c); continue
        gecikme.append(1000 * (iyi[1] - t)); birebir += iyi[2] == c
    sonuc = dict(altyazi=len(SIRA), gosterilen=len(gecikme), kacan=kacan, birebir_okunan=birebir, ceviri_cagrisi=len(CAGRI),
                 gecikme_medyan_ms=round(st.median(gecikme)) if gecikme else None,
                 gecikme_maks_ms=round(max(gecikme)) if gecikme else None, sahte_hizmet_ms=1000 * a.gecikme,
                 islemci_yuzde_tek_cekirdek=round(100 * cpu / gecen, 1), tesseract_sureci=ob.TESS["surec"], bellek_mb=round(bellek))
    print(json.dumps(sonuc, ensure_ascii=False, indent=1), file=sys.__stdout__, flush=True)
    if a.cikti:
        with open(a.cikti, "w", encoding="utf-8") as f: json.dump(sonuc, f, ensure_ascii=False, indent=1)
    g.wait(); os._exit(0)

threading.Thread(target=olcum, daemon=True).start()
sys.stdout = open(os.devnull, "w", encoding="utf-8")  # 1.x her taramada konsola yazar
runpy.run_path("sfe.py", run_name="__main__")
