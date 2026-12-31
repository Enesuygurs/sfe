"""Ayarlar: tek bir şema üzerinden okuma, doğrulama, kaydetme, içe/dışa aktarma ve profiller.

Eski sürümlerin config.ini dosyaları olduğu gibi okunur; eksik anahtarlar varsayılanla tamamlanır,
geçersiz değerler programı durdurmaz. SETTINGS sözlüğü her zaman aynı nesnedir (yerinde güncellenir).
"""
import configparser
import json
import os
import re
import sys
import threading
from dataclasses import dataclass
from typing import Any, Optional, Tuple

APP_VERSION = '2.0.0'


def _app_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _data_dir():
    """config.ini, günlük, profiller ve indirilen dil verilerinin klasörü."""
    override = os.environ.get('SFE_DATA_DIR')
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    app = _app_dir()
    if not getattr(sys, 'frozen', False) or os.path.exists(os.path.join(app, 'config.ini')):
        return app  # kaynak koddan çalıştırma veya taşınabilir kurulum
    path = os.path.join(os.environ.get('APPDATA', app), 'SFE')
    os.makedirs(path, exist_ok=True)
    return path


DATA_DIR = _data_dir()
CONFIG_FILE = os.path.join(DATA_DIR, 'config.ini')
PROFILE_DIR = os.path.join(DATA_DIR, 'profiller')


@dataclass(frozen=True)
class Field:
    section: str
    default: Any
    lo: Optional[float] = None
    hi: Optional[float] = None
    choices: Optional[Tuple[str, ...]] = None


MODES = ('otomatik', 'renk_filtresi', 'gri_esik', 'adaptif_esik')
SERVICES = ('deepl', 'google', 'libretranslate')

