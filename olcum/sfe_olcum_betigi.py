# -*- coding: utf-8 -*-
"""
SFE (Subtitles for Everyone) - OCR hattı ölçüm betiği

Projedeki işleme adımları (HSV renk filtresi / gri eşik / adaptif eşik, Tesseract güven kapısı,
filter_ocr_text, SequenceMatcher benzerlik eşiği) sfe.py'deki mantıkla aynı biçimde yeniden
kullanılır. Ekran yakalama (mss) yerine sentetik altyazı kareleri kullanılır; çeviri servisi
çağrılmaz, yalnızca çağrı sayısı sayılır.

Kullanım:  python sfe_olcum_betigi.py [sonuc.json]
Gereksinimler: opencv-python, pytesseract, numpy, Pillow, psutil, Tesseract OCR (PATH'te)
Windows'ta Tesseract yolu: set TESSERACT_CMD="C:\\Program Files\\Tesseract-OCR\\tesseract.exe"
"""
import os, re, sys, json, time, random, statistics, platform
from difflib import SequenceMatcher
import numpy as np, cv2, pytesseract, psutil
from PIL import Image, ImageDraw, ImageFont, ImageFilter

if os.environ.get("TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]

# ---- config.ini varsayılanları (projedeki değerler) ----
CFG = dict(esik_degeri=150, otomatik_ters_cevirme=True, otomatik_ters_cevirme_esigi=127,
           h_lo=0, s_lo=0, v_lo=84, h_hi=180, s_hi=9, v_hi=255,
           kontrol_araligi=0.25, benzerlik=0.75, min_uzunluk=1, guven_esigi=70)
W, H = 1153, 122          # örnek tarama bölgesi boyutu (config.ini [Bolge])
MODES = ["gri_esik", "adaptif_esik", "renk_filtresi"]

SENTENCES = [
 "I think we should leave before it gets dark.", "Where did you put the keys?", "That is not what I meant at all.",
 "We have been waiting here for two hours.", "Please close the door behind you.", "Nobody knew the answer to that question.",
 "She said she would call me tomorrow.", "Can you hear that noise outside?", "It was the best summer of my life.",
 "Do not touch anything in this room.", "They are going to announce the winner soon.", "I have never seen anything like it.",
 "The train leaves at nine in the morning.", "Tell me what you saw last night.", "He opened the box and smiled.",
 "We need more time to finish the work.", "You can trust me, I promise.", "The weather is getting worse every hour.",
 "Why did you not tell me earlier?", "This road leads to the old village.", "Keep your voice down, they are listening.",
 "I will meet you at the station.", "It is hard to explain what happened.", "Everyone should be here by noon.",
 "Look at the sky, it is turning red.", "He was only trying to help us.", "There is a letter waiting for you.",
 "Let us start again from the beginning.", "We lost the signal a few minutes ago.", "Thank you for everything you have done.",
]
NEAR_PAIRS = [("Where are you going?", "Where are you going now?"), ("I know.", "I know!"),
              ("Come with me.", "Come with me, please."), ("It is over.", "It is not over."),
              ("Stay here.", "Stay right here."), ("Are you sure?", "Are you sure about this?")]

F_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
if not os.path.exists(F_BOLD):
    for c in ["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
        if os.path.exists(c): F_BOLD = c; break

def _bg(kind, rng):
    if kind == "duz_koyu":   return np.full((H, W, 3), (18, 18, 22), np.uint8)
    if kind == "duz_acik":   return np.full((H, W, 3), (232, 232, 226), np.uint8)
    if kind == "video_dokulu":
        x = np.linspace(0, 1, W)[None, :, None]; y = np.linspace(0, 1, H)[:, None, None]
        base = 60 + 70 * np.sin(6 * x + 2 * y) + 40 * np.cos(11 * y)
        img = np.clip(base + rng.normal(0, 14, (H, W, 1)), 0, 255)
        col = np.concatenate([img * 0.9, img * 1.0, img * 0.8], axis=2)
        return np.clip(col, 0, 255).astype(np.uint8)
    if kind == "parlak_karisik":
        x = np.linspace(0, 1, W)[None, :, None]
        base = 120 + 100 * np.sin(9 * x) * np.cos(7 * np.linspace(0, 1, H)[:, None, None])
        img = np.clip(base + rng.normal(0, 25, (H, W, 1)), 0, 255)
        return np.concatenate([img, img * 0.95, img * 0.85], axis=2).clip(0, 255).astype(np.uint8)
    if kind == "oyun_kutusu":
        b = _bg("video_dokulu", rng).astype(np.float32)
        b[14:H - 14, 20:W - 20] = b[14:H - 14, 20:W - 20] * 0.25 + 10
        return b.astype(np.uint8)
    raise ValueError(kind)

SCENARIOS = {  # ad -> (arka plan, yazı rengi, kontur)
 "duz_koyu":       ("duz_koyu", (255, 255, 255), None),
 "video_dokulu":   ("video_dokulu", (255, 255, 255), (0, 0, 0)),
 "duz_acik":       ("duz_acik", (20, 20, 20), None),
 "parlak_karisik": ("parlak_karisik", (255, 255, 255), None),
 "oyun_kutusu":    ("oyun_kutusu", (250, 250, 250), None),
}

def render(text, scen, seed=0, size=40):
    rng = np.random.default_rng(seed)
    bgk, fg, outline = SCENARIOS[scen]
    img = Image.fromarray(_bg(bgk, rng))
    d = ImageDraw.Draw(img); f = ImageFont.truetype(F_BOLD, size)
    tw = d.textlength(text, font=f); x = (W - tw) / 2; y = (H - size) / 2 - 4
    if outline:
        d.text((x, y), text, font=f, fill=fg, stroke_width=2, stroke_fill=outline)
    else:
        d.text((x, y), text, font=f, fill=fg)
    arr = np.array(img)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGRA)       # mss.grab çıktısı gibi BGRA

# ---- sfe.py ile aynı işleme adımları ----
def preprocess(img, mode, cfg=CFG):
    if mode == "renk_filtresi":
        hsv = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGRA2BGR), cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, np.array([cfg["h_lo"], cfg["s_lo"], cfg["v_lo"]]), np.array([cfg["h_hi"], cfg["s_hi"], cfg["v_hi"]]))
        return cv2.bitwise_not(mask)
    gri = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY); ters = False
    if cfg["otomatik_ters_cevirme"]:
        h, w = gri.shape; k = min(h, w) // 4
        m = np.mean([gri[0:k, 0:k], gri[0:k, w - k:w], gri[h - k:h, 0:k], gri[h - k:h, w - k:w]])
        ters = m > cfg["otomatik_ters_cevirme_esigi"]
    bt = cv2.THRESH_BINARY if ters else cv2.THRESH_BINARY_INV
    if mode == "adaptif_esik":
        kaynak = gri if ters else cv2.bitwise_not(gri)
        return cv2.adaptiveThreshold(kaynak, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
    _, out = cv2.threshold(gri, cfg["esik_degeri"], 255, bt)
    return out

def filter_ocr_text(text):
    cleaned = re.sub(r'[^a-zA-Z0-9\s\.\!\?\,\'\"]', '', text)
    cleaned = re.sub(r'(.)\1{2,}', r'\1\1', cleaned).strip()
    cleaned = re.sub(r'^\d+\s*', '', cleaned)
    if not cleaned: return None
    sp = sum(1 for c in cleaned if not c.isalnum() and not c.isspace())
    thr = 0.5 if len(cleaned) < 10 else 0.3
    if len(cleaned) > 0 and sp / len(cleaned) > thr: return None
    return cleaned

def ocr_stage(img_bin, cfg=CFG):
    """Döndürür: (metin|None, neden, ocr_süresi)"""
    t0 = time.perf_counter()
    data = pytesseract.image_to_data(img_bin, lang="eng", output_type=pytesseract.Output.DICT)
    dt = time.perf_counter() - t0
    valid = [c for c in data["conf"] if c > 0]
    if not valid: return None, "metin_yok", dt
    if sum(valid) / len(valid) < cfg["guven_esigi"]: return None, "dusuk_guven", dt
    raw = " ".join(t for t in data["text"] if t.strip()).strip().replace("\n", " ")
    f = filter_ocr_text(raw)
    if not f: return None, "filtre", dt
    return f, "ok", dt

def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
def cer(ref, hyp): return lev(ref, hyp) / max(1, len(ref))
def wer(ref, hyp):
    r, h = ref.split(), hyp.split()
    prev = list(range(len(h) + 1))
    for i, a in enumerate(r, 1):
        cur = [i]
        for j, b in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a != b)))
        prev = cur
    return prev[-1] / max(1, len(r))

