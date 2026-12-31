"""Bağlamlı çeviri (DeepL context) özelliği için geçici doğrulama betiği.

API anahtarı yalnızca okunur; hiçbir yere yazdırılmaz.
Çalıştırma (olcum klasöründeyken): ..\\.venv\\Scripts\\python.exe baglam_testi.py
"""
import configparser
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)

# a) Ayarları oku (anahtar yazdırılmaz)
cfg = configparser.ConfigParser()
cfg.read(os.path.join(ROOT, 'config.ini'), encoding='utf-8')
KEY = cfg.get('Genel', 'api_anahtari', fallback='')
HEDEF = cfg.get('Genel', 'hedef_dil', fallback='TR')
print(f"a) config.ini okundu: api_anahtari {'var' if KEY else 'YOK'}, hedef_dil = {HEDEF}")

# b) deepl sürümü
import deepl
print(f"b) deepl sürümü: {deepl.__version__}")

# c) Bağlamsız / bağlamlı çeviri
CUMLE = "Then we reached the bank."
BAGLAM = "We walked along the river for hours."
if not KEY:
    print("c) ATLANDI: config.ini içinde API anahtarı yok")
else:
    try:
        tr = (getattr(deepl, 'Translator', None) or deepl.DeepLClient)(KEY)  # deepl 1.x / 2.x
        sade = tr.translate_text(CUMLE, target_lang=HEDEF).text
        baglamli = tr.translate_text(CUMLE, target_lang=HEDEF, context=BAGLAM).text
        print(f"c) Bağlamsız : {sade}")
        print(f"   Bağlamlı  : {baglamli}")
        print(f"   Farklı mı : {'evet' if sade != baglamli else 'hayır'}")
    except Exception as e:  # hata mesajında anahtar olmaması için yalnızca tür + mesaj
        print(f"c) HATA: {type(e).__name__}: {str(e).replace(KEY, '***') if KEY else e}")

# d) config_manager.load_settings()
os.chdir(ROOT)  # config_manager config.ini'yi göreli yoldan okuyabilir
import config_manager
config_manager.load_settings()
S = config_manager.SETTINGS
if 'baglam_satir_sayisi' in S:
    print(f"d) SETTINGS['baglam_satir_sayisi'] mevcut, değeri: {S['baglam_satir_sayisi']}")
else:
    print("d) HATA: SETTINGS içinde 'baglam_satir_sayisi' yok")

# e) Sözdizimi kontrolü
sonuc = subprocess.run([sys.executable, '-m', 'py_compile', 'sfe.py', 'gui.py', 'config_manager.py'],
                       cwd=ROOT, capture_output=True, text=True)
if sonuc.returncode == 0:
    print("e) py_compile: sfe.py, gui.py, config_manager.py sözdizimi OK")
else:
    print("e) py_compile HATA:\n" + sonuc.stderr)