SCHEMA = {
    # Genel
    'tesseract_yolu': Field('Genel', ''),
    'api_anahtari': Field('Genel', ''),
    'arayuz_dili': Field('Genel', 'TR'),
    'tema': Field('Genel', 'koyu', choices=('koyu', 'acik', 'sistem')),
    'baslangicta_baslat': Field('Genel', True),
    'tepside_baslat': Field('Genel', False),
    # Çeviri
    'hedef_dil': Field('Genel', 'TR'),
    'kaynak_dil': Field('Genel', 'eng'),
    'ceviri_servis': Field('Genel', 'deepl', choices=SERVICES),
    'yedek_servis': Field('Genel', 'yok', choices=('yok',) + SERVICES),
    'libretranslate_adresi': Field('Genel', 'http://localhost:5000'),
    'baglam_satir_sayisi': Field('Genel', 2, 0, 5),
    'deepl_uslup': Field('Genel', 'default', choices=('default', 'prefer_more', 'prefer_less')),
    'onbellek_boyutu': Field('Genel', 500, 0, 20000),
    'onbellek_diskte': Field('Genel', False),
    'anahtari_koru': Field('Genel', False),
    'kaynak_duzeltmeleri': Field('Genel', ''),
    'ceviri_duzeltmeleri': Field('Genel', ''),
    'gecmis_boyutu': Field('Genel', 500, 0, 20000),
    'ayrintili_gunluk': Field('Genel', False),
    # Tarama bölgesi (birden çok ekranda negatif olabilir)
    'top': Field('Bolge', 0),
    'left': Field('Bolge', 0),
    'width': Field('Bolge', 0, 0),
    'height': Field('Bolge', 0, 0),
    # OCR
    'isleme_modu': Field('OCR', 'otomatik', choices=MODES),
    'esik_degeri': Field('OCR', 150, 0, 255),
    'otomatik_ters_cevirme': Field('OCR', True),
    'otomatik_ters_cevirme_esigi': Field('OCR', 127, 0, 255),
    'renk_alt_sinir_h': Field('OCR', 0, 0, 180),
    'renk_alt_sinir_s': Field('OCR', 0, 0, 255),
    'renk_alt_sinir_v': Field('OCR', 180, 0, 255),
    'renk_ust_sinir_h': Field('OCR', 180, 0, 180),
    'renk_ust_sinir_s': Field('OCR', 30, 0, 255),
    'renk_ust_sinir_v': Field('OCR', 255, 0, 255),
    'ocr_motoru': Field('OCR', 'otomatik', choices=('otomatik', 'pytesseract')),
    'ocr_guven_esigi': Field('OCR', 70, 0, 100),
    'ocr_buyutme': Field('OCR', 'otomatik', choices=('otomatik', '1', '2', '3')),
    'degismeyen_kareyi_atla': Field('OCR', True),
    'yazim_bekleme': Field('OCR', 1.5, 0, 5),
    # Görünüm
    'font_ailesi': Field('Arayuz', 'Arial'),
    'font_boyutu': Field('Arayuz', 20, 6, 120),
    'font_kalin': Field('Arayuz', True),
    'font_italik': Field('Arayuz', False),
    'font_alti_cizili': Field('Arayuz', False),
    'font_rengi': Field('Arayuz', 'white'),
    'arka_plan_rengi': Field('Arayuz', 'black'),
    'arka_plan_goster': Field('Arayuz', True),
    'kose_yuvarlama': Field('Arayuz', 10, 0, 40),
    'kontur_kalinligi': Field('Arayuz', 0, 0, 6),
    'kontur_rengi': Field('Arayuz', 'black'),
    'seffaflik': Field('Arayuz', 0.7, 0.1, 1.0),
    'konum_modu': Field('Arayuz', 'serbest', choices=('serbest', 'bolge_ustu', 'bolge_alti', 'bolge_uzeri')),
    'ekran_ust_bosluk': Field('Arayuz', 30),
    'azami_genislik': Field('Arayuz', 80, 20, 100),
    'azami_satir': Field('Arayuz', 3, 1, 10),
    'kaynagi_goster': Field('Arayuz', False),
    'ceviri_omru': Field('Arayuz', 3.0, 0.5, 60),
    'kaynak_ekrandayken_goster': Field('Arayuz', True),
    'tiklama_gecirgen': Field('Arayuz', False),
    'bolge_gostergesi': Field('Arayuz', 'golge', choices=('golge', 'cerceve', 'yok')),
    'tarama_arkaplan_opaklik': Field('Arayuz', 0.55, 0.0, 1.0),
    # Tarama
    'kontrol_araligi': Field('Arayuz', 0.25, 0.05, 10),
    'kaynak_metin_benzerlik_esigi': Field('Arayuz', 0.8, 0.1, 1.0),
    'akilli_benzerlik': Field('Arayuz', True),
    'kaynak_metin_min_uzunluk': Field('Arayuz', 3, 1, 100),
    # Kısayollar (boş = atanmamış)
    'alan_sec': Field('Kisayollar', 'f8'),
    'durdur_devam_et': Field('Kisayollar', 'f9'),
    'programi_kapat': Field('Kisayollar', 'f10'),
    'anlik_ceviri': Field('Kisayollar', ''),
    'katmani_gizle': Field('Kisayollar', ''),
    'gecmisi_ac': Field('Kisayollar', ''),
}
DEFAULTS = {k: f.default for k, f in SCHEMA.items()}
HOTKEY_KEYS = tuple(k for k, f in SCHEMA.items() if f.section == 'Kisayollar')
# Profile girmeyenler: gizli ya da bilgisayara özgü olanlar
NOT_IN_PROFILE = {'api_anahtari', 'anahtari_koru', 'tesseract_yolu', 'arayuz_dili', 'tema', 'baslangicta_baslat', 'tepside_baslat',
                  'ayrintili_gunluk', 'onbellek_diskte', 'libretranslate_adresi', *HOTKEY_KEYS}
PROTECTED_KEY = 'api_anahtari_korumali'

