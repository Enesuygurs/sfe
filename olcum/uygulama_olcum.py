# -*- coding: utf-8 -*-
"""
Gerçek uygulamanın (sfe.py) kaynak kullanımını ölçer.

Uygulama olduğu gibi çalıştırılır: ekran yakalama, ön işleme, Tesseract, DeepL çevirisi, ileti
kuyruğu ve çeviri katmanı gerçek bileşenlerdir. Ölçüm için yalnızca bellekteki ayarlar
değiştirilir (tarama bölgesi, başlangıçta başlatma, kontrol aralığı, ön işleme modu); config.ini
dosyasına yazılmaz, API anahtarı okunmaz ve sonuç dosyasına yazılmaz.

Ölçülenler (ısınma süresinden sonraki pencere için):
  - Python sürecinin ve her OCR çağrısında açılan Tesseract süreçlerinin işlemci süresi
  - Python sürecinin belleği (ortalama/en yüksek), Tesseract sürecinin en yüksek belleği
  - OCR çağrısı sayısı ve süresi, çeviri çağrısı sayısı ve süresi
İşlemci, `--cekirdek` ile sınırlandırılabilir; alt süreçler (Tesseract) aynı sınırı devralır:
  tum : tüm mantıksal işlemciler
  eN  : yalnızca N adet verimlilik çekirdeği (Intel hibrit işlemcilerde E-core)

Kullanım (sfe klasöründen, önce altyazi_gosterici.py çalıştırılır):
  python olcum/uygulama_olcum.py --cekirdek e2 --isinma 8 --sure 60 --cikti olcum/uygulama_e2.json
"""
import argparse, ctypes, json, os, platform, runpy, statistics, sys, threading, time, types
from ctypes import wintypes

import psutil

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ap = argparse.ArgumentParser()
ap.add_argument("--cekirdek", default="tum")
ap.add_argument("--isinma", type=float, default=8)
ap.add_argument("--sure", type=float, default=60)
ap.add_argument("--aralik", type=float, default=0.25)
ap.add_argument("--bolge", default="410,950,1100,70")
ap.add_argument("--cikti", default="uygulama_olcum.json")
a = ap.parse_args()


def verimlilik_cekirdekleri():
    """Windows'ta EfficiencyClass değeri en düşük çekirdeklerin mantıksal işlemci numaraları."""
    k32 = ctypes.windll.kernel32
    n = wintypes.DWORD(0)
    k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(n))
    buf = ctypes.create_string_buffer(n.value)
    assert k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(n))
    cekirdekler, off = [], 0
    while off < n.value:
        size = int.from_bytes(buf[off + 4:off + 8], "little")
        sinif = buf[off + 9][0] if isinstance(buf[off + 9], bytes) else buf[off + 9]
        maske = int.from_bytes(buf[off + 32:off + 40], "little")
        cekirdekler.append((sinif, [i for i in range(64) if maske >> i & 1]))
        off += size
    en_dusuk = min(s for s, _ in cekirdekler)
    if en_dusuk == max(s for s, _ in cekirdekler):
        raise SystemExit("Bu işlemcide verimlilik çekirdeği yok.")
    # her E-çekirdekten bir mantıksal işlemci
    return [m[0] for s, m in cekirdekler if s == en_dusuk]


proc = psutil.Process()
if a.cekirdek == "tum":
    proc.cpu_affinity(list(range(psutil.cpu_count())))
elif a.cekirdek.startswith("e"):
    proc.cpu_affinity(verimlilik_cekirdekleri()[:int(a.cekirdek[1:])])
else:
    raise SystemExit("--cekirdek: tum | eN")

# googletrans yalnızca Google seçildiğinde kullanılır; kurulu değilse yer tutucu yeterlidir.
try:
    import googletrans  # noqa: F401
except ImportError:
    sys.modules["googletrans"] = types.ModuleType("googletrans")

import pytesseract, deepl
import sfe_olcum_betigi as ob

