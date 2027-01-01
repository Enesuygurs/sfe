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

APP_NAME = 'Subtitles for Everyone'   # her dilde aynıdır
APP_VERSION = '2.2.1'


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
SERVICES = ('deepl', 'google')
SECRET_KEYS = ('api_anahtari',)  # dışa aktarmaya, profile ve günlüğe girmez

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
    'otomatik_dil': Field('Genel', True),
    'ceviri_servis': Field('Genel', 'deepl', choices=SERVICES),
    'otomatik_gecis': Field('Genel', True),
    'baglam_satir_sayisi': Field('Genel', 2, 0, 5),
    'deepl_uslup': Field('Genel', 'default', choices=('default', 'prefer_more', 'prefer_less')),
    'onbellek_boyutu': Field('Genel', 500, 0, 20000),
    'onbellek_diskte': Field('Genel', False),
    'anahtari_koru': Field('Genel', False),
    'kaynak_duzeltmeleri': Field('Genel', ''),
    'ceviri_duzeltmeleri': Field('Genel', ''),
    'ek_alanlar': Field('Genel', ''),  # 'sol,üst,genişlik,yükseklik;...'
    'sozluk': Field('Genel', ''),
    'konusani_ayir': Field('Genel', True),
    'gecmis_boyutu': Field('Genel', 500, 0, 20000),
    'otomatik_profil': Field('Genel', True),
    'guncelleme_denetle': Field('Genel', True),
    # Tarama bölgesi (birden çok ekranda negatif olabilir); otomatikte program doldurur
    'otomatik_alan': Field('Bolge', True),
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
    'ocr_motoru': Field('OCR', 'otomatik', choices=('otomatik', 'rapid', 'tesseract', 'pytesseract')),
    'yakalama': Field('OCR', 'otomatik', choices=('otomatik', 'gdi', 'dxgi')),
    'ocr_guven_esigi': Field('OCR', 70, 0, 100),
    'ocr_buyutme': Field('OCR', 'otomatik', choices=('otomatik', '1', '2', '3')),
    'degismeyen_kareyi_atla': Field('OCR', True),
    'yazim_bekleme': Field('OCR', 1.5, 0, 5),
    # Ses
    'sesli_oku': Field('Ses', False),
    'ses_adi': Field('Ses', ''),  # boş: hedef dilin sesi
    'ses_hizi': Field('Ses', 2, -10, 10),
    'ses_duzeyi': Field('Ses', 100, 0, 100),
    'sesten_cevir': Field('Ses', False),
    'konusma_modeli': Field('Ses', 'base', choices=('tiny', 'base', 'small')),
    # Görünüm
    'font_ailesi': Field('Arayuz', 'Arial'),
    'font_boyutu': Field('Arayuz', 20, 6, 120),
    'font_kalin': Field('Arayuz', True),
    'font_italik': Field('Arayuz', False),
    'font_alti_cizili': Field('Arayuz', False),
    'font_rengi': Field('Arayuz', 'white'),
    'isim_rengi': Field('Arayuz', '#BDEB3D'),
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
    'alan_cevir': Field('Kisayollar', 'f7'),
    'katmani_gizle': Field('Kisayollar', ''),
    'sesli_oku_degistir': Field('Kisayollar', ''),
    'gecmisi_ac': Field('Kisayollar', ''),
}
DEFAULTS = {k: f.default for k, f in SCHEMA.items()}
HOTKEY_KEYS = tuple(k for k, f in SCHEMA.items() if f.section == 'Kisayollar')
# Profile girmeyenler: gizli ya da bilgisayara özgü olanlar
NOT_IN_PROFILE = {*SECRET_KEYS, 'anahtari_koru', 'tesseract_yolu', 'arayuz_dili', 'tema', 'baslangicta_baslat', 'tepside_baslat',
                  'otomatik_profil', 'guncelleme_denetle', 'onbellek_diskte', *HOTKEY_KEYS}
GAME_KEY = 'oyun'  # profil dosyasında: bu program öne gelince profil kendiliğinden yüklenir
# Kaldırılan ayarlar: eski dosyada kalan anahtar da silinir
RETIRED_KEYS = ('yedek_servis', 'libretranslate_adresi', 'llm_adresi', 'llm_modeli', 'llm_anahtari', 'llm_anahtari_korumali', 'llm_notu',
                'tarama_arkaplan_opaklik', 'bolge_gostergesi', 'ayrintili_gunluk')
PROTECTED_KEY = 'api_anahtari_korumali'  # şifreli değer: <ayar adı>_korumali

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


def settle_area(values):
    """Alanı elle seçilmiş eski ayarlar elle seçimde kalır; otomatikte kayıtlı alan geçersizdir, program yeniden bulur."""
    if 'otomatik_alan' not in values and values.get('width', 0) >= 10 and values.get('height', 0) >= 10:
        values['otomatik_alan'] = False
    elif values.get('otomatik_alan'):
        values.update(left=0, top=0, width=0, height=0)
    return values


