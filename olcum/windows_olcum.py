# -*- coding: utf-8 -*-
"""
SFE - Windows ölçüm betiği (OLCUM_CALISTIR.bat ile çalıştırılır)
config.ini'deki Tesseract yolu, DeepL anahtarı, hedef dil ve tarama bölgesini kullanır.
Ölçer: (1) ekran yakalama süresi (mss), (2) OCR doğruluğu / tekilleştirme / kaynak kullanımı,
(3) DeepL çeviri gecikmesi, (4) bağlamlı ve bağlamsız çeviri çıktıları.
Sonuç: olcum_sonuclari_windows.json (API anahtarı dosyaya YAZILMAZ).
"""
import os, sys, json, time, statistics, configparser, platform, traceback
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
cfg = configparser.ConfigParser(); cfg.read(os.path.join(ROOT, 'config.ini'), encoding='utf-8')
TESS = cfg.get('Genel', 'tesseract_yolu', fallback='')
KEY = cfg.get('Genel', 'api_anahtari', fallback='')
HEDEF = cfg.get('Genel', 'hedef_dil', fallback='TR')
BOLGE = {k: cfg.getint('Bolge', k, fallback=0) for k in ('top', 'left', 'width', 'height')}
if TESS: os.environ['TESSERACT_CMD'] = TESS
sys.path.insert(0, HERE)
OUT = os.path.join(HERE, 'olcum_sonuclari_windows.json')
R = {}

def kaydet():
    json.dump(R, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

def ozet(ms):
    s = sorted(ms); p95 = s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]
    return dict(n=len(ms), ort=statistics.mean(ms), medyan=statistics.median(ms), p95=p95, min=s[0], maks=s[-1])

def adim(ad, f):
    print(f'\n=== {ad} ...', flush=True); t = time.time()
    try:
        R[ad] = f(); print(f'    tamam ({time.time() - t:.0f} sn)')
    except Exception as e:
        R[ad] = {'hata': f'{type(e).__name__}: {e}'}; traceback.print_exc()
    kaydet()

def ortam():
    import cv2, pytesseract
    return dict(os=platform.platform(), python=platform.python_version(), cpu=platform.processor(),
                cekirdek=os.cpu_count(), opencv=cv2.__version__, tesseract=str(pytesseract.get_tesseract_version()),
                bolge=BOLGE, hedef_dil=HEDEF)

def yakalama():
    import mss, numpy as np
    b = dict(BOLGE) if BOLGE['width'] >= 10 and BOLGE['height'] >= 10 else {'top': 0, 'left': 0, 'width': 1153, 'height': 122}
    ms = []
    with mss.mss() as sct:
        for i in range(220):
            t0 = time.perf_counter(); img = np.array(sct.grab(b)); dt = 1000 * (time.perf_counter() - t0)
            if i >= 20: ms.append(dt)
            time.sleep(0.01)
    r = ozet(ms); r['bolge'] = b; return r

def ocr_testleri():
    import sfe_olcum_betigi as H
    return dict(filtre_testleri=H.run_filter_tests(), dogruluk=H.run_accuracy(), tekillestirme=H.run_dedup(),
                yuk=[H.run_load(20, iv) for iv in (0.1, 0.25, 0.5, 1.0)])

DIZILER = [
    ["We walked along the river for hours.", "Then we reached the bank."],
    ["I need to withdraw some money.", "Is there a bank nearby?"],
    ["The meeting starts at nine.", "Could you move the table?"],
    ["The lights went out in the whole building.", "It was too dark to read."],
    ["She handed him the keys and left.", "He didn't know what to do with them."],
    ["The team trained all year for the final.", "Tonight they will play the match."],
    ["We lit a candle on the cake.", "Don't forget the light."],
    ["My brother and my sister both studied medicine.", "She works at a hospital now."],
    ["The doctor checked the old man carefully.", "He said it was nothing serious."],
    ["I bought a new phone yesterday.", "It was a bit expensive."],
    ["The pilot spoke to the passengers.", "We are about to land."],
    ["He opened the letter slowly.", "It was from his mother."],
    ["The students handed in their essays.", "Some of them were late."],
    ["They found a cat in the garden.", "It was hungry and scared."],
    ["Anna called Maria last night.", "She was very upset."],
    ["The software update failed twice.", "We need to run it again."],
    ["The chef tasted the soup.", "It needs more salt."],
    ["I lost my wallet on the train.", "Can I file a report here?"],
    ["The old bridge was closed for repairs.", "We had to take another way."],
    ["Our flight was cancelled because of the storm.", "I'm afraid we are stuck."],
]

def deepl_testleri():
    import deepl
    if not KEY: raise RuntimeError('config.ini içinde DeepL API anahtarı yok')
    tr = (getattr(deepl, 'Translator', None) or deepl.DeepLClient)(KEY)  # deepl 1.x / 2.x
    tr.translate_text('Hello.', target_lang=HEDEF)  # ısınma (bağlantı kurulumu)
    cumleler = [d[-1] for d in DIZILER] + [d[0] for d in DIZILER]
    baglamsiz, baglamli, karsilastirma = [], [], []
    for _ in range(2):
        for c in cumleler:
            t0 = time.perf_counter(); tr.translate_text(c, target_lang=HEDEF); baglamsiz.append(1000 * (time.perf_counter() - t0))
    for i, d in enumerate(DIZILER, 1):
        hedef, ctx = d[-1], "\n".join(d[:-1])
        t0 = time.perf_counter(); a = tr.translate_text(hedef, target_lang=HEDEF).text; t1 = time.perf_counter()
        b = tr.translate_text(hedef, target_lang=HEDEF, context=ctx).text; t2 = time.perf_counter()
        baglamli.append(1000 * (t2 - t1))
        karsilastirma.append(dict(no=i, baglam=ctx, hedef=hedef, baglamsiz=a, baglamli=b, farkli=(a.strip() != b.strip())))
    try:
        u = tr.get_usage(); kullanim = dict(karakter=u.character.count, limit=u.character.limit)
    except Exception:
        kullanim = None
    return dict(gecikme_baglamsiz_ms=ozet(baglamsiz), gecikme_baglamli_ms=ozet(baglamli),
                karsilastirma=karsilastirma, deepl_surum=deepl.__version__, kullanim=kullanim)

if __name__ == '__main__':
    print('SFE ölçümü başlıyor. Yaklaşık 5 dakika sürer; bu sırada bilgisayarı kullanmamanız önerilir.')
    adim('ortam', ortam)
    adim('yakalama', yakalama)
    adim('deepl', deepl_testleri)
    adim('ocr', ocr_testleri)
    print('\nBİTTİ ->', OUT)