# ölçüm kancaları
OLC = dict(acik=False, ocr=[], ceviri=[], rss=[])
_ocr = pytesseract.image_to_data
def _olcen_ocr(*k, **kw):
    t = time.perf_counter(); r = _ocr(*k, **kw)
    if OLC["acik"]: OLC["ocr"].append(time.perf_counter() - t)
    return r
pytesseract.image_to_data = _olcen_ocr
pytesseract.pytesseract.subprocess.Popen = ob._OlcenPopen
# deepl 2.x sınıfın adını değiştirdi; betik iki sürümle de çalışır
_Istemci = getattr(deepl, "Translator", None) or deepl.DeepLClient
_cev = _Istemci.translate_text
def _olcen_ceviri(self, *k, **kw):
    t = time.perf_counter(); r = _cev(self, *k, **kw)
    if OLC["acik"]: OLC["ceviri"].append(time.perf_counter() - t)
    return r
_Istemci.translate_text = _olcen_ceviri

os.chdir(KOK)
from config_manager import SETTINGS
x, y, w, h = (int(v) for v in a.bolge.split(","))
SETTINGS.update(left=x, top=y, width=w, height=h, baslangicta_baslat=True, kontrol_araligi=a.aralik,
                isleme_modu="renk_filtresi", ceviri_servis="deepl",
                # 1.x ile aynı işi ölçer: her taramada tesseract.exe. 2.x'in hızlı yolu uctan_uca_olcum.py ile ölçülür.
                ocr_motoru="pytesseract", degismeyen_kareyi_atla=False, tepside_baslat=True)


def olcum():
    time.sleep(a.isinma)
    ob.TESS.update(cpu_s=0.0, tepe_mb=0.0, surec=0)
    c0 = sum(proc.cpu_times()[:2]); t0 = time.time(); OLC["acik"] = True
    while time.time() - t0 < a.sure:
        OLC["rss"].append(proc.memory_info().rss / 1e6); time.sleep(0.5)
    OLC["acik"] = False
    sure = time.time() - t0; py = sum(proc.cpu_times()[:2]) - c0; tes = ob.TESS["cpu_s"]
    cek = len(proc.cpu_affinity())
    ort = lambda v: 1000 * statistics.mean(v) if v else None
    med = lambda v: 1000 * statistics.median(v) if v else None
    sonuc = dict(
        ortam=dict(os=platform.platform(), python=platform.python_version(), cekirdek_secimi=a.cekirdek,
                   kullanilan_mantiksal_islemci=proc.cpu_affinity(), toplam_mantiksal_islemci=psutil.cpu_count()),
        sure_s=sure, kontrol_araligi_s=a.aralik, bolge=a.bolge,
        ocr_cagrisi=len(OLC["ocr"]), ocr_ort_ms=ort(OLC["ocr"]), ocr_medyan_ms=med(OLC["ocr"]),
        tarama_hizi_s=len(OLC["ocr"]) / sure,
        ceviri_cagrisi=len(OLC["ceviri"]), ceviri_medyan_ms=med(OLC["ceviri"]),
        python_cpu_s=py, tesseract_cpu_s=tes, tesseract_surec=ob.TESS["surec"],
        cpu_yuzde_tek_cekirdek=100 * (py + tes) / sure,
        cpu_yuzde_kullanilan_cekirdekler=100 * (py + tes) / sure / cek,
        cpu_yuzde_tum_islemci=100 * (py + tes) / sure / psutil.cpu_count(),
        tesseract_payi=tes / (py + tes) if py + tes else None,
        python_bellek_ort_mb=statistics.mean(OLC["rss"]), python_bellek_maks_mb=max(OLC["rss"]),
        tesseract_tepe_bellek_mb=ob.TESS["tepe_mb"])
    with open(a.cikti, "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False, indent=1)
    print("bitti ->", a.cikti)
    os._exit(0)


threading.Thread(target=olcum, daemon=True).start()
runpy.run_path(os.path.join(KOK, "sfe.py"), run_name="__main__")