# --- Okuma / yazma -----------------------------------------------------------------------------

def _encode(value):
    return value.replace('\\', '\\\\').replace('\r', '').replace('\n', '\\n')


def _decode(value):
    return re.sub(r'\\(.)', lambda m: {'n': '\n', '\\': '\\'}.get(m.group(1), m.group(0)), value)


_MULTILINE = {'kaynak_duzeltmeleri', 'ceviri_duzeltmeleri', 'sozluk'}


MAX_EXTRA = 3


def extra_regions(text=None):
    """Asıl altyazının yanında okunan alanlar: [{left, top, width, height}]"""
    result = []
    for part in (SETTINGS['ek_alanlar'] if text is None else text).split(';'):
        try:
            left, top, width, height = (int(n) for n in part.split(','))
        except ValueError:
            continue
        if width >= 10 and height >= 10:
            result.append({'left': left, 'top': top, 'width': width, 'height': height})
    return result[:MAX_EXTRA]


def pack_regions(regions):
    return ';'.join(f"{r['left']},{r['top']},{r['width']},{r['height']}" for r in regions)


def save_settings():
    """Ayarları önce geçici dosyaya yazar, sonra yerine koyar (yarım kalan yazma dosyayı bozmaz)."""
    with _save_lock:
        for key, field in SCHEMA.items():
            if not config.has_section(field.section):
                config.add_section(field.section)
            value = SETTINGS.get(key, field.default)
            text = _encode(value) if key in _MULTILINE else str(value).replace('\n', ' ')
            config.set(field.section, key, text)
        for key in SECRET_KEYS:
            config.remove_option('Genel', key + '_korumali')
            if SETTINGS.get('anahtari_koru') and SETTINGS.get(key):
                from core.winapi import dpapi_protect
                protected = dpapi_protect(SETTINGS[key])
                if protected:
                    config.set('Genel', key, '')
                    config.set('Genel', key + '_korumali', protected)
        for section in config.sections():
            for key in RETIRED_KEYS:
                config.remove_option(section, key)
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
    SETTINGS.update(settle_area(coerce_all(raw)))
    for key in HOTKEY_KEYS:  # sonradan eklenen kısayolun tuşu kullanıcının seçtiği bir tuşla çakışmasın
        if key not in raw and any(SETTINGS[k] == SETTINGS[key] for k in HOTKEY_KEYS if k != key):
            SETTINGS[key] = ''
    for key in SECRET_KEYS:
        if config.has_option('Genel', key + '_korumali'):
            from core.winapi import dpapi_unprotect
            SETTINGS[key] = dpapi_unprotect(config.get('Genel', key + '_korumali')) or ''
    load_interface_language(SETTINGS['arayuz_dili'])
    if first_run:
        save_settings()
    return first_run


# --- İçe / dışa aktarma, sıfırlama ---------------------------------------------------------------

def export_settings(file_path):
    """Ayarları JSON dosyasına yazar (API anahtarı yazılmaz)."""
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in SETTINGS.items() if k not in SECRET_KEYS}, f, indent=2, ensure_ascii=False)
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
        valid = settle_area(coerce_all(data))
        for key in SECRET_KEYS:
            if not valid.get(key):
                valid.pop(key, None)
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
    game = profile_game(name)
    _write_profile(path, {k: v for k, v in SETTINGS.items() if k not in NOT_IN_PROFILE}, game)
    return os.path.basename(path)[:-5]


def store_profile(name, values, game=''):
    _write_profile(_profile_path(name), {k: v for k, v in values.items() if k in SCHEMA and k not in NOT_IN_PROFILE}, game)


def _write_profile(path, values, game):
    os.makedirs(PROFILE_DIR, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({**values, **({GAME_KEY: game} if game else {})}, f, indent=2, ensure_ascii=False)


def read_profile(name):
    try:
        with open(_profile_path(name), 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def profile_game(name):
    """Profilin bağlı olduğu program ('oyun.exe'); yoksa ''."""
    return str(read_profile(name).get(GAME_KEY, '')).lower()


def link_profile(name, game):
    """Bir oyun tek bir profile bağlı olabilir; önceki bağ kaldırılır."""
    for other in list_profiles():
        if other == name or (game and profile_game(other) == game):
            data = read_profile(other)
            data.pop(GAME_KEY, None)
            _write_profile(_profile_path(other), data, game if other == name else '')


def profile_games():
    return {game: name for name in list_profiles() if (game := profile_game(name))}


def load_profile(name):
    with open(_profile_path(name), 'r', encoding='utf-8') as f:
        data = settle_area(coerce_all(json.load(f)))
    SETTINGS.update({k: v for k, v in data.items() if k not in NOT_IN_PROFILE})
    save_settings()


def delete_profile(name):
    os.remove(_profile_path(name))


FIRST_RUN = load_settings()
