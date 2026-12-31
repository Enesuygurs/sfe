"""İş akışı: sahte ekran, sahte OCR ve sahte çeviriyle; zamanlama dışında gerçek kod çalışır."""
import time

import numpy as np
import pytest

from core import pipeline as pl
from core.history import History
from core.ocr import OcrError, ReadResult
from core.pipeline import Pipeline
from core.translate import Translation, TranslationError


class Screen:
    """Ekrandaki metni kodlayan sahte kare; aynı metin aynı kareyi verir."""

    def __init__(self):
        self.script, self.text = [], ''

    def grab(self, _region):
        if self.script:
            self.text = self.script.pop(0)
        img = np.zeros((40, 400), np.uint8)
        for i, c in enumerate(self.text[:39]):
            img[5:5 + ord(c) % 30 + 2, i * 10:i * 10 + 8] = 255
        img[0, 0] = 1
        self.last = self.text
        return img


class FakeReader:
    def __init__(self, screen):
        self.screen, self.reads, self.error = screen, 0, None

    def retry_all_modes(self):
        pass

    def signature(self, img, _s):
        return img

    def read(self, _img, _s):
        self.reads += 1
        if self.error:
            raise self.error
        text = self.screen.last
        return ReadResult(text=text, confidence=90, reason='ok' if text else 'metin_yok')


class FakeTranslator:
    def __init__(self):
        self.calls, self.fail, self.delay = [], [], 0

    def translate(self, text, _s, context=None):
        self.calls.append((text, context))
        time.sleep(self.delay)
        if self.fail:
            raise TranslationError(self.fail.pop(0))
        return Translation(f'[{text}]', 'deepl')


@pytest.fixture
def app(settings, monkeypatch):
    settings.update(width=400, height=40, kontrol_araligi=0.05)
    monkeypatch.setattr(pl, 'CHECK_GAP', 0.01)
    screen, events = Screen(), []
    p = Pipeline(settings, FakeReader(screen), FakeTranslator(), History(), events.append, grab=screen.grab)
    p.screen, p.events = screen, events
    p.shown = lambda: [e['text'] for e in events if e['type'] == 'ceviri']
    yield p
    p.stop()


def scan(p, *texts):
    """Taramayı elle ilerletir, bekleyen çevirileri hemen yapar."""
    for text in texts:
        p.screen.text = text
        p.scan_once()
        while p._jobs:
            p.translate_job(p._jobs.popleft())


def wait_for(condition, timeout=5):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, 'zaman aşımı'
        time.sleep(0.01)


def test_repeats_are_not_translated_again(app):
    scan(app, 'Hello there.', 'Hello there.', 'Hello there.', 'Something new.')
    assert app.shown() == ['[Hello there.]', '[Something new.]']
    assert app.reader.reads == 2 and app.stats['atlanan'] == 2
    assert [e['type'] for e in app.events].count('canli') == 2


def test_context_is_previous_lines_only(app):
    app.settings['baglam_satir_sayisi'] = 2
    scan(app, 'One line.', 'Two lines here.', 'Three things now.', 'Four more words.')
    assert [c for _, c in app.translator.calls] == [None, 'One line.', 'One line.\nTwo lines here.',
                                                    'Two lines here.\nThree things now.']
    app.settings['baglam_satir_sayisi'] = 0
    scan(app, 'Completely fresh.')
    assert app.translator.calls[-1][1] is None


def test_same_line_reappears_after_blank(app):
    scan(app, 'Yes, sir.', '', '', 'Yes, sir.')
    assert app.shown() == ['[Yes, sir.]'] * 2
    scan(app, '', 'Yes, sir.')  # tek boş kare OCR kaçırmasıdır, yeniden gösterilmez
    assert len(app.shown()) == 2


def test_typed_text_is_translated_when_finished(app):
    app.screen.script = ['Once', 'Once upon', 'Once upon a ti', 'Once upon a time.']
    app.scan_once()
    assert [j.text for j in app._jobs] == ['Once upon a time.']


def test_late_continuation_replaces_line(app):
    app.settings['yazim_bekleme'] = 0
    scan(app, 'I was thinking', 'I was thinking about you.')
    assert [e['replace'] for e in app.events if e['type'] == 'ceviri'] == [False, True]
    assert [e.source for e in app.history.entries()] == ['I was thinking about you.']


def test_short_text_ignored_and_corrections(app):
    app.settings.update(kaynak_metin_min_uzunluk=4, kaynak_duzeltmeleri='vvar => war', ceviri_duzeltmeleri='war => savaş')
    scan(app, 'abc', 'The vvar is over.')
    assert app.translator.calls == [('The war is over.', None)] and app.shown() == ['[The savaş is over.]']


def test_same_language_shows_source(app):
    app.settings['hedef_dil'] = 'EN-US'
    scan(app, 'No need to translate.')
    assert app.shown() == ['No need to translate.'] and not app.translator.calls


def test_threads_pause_once_and_retry(app, monkeypatch):
    monkeypatch.setattr(pl, 'RETRY_DELAYS', (0.05, 0.05))
    app.screen.text = 'First line.'
    app.start()
    time.sleep(0.2)
    assert not app.translator.calls  # duraklatılmış başlar
    app.translate_once()
    wait_for(lambda: app.shown() == ['[First line.]'])
    time.sleep(0.2)
    assert len(app.translator.calls) == 1 and app.paused
    app.translator.fail = ['ag']
    app.screen.text = 'Second line.'
    app.set_paused(False)
    wait_for(lambda: '[Second line.]' in app.shown())
    assert {'type': 'hata', 'kind': 'ag'} in app.events


def test_result_after_pause_is_dropped(app):
    app.translator.delay = 0.3
    app.screen.text = 'Slow answer.'
    app.start()
    app.set_paused(False)
    wait_for(lambda: app.translator.calls)
    app.set_paused(True)
    time.sleep(0.5)
    assert app.shown() == []


def test_slow_service_does_not_block_and_drops_old(app):
    app.translator.delay = 0.4
    app.start()
    app.set_paused(False)
    for i in range(6):
        app.screen.text = f'{"abcdef"[i] * 2} sentence number {i} is {"xyzuvw"[i] * 9}.'
        time.sleep(0.12)
    wait_for(lambda: app.shown() and 'number 5' in app.shown()[-1])
    assert len(app.translator.calls) < 6


def test_ocr_error_pauses(app):
    app.reader.error = OcrError('yol')
    app.start()
    app.set_paused(False)
    wait_for(lambda: {'type': 'ocr_hatasi', 'kind': 'yol'} in app.events)
    assert app.paused
