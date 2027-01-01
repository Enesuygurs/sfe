import glob
import json
import os
from urllib.parse import parse_qs, quote, urlparse

import pytest

import config_manager as cfg
from core import gallery

FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'oyun_profilleri')
HD, QHD, WIDE = ({'left': 0, 'top': 0, 'width': w, 'height': h} for w, h in ((1920, 1080), (2560, 1440), (3440, 1440)))


@pytest.mark.parametrize('path', glob.glob(os.path.join(FOLDER, '*.json')))
def test_shared_files_are_valid(path):
    data = json.load(open(path, encoding='utf-8'))
    title = os.path.basename(path)[:-5]
    assert gallery.valid_title(title) and os.path.getsize(path) < gallery.MAX_SIZE
    assert set(data) <= {'oyun', 'hedef_dil', 'ekran', 'alanlar', 'ayarlar'} and set(data['ayarlar']) <= set(gallery.SHARED_KEYS)
    values, _ = gallery.convert(data, QHD, data['hedef_dil'] or 'TR')
    assert set(data['ayarlar']) <= set(values) and (not data['alanlar'] or values['width'] >= 10)


def test_sharing_leaves_private_settings_out():
    profile = {**cfg.DEFAULTS, 'api_anahtari': 'gizli',
               'left': 320, 'top': 1100, 'width': 800, 'height': 100, 'ek_alanlar': '10,20,300,50', 'sozluk': 'Mira => Mira', 'hedef_dil': 'TR'}
    data = gallery.build(profile, 'oyun.exe', {**QHD, 'left': -2560})
    text = gallery.dump(data)
    assert 'gizli' not in text and json.loads(text) == data and '[2560, 1440]' in text
    assert data['alanlar'] == [[2880, 1100, 800, 100], [2570, 20, 300, 50]]
    assert set(data['ayarlar']) == {'kaynak_dil', 'isleme_modu', 'sozluk'}


def test_area_is_adapted_to_the_screen():
    data = {'ekran': [1920, 1080], 'alanlar': [[560, 900, 800, 90], [0, 0, 300, 50]], 'ayarlar': {}, 'oyun': 'Oyun.EXE'}
    values, game = gallery.convert(data, {**QHD, 'left': 100}, 'TR')
    assert [values[k] for k in ('left', 'top', 'width', 'height')] == [847, 1200, 1067, 120] and game == 'oyun.exe'
    values, _ = gallery.convert(data, WIDE, 'TR')
    assert abs(values['left'] + values['width'] / 2 - 1720) <= 1  # geniş ekranda da ortada
    same, _ = gallery.convert(data, HD, 'TR')
    assert same['left'] == 560 and same['ek_alanlar'] == '0,0,300,50'


def test_untrusted_content_is_filtered():
    data = {'hedef_dil': 'DE', 'oyun': '..\\kotu.exe /x', 'ekran': ['x'], 'alanlar': [[1, 2, 3, 4]],
            'ayarlar': {'api_anahtari': 'x', 'tesseract_yolu': 'C:/kotu.exe', 'programi_kapat': 'a', 'sozluk': 'a => b',
                        'esik_degeri': 9999, 'isleme_modu': 'yok', 'kaynak_dil': 'deu'}}
    assert gallery.convert(data, HD, 'TR') == ({'esik_degeri': 255, 'kaynak_dil': 'deu'}, '')
    assert gallery.convert(data, HD, 'DE')[0]['sozluk'] == 'a => b'
    for bad in ([], {}, {'ayarlar': []}, {'ayarlar': {'bilinmeyen': 'x'}}):
        with pytest.raises(ValueError):
            gallery.convert(bad, HD, 'TR')


def test_list_and_download(http_server):
    items = [{'type': 'file', 'name': n} for n in ('Zelda.json', 'README.md', 'a game.json', '../x.json')] + [{'type': 'dir', 'name': 'd.json'}]
    http_server.files = {'/liste': json.dumps(items).encode(), '/' + quote('a game.json'): b'{"ayarlar": {}}', '/' + quote('big.json'): b' ' * 200_000}
    assert gallery.titles(http_server.url + '/liste') == ['a game', 'Zelda']
    assert gallery.titles(http_server.url + '/yok') == []
    assert gallery.fetch('a game', http_server.url + '/') == {'ayarlar': {}}
    for title in ('big', 'missing'):
        with pytest.raises(ValueError):
            gallery.fetch(title, http_server.url + '/')


def test_share_address():
    url, complete = gallery.share_url('A & B', '{"ş": 1}\n')
    assert complete and parse_qs(urlparse(url).query) == {'filename': ['A & B.json'], 'value': ['{"ş": 1}\n']}
    url, complete = gallery.share_url('A', 'x' * 9000)
    assert not complete and len(url) < 200
