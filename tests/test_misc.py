import glob
import json
import logging
import os
import re
import string
import sys

import pytest

import config_manager as cfg
from core import logs, winapi
from core.history import History

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = {os.path.basename(p)[:2]: json.load(open(p, encoding='utf-8')) for p in glob.glob(os.path.join(ROOT, 'lang', '*.json'))}


def test_every_language_is_complete():
    assert {c.lower() for c in cfg.SUPPORTED_INTERFACE_LANGUAGES} == set(LANGS)
    fields = lambda text: {f for _, f, _, _ in string.Formatter().parse(text) if f}
    for code, strings in LANGS.items():
        assert set(strings) == set(LANGS['en']), code
        for key, text in strings.items():
            assert text and fields(text) == fields(LANGS['en'][key]), (code, key)


def test_every_used_text_exists():
    from core.translate import Translator
    from ui.form import LABELS, OPTION_PREFIX
    source = ''.join(open(p, encoding='utf-8').read() for d in ('', 'ui', 'core') for p in glob.glob(os.path.join(ROOT, d, '*.py')))
    used = set(re.findall(r"get_lang\('([a-z0-9_]+)'[,)]", source)) | set(LABELS.values())
    used |= {p + v for k, p in OPTION_PREFIX.items() for v in cfg.SCHEMA[k].choices}
    used |= {'translation_error_' + k for k in Translator.COOLDOWN} | {'opt_mode_renkli', 'opt_mode_otsu', 'opt_mode_rapid', 'warn_siyah', 'warn_tam_ekran'}
    used |= {'ocr_reason_' + r for r in ('metin_yok', 'dusuk_guven', 'filtre')} | {'ocr_error_' + k for k in ('yol', 'dil', 'motor', 'bolge')}
    used |= {'file_error_' + k for k in ('okunamadi', 'bos', 'yazma')}
    used |= set(re.findall(r"'((?:group|desc|svc|nav)_[a-z_]+)'", source))
    assert used <= set(LANGS['en']), used - set(LANGS['en'])
    unused = {k for k in LANGS['en'] if f"'{k}'" not in source} - used
    assert not unused


def test_history_export(tmp_path):
    h = History(3)
    for i, text in enumerate(['silinecek', 'Hello, "you"', '=2+2', 'Last']):
        h.add(text, f'ç{i}', 'deepl', start=1000 + i * 4)
    h.close_last(1013.5)
    assert len(h.entries()) == 3
    srt, txt, table = (tmp_path / f'a.{e}' for e in ('srt', 'txt', 'csv'))
    assert h.export(str(srt)) == 3
    h.export(str(txt)), h.export(str(table))
    assert srt.read_text(encoding='utf-8').startswith('1\n00:00:00,000 --> 00:00:04,000\nç1\n\n2\n00:00:04,000 -->')
    assert '00:00:08,000 --> 00:00:09,500\nç3' in srt.read_text(encoding='utf-8')
    assert "'=2+2" in table.read_text(encoding='utf-8-sig') and 'Hello, "you"' in txt.read_text(encoding='utf-8')


def test_history_keeps_one_entry_while_line_is_on_screen():
    """Regresyon: altyazı ekrandayken ayar değişince aynı satır geçmişe ikinci kez yazılıyordu."""
    h = History()
    h.add('Hello', 'Merhaba', start=100)
    h.add('Hello', 'Selam', start=130)
    assert [(e.source, e.translation) for e in h.entries()] == [('Hello', 'Selam')]
    h.close_last(140)
    h.add('Hello', 'Selam', start=160)
    assert len(h.entries()) == 2


def test_history_merges_flicker():
    h = History()
    h.add('A', 'a', start=100)
    h.close_last(101)
    h.add('A', 'a', start=102)
    assert len(h.entries()) == 1


