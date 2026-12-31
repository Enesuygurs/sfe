"""Yakalama yöntemleri, RapidOCR'a geçiş, oyuna bağlı profiller, sürüm denetimi ve Windows'la başlama."""
import numpy as np
import pytest

import config_manager as cfg
from core import capture, ocr, rapid, update, winapi
from core.ocr import OcrError, Reader, ReadResult

REGION = {'left': 0, 'top': 0, 'width': 20, 'height': 10}
BLACK, WHITE = np.zeros((10, 20, 4), np.uint8), np.full((10, 20, 4), 255, np.uint8)


@pytest.fixture(autouse=True)
def fresh():
    capture.set_method('otomatik')
    yield
    capture.set_method('otomatik')


def test_black_picture_switches_to_dxgi(monkeypatch):
    calls = []
    monkeypatch.setattr(capture, 'grab_gdi', lambda r: calls.append('gdi') or BLACK)
    monkeypatch.setattr(capture, 'grab_dxgi', lambda r: calls.append('dxgi') or WHITE)
    assert capture.grab(REGION) is WHITE and calls == ['gdi', 'dxgi']
    assert capture.grab(REGION) is WHITE and calls == ['gdi', 'dxgi', 'dxgi']  # artık doğrudan DXGI
    capture.set_method('gdi')
    assert capture.grab(REGION) is BLACK


def test_falls_back_to_gdi(monkeypatch):
    monkeypatch.setattr(capture, 'grab_gdi', lambda r: WHITE)
    monkeypatch.setattr(capture, 'grab_dxgi', lambda r: None)
    capture.set_method('dxgi')
    assert capture.grab(REGION) is WHITE


class Script:
    """Okuyucunun iki motorunu taklit eder."""

    def __init__(self, monkeypatch, tesseract, rapid_text):
        self.calls = []
        self.tesseract, self.rapid = tesseract, rapid_text
        monkeypatch.setattr(rapid, 'available', lambda lang: True)
        monkeypatch.setattr(Reader, '_get_engine', lambda r, s: None)
        monkeypatch.setattr(Reader, '_read_mode', lambda r, e, i, mode, s: self.answer('t', self.tesseract, mode))
        monkeypatch.setattr(Reader, '_read_rapid', lambda r, i, s: self.answer('r', self.rapid, 'rapid'))

    def answer(self, who, value, mode):
        self.calls.append(who)
        if isinstance(value, Exception):
            raise value
        return ReadResult(text=value[0], confidence=value[1], mode=mode)

    def read(self, reader):
        self.calls.clear()
        return reader.read(WHITE, dict(cfg.DEFAULTS, isleme_modu='otomatik')).text


def test_hybrid_reader(monkeypatch, tmp_path):
    reader = Reader(str(tmp_path))
    script = Script(monkeypatch, ('Easy line', 95), ('Easy line', 99))
    assert script.read(reader) == 'Easy line' and script.calls == ['t']  # kolay: RapidOCR hiç çalışmaz
    script.tesseract, script.rapid = ('Hrd lne', 60), ('Hard line', 97)
    assert script.read(reader) == 'Hard line' and 'r' in script.calls
    assert script.read(reader) == 'Hard line' and script.calls == ['r']  # zor sahnede Tesseract beklenmez
    script.tesseract = script.rapid = ('Easy again', 95)
    for _ in range(ocr.RECHECK):
        script.read(reader)
    assert script.read(reader) == 'Easy again' and script.calls == ['t']  # kolaylaşınca geri döner


def test_hybrid_on_empty_scene_uses_one_engine(monkeypatch, tmp_path):
    reader = Reader(str(tmp_path))
    script = Script(monkeypatch, ('', 0), ('', 0))
    for _ in range(4):
        script.read(reader)
    script.read(reader)
    assert script.calls == ['r']
    script.tesseract = script.rapid = ('Now a line', 95)
    assert script.read(reader) == 'Now a line'
    assert script.read(reader) == 'Now a line' and script.calls == ['t']


def test_hybrid_works_without_tesseract(monkeypatch, tmp_path):
    script = Script(monkeypatch, OcrError('yol'), ('A line', 95))
    assert script.read(Reader(str(tmp_path))) == 'A line'


def test_rapid_reads_text_on_busy_background(tmp_path):
    pytest.importorskip('rapidocr_onnxruntime')
    import cv2
    noise = np.random.default_rng(1).integers(0, 200, (5, 50, 3), dtype=np.uint8)
    img = cv2.resize(noise, (900, 80), interpolation=cv2.INTER_CUBIC)
    for color, thick in (((0, 0, 0), 9), ((255, 255, 255), 2)):
        cv2.putText(img, 'We have to leave now', (60, 52), cv2.FONT_HERSHEY_SIMPLEX, 1.2, color, thick, cv2.LINE_AA)
    img = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
    result = Reader(str(tmp_path)).read(img, dict(cfg.DEFAULTS, ocr_motoru='rapid', tesseract_yolu=''))
    assert result.text == 'We have to leave now' and result.confidence > 80


def test_reading_order():
    boxes = [(200, 2, 50, 20, 'world', 90), (0, 0, 90, 20, 'Hello', 90), (0, 40, 90, 20, 'second', 90)]
    assert [[b[4] for b in line] for line in rapid.order_lines(boxes)] == [['Hello', 'world'], ['second']]


def test_profiles_are_linked_to_one_game():
    cfg.save_profile('A'), cfg.save_profile('B')
    try:
        cfg.link_profile('A', 'oyun.exe')
        assert cfg.profile_games() == {'oyun.exe': 'A'}
        cfg.link_profile('B', 'oyun.exe')  # oyun yalnızca bir profile bağlı olabilir
        assert cfg.profile_games() == {'oyun.exe': 'B'} and cfg.profile_game('A') == ''
        cfg.save_profile('B')  # güncellemek bağı koparmaz
        assert cfg.profile_game('B') == 'oyun.exe'
        cfg.load_profile('B')
        cfg.link_profile('B', '')
        assert cfg.profile_games() == {}
    finally:
        cfg.delete_profile('A'), cfg.delete_profile('B')


@pytest.mark.parametrize('tag, expected', [('v2.0.1', '2.0.1'), ('v2.0.0', None), ('v1.9', None), ('v2.10.0', '2.10.0'), ('', None)])
def test_update_check(monkeypatch, tag, expected):
    class Response:
        def raise_for_status(self): pass
        def json(self): return {'tag_name': tag, 'html_url': 'https://github.com/Enesuygurs/sfe/releases/tag/' + tag}
    monkeypatch.setattr(update.requests, 'get', lambda *a, **k: Response())
    found = update.newer_release('2.0.0')
    assert (found and found[0]) == expected


def test_autostart_uses_own_registry_key(monkeypatch):
    if not winapi.IS_WINDOWS:
        pytest.skip('yalnızca Windows')
    import winreg
    monkeypatch.setattr(winapi, 'RUN_KEY', r'Software\SFE-test')
    try:
        assert not winapi.autostart_enabled()
        winapi.set_autostart(True)
        assert winapi.autostart_enabled() and winapi.autostart_command().endswith('--tepsi')
        winapi.set_autostart(False), winapi.set_autostart(False)
        assert not winapi.autostart_enabled()
    finally:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r'Software\SFE-test')