def run_accuracy(n=len(SENTENCES)):
    res = {}
    for scen in SCENARIOS:
        for mode in MODES:
            ok = 0; cers = []; wers = []; exact = 0; reasons = {"metin_yok": 0, "dusuk_guven": 0, "filtre": 0}
            t_pre = []; t_ocr = []; t_flt = []
            for i, s in enumerate(SENTENCES[:n]):
                img = render(s, scen, seed=i)
                t0 = time.perf_counter(); b = preprocess(img, mode); t_pre.append(time.perf_counter() - t0)
                txt, why, dt = ocr_stage(b); t_ocr.append(dt)
                if txt is None: reasons[why] += 1; continue
                ok += 1; cers.append(cer(s, txt)); wers.append(wer(s, txt)); exact += (txt == s)
            res[f"{scen}|{mode}"] = dict(n=n, kabul=ok, kabul_orani=ok / n, cer=(statistics.mean(cers) if cers else None),
                wer=(statistics.mean(wers) if wers else None), tam_eslesme=exact, reddedilen=reasons,
                t_on_isleme_ms=1000 * statistics.mean(t_pre), t_ocr_ms=1000 * statistics.mean(t_ocr))
            print(scen, mode, res[f"{scen}|{mode}"]["kabul_orani"], res[f"{scen}|{mode}"]["cer"], flush=True)
    return res