def test_log_masks_the_key(tmp_path):
    logs.setup_logging(str(tmp_path), lambda: ['gizli-anahtar'])
    log = logging.getLogger('sfe.deneme')
    log.warning('istek %s', 'x gizli-anahtar y')
    try:
        raise RuntimeError('hata gizli-anahtar')
    except RuntimeError:
        log.exception('oldu')
    log.debug('ayrıntı kapalı')
    text = (tmp_path / 'sfe.log').read_text(encoding='utf-8')
    logs.setup_logging(str(tmp_path), lambda: [])
    assert 'gizli-anahtar' not in text and text.count('***') == 3 and 'RuntimeError' in text and 'ayrıntı' not in text


@pytest.mark.parametrize('code, text, ctrl, alt, shift, expected', [
    (0x76, '', False, False, False, 'f7'), (0x54, '\x14', True, False, False, 'ctrl+t'),
    (0x54, '', True, False, True, 'ctrl+shift+t'), (0x21, '', False, False, False, 'page up'),
    (0x70, '', False, True, False, 'alt+f1'), (0x11, '', True, False, False, ''), (0, '', False, False, False, '')])
def test_hotkey_from_key_event(code, text, ctrl, alt, shift, expected):
    from core.hotkeys import from_key_event
    assert from_key_event(code, text, ctrl, alt, shift) == expected


def test_overlay_placement(settings):
    from ui.overlay import intersects, monitor_for, place
    screens = [{'left': -1920, 'top': 0, 'width': 3840, 'height': 1080},
               {'left': 0, 'top': 0, 'width': 1920, 'height': 1080}, {'left': -1920, 'top': 0, 'width': 1920, 'height': 1080}]
    assert monitor_for(settings, screens) == screens[1]
    settings.update(left=-1500, top=900, width=1000, height=100)
    left = monitor_for(settings, screens)
    assert left == screens[2]
    assert place((400, 60), settings, left) == (-1160, 30)
    expected = {'bolge_ustu': (-1200, 832), 'bolge_alti': (-1200, 1008), 'bolge_uzeri': (-1200, 920)}
    for mode, position in expected.items():
        settings['konum_modu'] = mode
        assert place((400, 60), settings, left) == position
        assert intersects(*position, 400, 60, settings) == (mode == 'bolge_uzeri')
    settings.update(top=1000, height=70, konum_modu='bolge_alti')
    assert place((400, 60), settings, left)[1] == 1020  # ekrandan taşmaz


def test_selection_normalize():
    from ui.selector import normalize
    assert normalize(300, 200, -100, 50) == {'left': -100, 'top': 50, 'width': 400, 'height': 150}
    assert normalize(0, 0, 10, 100) is None


def test_color_pick_range():
    import cv2
    import numpy as np
    from ui.pages import range_from_pixel
    yellow, white = (np.full((3, 3, 4), c, np.uint8) for c in ((40, 220, 255, 255), (250, 250, 250, 255)))
    r = range_from_pixel(yellow)
    h = cv2.cvtColor(yellow[..., :3], cv2.COLOR_BGR2HSV)[0, 0, 0]
    assert r['renk_alt_sinir_h'] <= h <= r['renk_ust_sinir_h'] and r['renk_alt_sinir_s'] > 60
    r = range_from_pixel(white)
    assert (r['renk_alt_sinir_h'], r['renk_ust_sinir_h'], r['renk_alt_sinir_v']) == (0, 180, 200)


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows')
def test_dpapi_and_single_instance():
    token = winapi.dpapi_protect('şifre-123')
    assert token and 'şifre' not in token and winapi.dpapi_unprotect(token) == 'şifre-123'
    assert winapi.dpapi_unprotect('bozuk') is None
    assert winapi.acquire_single_instance('SFE_test_' + str(os.getpid()))


def test_history_channels_do_not_mix():
    """Ek alanlardan gelen satırlar, asıl altyazının bitiş zamanını ve tamamlanan satırını bozmaz."""
    h = History()
    h.add('We ha', 'Bi', start=1)
    h.add('Quest', 'Görev', start=2, channel=1)
    h.add('We have to go.', 'Gitmeliyiz.', start=3, replace=True)
    h.close_last(5, channel=1)
    assert [(e.source, e.start, e.end) for e in h.entries()] == [('Quest', 2, 5), ('We have to go.', 1, 0.0)]
