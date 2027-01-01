"""Paylaşılan oyun profilleri: GitHub deposundaki `oyun_profilleri` klasörünü listeler, indirir ve paylaşılacak dosyayı hazırlar.

Dosyada yalnızca SHARED_KEYS içindeki ayarlar bulunur; anahtar, adres ya da bilgisayara özgü bir şey girmez.
Alanlar, paylaşanın ekran boyutuyla birlikte saklanır ve ekleyenin ekranına uyarlanır.
"""
import json
import re
from urllib.parse import quote, urlencode

import requests

import config_manager as cfg

LIST_URL = 'https://api.github.com/repos/Enesuygurs/sfe/contents/oyun_profilleri?ref=main'
FILE_URL = 'https://raw.githubusercontent.com/Enesuygurs/sfe/main/oyun_profilleri/'
NEW_URL = 'https://github.com/Enesuygurs/sfe/new/main/oyun_profilleri'
MAX_SIZE = 100_000
MAX_URL = 7000
MAX_TEXT = 20_000
LANGUAGE_KEYS = ('sozluk', 'ceviri_duzeltmeleri')  # karşılıkları hedef dile bağlıdır
SHARED_KEYS = ('kaynak_dil', 'isleme_modu', 'esik_degeri', 'otomatik_ters_cevirme', 'otomatik_ters_cevirme_esigi',
               'renk_alt_sinir_h', 'renk_alt_sinir_s', 'renk_alt_sinir_v', 'renk_ust_sinir_h', 'renk_ust_sinir_s', 'renk_ust_sinir_v',
               'ocr_guven_esigi', 'ocr_buyutme', 'yazim_bekleme', 'konusani_ayir', 'kaynak_duzeltmeleri', *LANGUAGE_KEYS)
_EXE = re.compile(r'[\w .()+&\'-]{1,80}\.exe', re.I)
_TITLE = re.compile(r'[^<>:"/\\|?*\x00-\x1f#%]{1,60}')


def _get(url):
    with requests.get(url, timeout=10, stream=True) as response:
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.raw.read(MAX_SIZE + 1, decode_content=True)
    if len(data) > MAX_SIZE:
        raise ValueError('dosya çok büyük')
    return json.loads(data.decode('utf-8-sig'))


def titles(url=LIST_URL):
    """Paylaşılan profillerin adları."""
    names = [item.get('name', '') for item in _get(url) or [] if item.get('type') == 'file']
    return sorted((n[:-5] for n in names if n.endswith('.json') and _TITLE.fullmatch(n[:-5])), key=str.casefold)


def fetch(title, url=FILE_URL):
    data = _get(url + quote(title + '.json'))
    if data is None:
        raise ValueError('bulunamadı')
    return data


def _scale(region, old, new):
    """Alanı başka çözünürlüğe taşır: yükseklikle orantılı, yatayda ekranın ortasına göre (geniş ekranda da yerinde kalır)."""
    ratio = new[1] / old[1]
    width, height = min(round(region[2] * ratio), new[0]), min(round(region[3] * ratio), new[1])
    left = round(new[0] / 2 + (region[0] - old[0] / 2) * ratio)
    return max(0, min(left, new[0] - width)), max(0, min(round(region[1] * ratio), new[1] - height)), width, height


def _regions(data, size):
    """Dosyadaki alanların ekrana uyarlanmış hâli: [(left, top, width, height)]"""
    try:
        old = [int(n) for n in data['ekran']]
        regions = [[int(n) for n in r] for r in data['alanlar'][:1 + cfg.MAX_EXTRA]]
        if len(old) != 2 or min(old) < 300 or any(len(r) != 4 or r[2] < 10 or r[3] < 10 for r in regions):
            return []
    except (KeyError, TypeError, ValueError):
        return []
    return [_scale(r, old, size) for r in regions]


def convert(data, monitor, target):
    """İndirilen dosyadan (profil değerleri, oyun). Tanınmayan ya da geçersiz değerler alınmaz."""
    if not isinstance(data, dict) or not isinstance(data.get('ayarlar'), dict):
        raise ValueError('geçersiz profil')
    values = {k: v for k, v in cfg.coerce_all(data['ayarlar']).items() if k in SHARED_KEYS}
    values = {k: v for k, v in values.items() if not isinstance(v, str) or len(v) <= MAX_TEXT}
    if str(data.get('hedef_dil', '')).split('-')[0] != target.split('-')[0]:
        for key in LANGUAGE_KEYS:
            values.pop(key, None)
    regions = [(x + monitor['left'], y + monitor['top'], w, h) for x, y, w, h in _regions(data, (monitor['width'], monitor['height']))]
    if regions:
        values.update(zip(('left', 'top', 'width', 'height'), regions[0]), otomatik_alan=False)
        values['ek_alanlar'] = ';'.join(','.join(map(str, r)) for r in regions[1:])
    game = str(data.get('oyun', '')).lower()
    if not values:
        raise ValueError('geçersiz profil')
    return values, game if _EXE.fullmatch(game) else ''


def build(profile, game, monitor):
    """Profilin paylaşılacak hâli. Varsayılanla aynı olan değerler yazılmaz; dosya okunur kalır."""
    values = {**cfg.DEFAULTS, **cfg.coerce_all(profile)}
    shared = {k: values[k] for k in SHARED_KEYS if values[k] != cfg.DEFAULTS[k] or k in ('kaynak_dil', 'isleme_modu')}
    data = {'oyun': game, 'hedef_dil': values['hedef_dil'], 'ekran': [monitor['width'], monitor['height']]}
    main = {k: values[k] for k in ('left', 'top', 'width', 'height')}
    regions = ([main] if main['width'] >= 10 and main['height'] >= 10 else []) + cfg.extra_regions(values['ek_alanlar'])
    data['alanlar'] = [[r['left'] - monitor['left'], r['top'] - monitor['top'], r['width'], r['height']] for r in regions]
    return {**data, 'ayarlar': shared}


def dump(data):
    """Listeler tek satırda kalan, elle de düzenlenebilen JSON."""
    text = json.dumps(data, indent=2, ensure_ascii=False)
    return re.sub(r'\[\n\s*([-\d,\s]+?)\n\s*\]', lambda m: '[' + ' '.join(m.group(1).split()) + ']', text) + '\n'


def share_url(title, text):
    """GitHub'ın yeni dosya sayfası, içeriği doldurulmuş olarak. Metin adrese sığmıyorsa (adres, False)."""
    url = NEW_URL + '?' + urlencode({'filename': title + '.json', 'value': text}, quote_via=quote)
    if len(url) <= MAX_URL:
        return url, True
    return NEW_URL + '?' + urlencode({'filename': title + '.json'}, quote_via=quote), False


def valid_title(title):
    return bool(_TITLE.fullmatch(title)) and title.strip(' .') == title