SETTINGS = {}
LANG_STRINGS = {}
_FALLBACK_STRINGS = {}
SUPPORTED_INTERFACE_LANGUAGES = {}
SUPPORTED_TARGET_LANGUAGES = {}
config = configparser.ConfigParser(interpolation=None)
_save_lock = threading.RLock()


# --- Dil ---------------------------------------------------------------------------------------

def get_resource_path(relative_path):
    base = getattr(sys, '_MEIPASS', None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative_path)


def _read_json(relative_path):
    with open(get_resource_path(relative_path), 'r', encoding='utf-8') as f:
        return json.load(f)


def load_interface_language(lang_code):
    """Sözlükler yerinde güncellenir; eksik metinler İngilizceye düşer."""
    if not _FALLBACK_STRINGS:
        _FALLBACK_STRINGS.update(_read_json('lang/en.json'))
    try:
        strings = _read_json(f'lang/{lang_code.lower()}.json')
    except (FileNotFoundError, AttributeError, ValueError):
        strings = _FALLBACK_STRINGS
    LANG_STRINGS.clear()
    LANG_STRINGS.update(strings)


def get_lang(key, **kwargs):
    text = LANG_STRINGS.get(key) or _FALLBACK_STRINGS.get(key, key)
    return text.format(**kwargs) if kwargs else text


def get_key_from_value(dictionary, value):
    return next((k for k, v in dictionary.items() if v == value), None)


# --- Doğrulama ---------------------------------------------------------------------------------

def coerce(key, value):
    """Değeri şemadaki türe çevirir ve sınırlar. Çevrilemezse ValueError."""
    field = SCHEMA[key]
    default = field.default
    if isinstance(default, bool):
        if isinstance(value, str):
            low = value.strip().lower()
            if low not in configparser.ConfigParser.BOOLEAN_STATES:
                raise ValueError(key)
            return configparser.ConfigParser.BOOLEAN_STATES[low]
        return bool(value)
    if isinstance(default, (int, float)):
        number = float(str(value).strip().replace(',', '.'))
        if number != number or number in (float('inf'), float('-inf')):
            raise ValueError(key)
        if field.lo is not None:
            number = max(field.lo, number)
        if field.hi is not None:
            number = min(field.hi, number)
        return int(round(number)) if isinstance(default, int) else float(number)
    if value is None:
        raise ValueError(key)
    text = str(value)
    if field.choices and text not in field.choices:
        raise ValueError(key)
    return text


def coerce_all(values):
    """Bilinen ve geçerli anahtarları döndürür; diğerlerini sessizce eler."""
    result = {}
    for key, value in values.items():
        if key in SCHEMA:
            try:
                result[key] = coerce(key, value)
            except (ValueError, TypeError):
                pass
    return result


# --- Okuma / yazma -----------------------------------------------------------------------------

def _encode(value):
    return value.replace('\\', '\\\\').replace('\r', '').replace('\n', '\\n')


def _decode(value):
    return re.sub(r'\\(.)', lambda m: {'n': '\n', '\\': '\\'}.get(m.group(1), m.group(0)), value)


_MULTILINE = {'kaynak_duzeltmeleri', 'ceviri_duzeltmeleri'}


def save_settings():
    """Ayarları önce geçici dosyaya yazar, sonra yerine koyar (yarım kalan yazma dosyayı bozmaz)."""
    with _save_lock:
        for key, field in SCHEMA.items():
            if not config.has_section(field.section):
                config.add_section(field.section)
            value = SETTINGS.get(key, field.default)
            text = _encode(value) if key in _MULTILINE else str(value).replace('\n', ' ')
            config.set(field.section, key, text)
        config.remove_option('Genel', PROTECTED_KEY)
        if SETTINGS.get('anahtari_koru') and SETTINGS.get('api_anahtari'):
            from core.winapi import dpapi_protect
            protected = dpapi_protect(SETTINGS['api_anahtari'])
            if protected:
                config.set('Genel', 'api_anahtari', '')
                config.set('Genel', PROTECTED_KEY, protected)
        temp = CONFIG_FILE + '.tmp'
        with open(temp, 'w', encoding='utf-8') as f:
            config.write(f)
        os.replace(temp, CONFIG_FILE)