def run_dedup(mode="gri_esik", scen="video_dokulu", scans=8):
    """Yinelenen metin tekilleştirme: her altyazı olayı için `scans` ardışık tarama (farklı gürültü)."""
    events = [(s, None) for s in SENTENCES[:14]]
    for a, b in NEAR_PAIRS: events += [(a, "near_a"), (b, "near_b")]
    obs = []          # (olay_no, gerçek_metin, OCR_metni|None)
    for ei, (s, _) in enumerate(events):
        for k in range(scans):
            img = render(s, scen, seed=1000 + ei * 17 + k)
            txt, why, _ = ocr_stage(preprocess(img, mode))
            obs.append((ei, s, txt))
    out = {}
    for thr in [0.5, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.01]:
        last = ""; calls = 0; missed_events = set(); sent = {}
        for ei, s, txt in obs:
            if not txt: continue
            if SequenceMatcher(None, txt, last).ratio() < thr:
                last = txt; calls += 1; sent[ei] = sent.get(ei, 0) + 1
        for ei, (s, _) in enumerate(events):
            if ei not in sent: missed_events.add(ei)
        out[str(thr)] = dict(cagri=calls, olay=len(events), tarama=len(obs), kacirilan_olay=len(missed_events),
                             olay_basina_cagri=calls / len(events))
    return out

FILTER_CASES = [  # (girdi, beklenen çıktı|None, açıklama)
 ("Hello world.", "Hello world.", "temiz cümle"),
 ("12 Hello there", "Hello there", "baştaki rakamlar silinir"),
 ("Heeeello friends", "Heello friends", "3+ tekrar 2'ye iner"),
 ("@@@ ### %%%", None, "yalnızca özel karakter"),
 ("", None, "boş metin"),
 ("Hi!!", "Hi!!", "kısa metinde noktalama toleransı"),
 ("a|b|c|d|e|f|g|h|i|j|k|l", "abcdefghijkl", "kontrol karakterleri temizlenir"),
 ("It's fine, really.", "It's fine, really.", "kesme işareti korunur"),
 ("??????????", None, "yalnızca noktalama"),
 ("Ünlü şarkı", "nl ark", "ASCII dışı harfler elenir (bilinen sınır)"),
 ("   spaced   out   ", "spaced  out", "kenar boşlukları kırpılır, 3+ tekrarlı boşluk 2'ye iner"),
 ("123", None, "yalnızca rakam"),
]
def run_filter_tests():
    rows = []
    for inp, exp, desc in FILTER_CASES:
        got = filter_ocr_text(inp); rows.append(dict(girdi=inp, beklenen=exp, sonuc=got, gecti=(got == exp), aciklama=desc))
    return rows

def run_similarity_tests():
    rows = []
    for a, b in NEAR_PAIRS + [("I will meet you at the station.", "We lost the signal a few minutes ago."),
                              ("Hello there.", "Hello there.")]:
        rows.append(dict(a=a, b=b, benzerlik=round(SequenceMatcher(None, a, b).ratio(), 3)))
    return rows

# ---- Tesseract alt süreçlerinin işlemci ve bellek kullanımı (Windows) ----
# pytesseract her OCR çağrısında ayrı bir tesseract.exe süreci açar; psutil.Process(os.getpid()) bu süreci
# kapsamaz. Süreç bittikten sonra tutamacı (handle) açık kaldığından süreler GetProcessTimes ile okunur.
TESS = dict(cpu_s=0.0, tepe_mb=0.0, surec=0)

