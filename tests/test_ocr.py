"""Görüntü işleme ve gerçek Tesseract ile okuma. Tesseract kurulu değilse okuma testleri atlanır."""
import cv2
import numpy as np
import pytest

from core import imaging
from core.languages import download_language, find_tessdata, installed_languages
from core.ocr import OcrError, Reader
from core.winapi import find_tesseract

TESSERACT = find_tesseract()
needs_tesseract = pytest.mark.skipif(not TESSERACT, reason='Tesseract kurulu değil')


def frame(text, fg=(255, 255, 255), bg=(20, 20, 20), scale=1.2, size=(80, 900)):
    img = np.full((*size, 4), (*bg, 255), np.uint8)
    cv2.putText(img, text, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, scale, (*fg, 255), 2, cv2.LINE_AA)
    return img


@pytest.fixture
def settings():
    from config_manager import DEFAULTS
    return dict(DEFAULTS, isleme_modu='renk_filtresi')


@pytest.fixture(scope='module')
def reader(tmp_path_factory):
    r = Reader(str(tmp_path_factory.mktemp('veri')))
    yield r
    r.close()


@pytest.mark.parametrize('mode', ['renk_filtresi', 'gri_esik', 'adaptif_esik', 'otsu'])
def test_binarize_gives_dark_text_on_light(settings, mode):
    out = imaging.binarize(frame('Hello'), mode, settings)
    assert out.dtype == np.uint8 and set(np.unique(out)) == {0, 255} and (out == 255).mean() > 0.7


def test_hue_range_can_wrap_around_red(settings):
    settings.update(renk_alt_sinir_h=170, renk_ust_sinir_h=10, renk_alt_sinir_s=100, renk_ust_sinir_s=255)
    out = imaging.binarize(frame('RED', fg=(0, 0, 255)), 'renk_filtresi', settings)
    assert (out == 0).any()


def test_unchanged_frame_detection(settings):
    sign = lambda text: imaging.binarize(frame(text), 'renk_filtresi', settings)
    base = sign('It is over.')
    assert imaging.looks_unchanged(base, base.copy())
    speck = base.copy()
    speck[5, 5] = 0
    assert imaging.looks_unchanged(base, speck)
    assert not imaging.looks_unchanged(base, sign('It is over!'))
    assert not imaging.looks_unchanged(base, sign('')) and not imaging.looks_unchanged(None, base)
    assert not imaging.looks_unchanged(base, base[:40])


@needs_tesseract
@pytest.mark.parametrize('engine', ['otomatik', 'pytesseract'])
def test_both_engines_read(reader, settings, engine):
    settings.update(tesseract_yolu=TESSERACT, ocr_motoru=engine)
    result = reader.read(frame('Where are the keys?'), settings)
    assert result.text == 'Where are the keys?' and result.confidence > 80
    assert reader.engine_name == ('pytesseract' if engine == 'pytesseract' else 'dll')


@needs_tesseract
def test_auto_mode_reads_colored_and_dark_text(reader, settings):
    settings.update(tesseract_yolu=TESSERACT, isleme_modu='otomatik')
    yellow = frame('Follow the yellow line.', fg=(40, 220, 255))
    assert reader.read(yellow, dict(settings, isleme_modu='renk_filtresi')).text == ''
    assert reader.read(yellow, settings).text == 'Follow the yellow line.'
    assert reader.read(frame('Black on white.', (0, 0, 0), (240, 240, 240)), settings).text == 'Black on white.'


@needs_tesseract
def test_auto_mode_is_cheaper_while_screen_is_empty(reader, settings, monkeypatch):
    settings.update(tesseract_yolu=TESSERACT, isleme_modu='otomatik', ocr_motoru='tesseract')
    reader.retry_all_modes()
    modes, original = [], reader._read_mode
    monkeypatch.setattr(reader, '_read_mode', lambda e, i, mode, s: modes.append(mode) or original(e, i, mode, s))
    counts = []
    for _ in range(4):
        modes.clear()
        reader.read(np.zeros((80, 900, 4), np.uint8), settings)
        counts.append(len(modes))
    assert counts == [4, 2, 2, 2]
    reader.retry_all_modes()
    assert reader.read(frame('Back again.', fg=(40, 220, 255)), settings).text == 'Back again.'


@needs_tesseract
def test_empty_and_tiny_images(reader, settings):
    settings['tesseract_yolu'] = TESSERACT
    for size in ((80, 900), (10, 10)):
        result = reader.read(np.zeros((*size, 4), np.uint8), settings)
        assert result.text == '' and result.reason == 'metin_yok'


def test_missing_tesseract_and_language(reader, settings, tmp_path):
    settings['tesseract_yolu'] = str(tmp_path / 'yok.exe')
    with pytest.raises(OcrError) as e:
        reader.read(frame('x'), settings)
    assert e.value.kind == 'yol'
    if TESSERACT:
        settings.update(tesseract_yolu=str(tmp_path / 'tesseract.exe'), kaynak_dil='jpn')
        (tmp_path / 'tesseract.exe').write_bytes(b'')
        with pytest.raises(OcrError) as e:
            reader.read(frame('x'), settings)
        assert e.value.kind == 'dil'


def test_language_download(http_server, tmp_path):
    http_server.files['/tur.traineddata'] = b'x' * 20_000
    http_server.files['/deu.traineddata'] = b'kisa'
    url = http_server.url + '/{lang}.traineddata'
    seen = []
    download_language('tur', str(tmp_path), url, lambda *p: seen.append(p))
    assert seen[-1] == (20_000, 20_000) and installed_languages('', str(tmp_path)) == ['tur']
    assert find_tessdata('tur', '', str(tmp_path)) == str(tmp_path / 'tessdata')
    for lang in ('deu', 'fra'):  # eksik dosya ve 404: geride yarım dosya kalmaz
        with pytest.raises(Exception):
            download_language(lang, str(tmp_path), url)
    assert [p.name for p in (tmp_path / 'tessdata').iterdir()] == ['tur.traineddata']
    with pytest.raises(ValueError):
        download_language('../x', str(tmp_path), url)