def load_settings():
    """config.ini'yi okur. İlk çalıştırmada (dosya yoksa) True döndürür."""
    SUPPORTED_TARGET_LANGUAGES.clear()
    SUPPORTED_TARGET_LANGUAGES.update(_read_json('target_languages.json'))
    SUPPORTED_INTERFACE_LANGUAGES.clear()
    SUPPORTED_INTERFACE_LANGUAGES.update(_read_json('interface_languages.json'))
    first_run = not os.path.exists(CONFIG_FILE)
    config.clear()
    if not first_run:
        try:
            config.read(CONFIG_FILE, encoding='utf-8-sig')
        except (configparser.Error, UnicodeDecodeError):
            # Bozuk dosya silinmez; yanına alınır ve varsayılanlarla devam edilir.
            os.replace(CONFIG_FILE, CONFIG_FILE + '.bozuk')
            config.clear()
            first_run = True
    raw = {k: config.get(f.section, k) for k, f in SCHEMA.items() if config.has_option(f.section, k)}
    for key in _MULTILINE & raw.keys():
        raw[key] = _decode(raw[key])
    SETTINGS.clear()
    SETTINGS.update(DEFAULTS)
    SETTINGS.update(coerce_all(raw))
    if config.has_option('Genel', PROTECTED_KEY):
        from core.winapi import dpapi_unprotect
        SETTINGS['api_anahtari'] = dpapi_unprotect(config.get('Genel', PROTECTED_KEY)) or ''
    load_interface_language(SETTINGS['arayuz_dili'])
    if first_run:
        save_settings()
    return first_run


# --- İçe / dışa aktarma, sıfırlama ---------------------------------------------------------------

def export_settings(file_path):
    """Ayarları JSON dosyasına yazar (API anahtarı yazılmaz)."""
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in SETTINGS.items() if k != 'api_anahtari'}, f, indent=2, ensure_ascii=False)
        return True, None
    except Exception as e:
        return False, str(e)


def import_settings(file_path):
    """JSON dosyasındaki geçerli ayarları uygular; bilinmeyen/geçersiz değerler alınmaz."""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError('JSON')
        valid = coerce_all(data)
        if not valid.get('api_anahtari'):
            valid.pop('api_anahtari', None)
        SETTINGS.update(valid)
        save_settings()
        load_interface_language(SETTINGS['arayuz_dili'])
        return True, None
    except Exception as e:
        return False, str(e)


def reset_to_defaults():
    try:
        SETTINGS.update(DEFAULTS)
        save_settings()
        load_interface_language(SETTINGS['arayuz_dili'])
        return True, None
    except Exception as e:
        return False, str(e)


# --- Profiller -----------------------------------------------------------------------------------

def _profile_path(name):
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')
    if not safe:
        raise ValueError('profil adı')
    return os.path.join(PROFILE_DIR, safe + '.json')


def list_profiles():
    try:
        return sorted(f[:-5] for f in os.listdir(PROFILE_DIR) if f.endswith('.json'))
    except FileNotFoundError:
        return []


def save_profile(name):
    path = _profile_path(name)
    os.makedirs(PROFILE_DIR, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({k: v for k, v in SETTINGS.items() if k not in NOT_IN_PROFILE}, f, indent=2, ensure_ascii=False)
    return os.path.basename(path)[:-5]


def load_profile(name):
    with open(_profile_path(name), 'r', encoding='utf-8') as f:
        data = coerce_all(json.load(f))
    SETTINGS.update({k: v for k, v in data.items() if k not in NOT_IN_PROFILE})
    save_settings()


def delete_profile(name):
    os.remove(_profile_path(name))


FIRST_RUN = load_settings()