def _tess_kaydet(proc):
    import ctypes
    from ctypes import wintypes
    h = wintypes.HANDLE(int(proc._handle))
    c, e, k, u = (wintypes.FILETIME() for _ in range(4))
    if ctypes.windll.kernel32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
        ft = lambda f: ((f.dwHighDateTime << 32) | f.dwLowDateTime) / 1e7
        TESS["cpu_s"] += ft(k) + ft(u); TESS["surec"] += 1
    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
    m = PMC(); m.cb = ctypes.sizeof(PMC)
    if ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(m), m.cb):
        TESS["tepe_mb"] = max(TESS["tepe_mb"], m.PeakWorkingSetSize / 1e6)

class _OlcenPopen(__import__("subprocess").Popen):
    def wait(self, *a, **k):
        r = super().wait(*a, **k)
        if os.name == "nt" and not getattr(self, "_sfe_olculdu", False):
            self._sfe_olculdu = True
            try: _tess_kaydet(self)
            except Exception: pass
        return r

def run_load_tam(seconds=20, interval=0.25, mode="renk_filtresi", scen="duz_koyu"):
    """run_load ile aynı döngü; işlemci kullanımına Tesseract alt süreçleri de dahil edilir."""
    import subprocess
    eski = pytesseract.pytesseract.subprocess.Popen
    pytesseract.pytesseract.subprocess.Popen = _OlcenPopen
    TESS.update(cpu_s=0.0, tepe_mb=0.0, surec=0)
    proc = psutil.Process(os.getpid()); t0p = sum(proc.cpu_times()[:2])
    try:
        r = run_load(seconds, interval, mode, scen)
    finally:
        pytesseract.pytesseract.subprocess.Popen = eski
    py_cpu = sum(proc.cpu_times()[:2]) - t0p
    r.update(python_cpu_s=py_cpu, tesseract_cpu_s=TESS["cpu_s"], tesseract_surec=TESS["surec"], tesseract_tepe_mb=TESS["tepe_mb"],
             toplam_cpu_yuzde_tek_cekirdek=100 * (py_cpu + TESS["cpu_s"]) / r["sure"],
             toplam_cpu_yuzde_tum_islemci=100 * (py_cpu + TESS["cpu_s"]) / r["sure"] / (os.cpu_count() or 1))
    return r

def run_bilesen_sayisi(n=len(SENTENCES)):
    """Uyarlamalı eşik çıktısındaki ayrık bileşen (leke) sayısının zemin türüne göre ortalaması."""
    res = {}
    for scen in SCENARIOS:
        say = []
        for i, s_ in enumerate(SENTENCES[:n]):
            b = preprocess(render(s_, scen, seed=i), "adaptif_esik")
            say.append(cv2.connectedComponents(255 - b)[0] - 1)
        res[scen] = dict(ortalama=statistics.mean(say), en_az=min(say), en_cok=max(say))
    return res

def run_load(seconds=20, interval=0.25, mode="renk_filtresi", scen="duz_koyu"):
    proc = psutil.Process(os.getpid()); img = render(SENTENCES[0], scen, seed=5)
    last = ""; cycle = []; t_end = time.time() + seconds; calls = 0
    proc.cpu_percent(None); psutil.cpu_percent(None); t_start = time.time(); rss = []
    while time.time() < t_end:
        t0 = time.perf_counter()
        b = preprocess(img, mode); txt, why, _ = ocr_stage(b)
        if txt and SequenceMatcher(None, txt, last).ratio() < CFG["benzerlik"]: last = txt; calls += 1
        cycle.append(time.perf_counter() - t0); rss.append(proc.memory_info().rss / 1e6)
        time.sleep(interval)
    el = time.time() - t_start
    return dict(aralik=interval, sure=el, tarama=len(cycle), ort_tarama_ms=1000 * statistics.mean(cycle),
                tarama_hizi=len(cycle) / el, cpu_yuzde=proc.cpu_percent(None), bellek_mb_ort=statistics.mean(rss), bellek_mb_maks=max(rss), cagri=calls)

if __name__ == "__main__":
    outp = sys.argv[1] if len(sys.argv) > 1 else "olcum_sonuclari.json"
    R = dict(ortam=dict(os=platform.platform(), python=platform.python_version(), cpu=platform.processor() or "bilinmiyor",
                        cekirdek=os.cpu_count(), opencv=cv2.__version__, tesseract=str(pytesseract.get_tesseract_version()),
                        bolge=f"{W}x{H}", ornek_sayisi=len(SENTENCES)))
    R["filtre_testleri"] = run_filter_tests(); R["benzerlik_testleri"] = run_similarity_tests()
    R["dogruluk"] = run_accuracy()
    R["tekillestirme"] = run_dedup()
    R["yuk"] = [run_load(20, iv) for iv in (0.1, 0.25, 0.5, 1.0)]
    json.dump(R, open(outp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("bitti ->", outp)
