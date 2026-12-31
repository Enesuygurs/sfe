"""Sesli okuma, sesten çeviri ve kelime defteri. Hoparlörden ses çıkmaz, model indirilmez."""
import hashlib
import json
import time
from collections import deque
from types import SimpleNamespace

import numpy as np
import pytest

from core import listen, speech
from core.listen import Listener, clean_speech
from core.speech import pick_voice
from core.words import WordBook


def wait_for(condition, seconds=3):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(0.01)
    assert condition()


def test_voice_choice():
    installed = {'a': ('Zira', 0x409), 'b': ('Tolga', 0x41F)}
    assert pick_voice('', 'TR', installed) == 'b' and pick_voice('', 'EN-GB', installed) == 'a'
    assert pick_voice('a', 'TR', installed) == 'a'          # kullanıcının seçimi önce gelir
    assert pick_voice('silinmiş', 'TR', installed) == 'b'
    assert pick_voice('', 'JA', installed) == ''


@pytest.mark.parametrize('text, expected', [
    ('[Music]', ''), (' (applause) ♪ ', ''), ('Hello there. [laughs]', 'Hello there.'), ('no no no no no no no no', ''),
    ('Thank you.', 'Thank you.')])
def test_notes_that_are_not_speech(text, expected):
    assert clean_speech(text, 'eng') == expected


class FakeVad:
    """Her iki blok bir konuşma parçasıdır."""

    def __init__(self):
        self.blocks, self.parts = [], deque()

    def accept_waveform(self, block):
        self.blocks.append(block)
        if len(self.blocks) == 2:
            self.parts.append(SimpleNamespace(samples=np.concatenate(self.blocks)))
            self.blocks = []

    def empty(self):
        return not self.parts

    @property
    def front(self):
        return self.parts[0]

    def pop(self):
        self.parts.popleft()


def test_listener_turns_speech_into_lines(tmp_path):
    lines, errors, asked = [], [], []

    class Recognizer:
        def __init__(self, *args):
            asked.append(args[:2])

        def read(self, samples):
            return f'line {int(samples[0])}' if samples[0] < 3 else ''

    def source():
        for i in (1, 1, 2, 2, 3, 3):
            yield np.full(4, i, np.float32)
            time.sleep(0.03)
    listener = Listener(str(tmp_path), lines.append, lambda: errors.append(1), source=source, recognizer=Recognizer, vad=FakeVad)
    listener.start('base', 'eng')
    wait_for(lambda: len(lines) == 2)
    assert lines == ['line 1', 'line 2'] and asked == [('base', 'eng')] and not errors
    listener.stop()
    assert not listener.active


def test_listener_ignores_own_voice_and_reports_errors(tmp_path):
    lines, errors = [], []

    def broken():
        yield np.zeros(4, np.float32)
        raise OSError('hoparlör yok')
    listener = Listener(str(tmp_path), lines.append, lambda: errors.append(1), muted=lambda: True, source=broken,
                        recognizer=lambda *a: None, vad=FakeVad)
    listener.start('base', 'eng')
    wait_for(lambda: errors)
    assert not lines


def test_model_download_checks_the_digest(http_server, monkeypatch, tmp_path):
    data = b'x' * 5000
    good = hashlib.sha256(data).hexdigest()
    blob = hashlib.sha1(b'blob 5000\0' + data).hexdigest()
    http_server.handler = lambda path, _b: (200, data)
    files = [('a.onnx', http_server.url + '/a', good), ('t.txt', http_server.url + '/t', blob)]
    monkeypatch.setattr(listen, 'model_files', lambda model: files)
    monkeypatch.setattr(listen.requests, 'head', lambda *a, **k: SimpleNamespace(headers={'Content-Length': '5000'}))
    seen = []
    assert not listen.installed('base', str(tmp_path))
    listen.download('base', str(tmp_path), seen.append)
    assert listen.installed('base', str(tmp_path)) and seen[-1] == 99
    files.append(('bozuk.onnx', http_server.url + '/b', '0' * 64))
    with pytest.raises(OSError):
        listen.download('base', str(tmp_path))
    assert not listen.installed('base', str(tmp_path))
    assert not [p for p in (tmp_path / 'ses_modelleri').iterdir() if 'bozuk' in p.name]


def test_word_book(tmp_path):
    path = tmp_path / 'kelimeler.json'
    book = WordBook(str(path))
    book.add('leave', 'ayrılmak', 'We have to leave.', 'Gitmeliyiz.')
    book.add('<tag>', 'a\tb')
    book.add('Leave', 'bırakmak', 'Leave it.', 'Bırak.')
    assert [w.source for w in WordBook(str(path)).entries()] == ['<tag>', 'Leave']
    out = tmp_path / 'anki.txt'
    assert book.export(str(out)) == 2
    lines = out.read_text(encoding='utf-8').splitlines()
    assert lines[0] == '#separator:tab' and lines[3] == '&lt;tag&gt;\t<b>a b</b>'
    assert lines[4] == 'Leave\t<b>bırakmak</b><br><br>Leave it.<br><i>Bırak.</i>'
    book.remove(book.entries()[:1])
    assert [w['source'] for w in json.loads(path.read_text(encoding='utf-8'))] == ['Leave']
    path.write_text('{bozuk', encoding='utf-8')
    assert WordBook(str(path)).entries() == [] and (tmp_path / 'kelimeler.json.bozuk').exists()


def test_loopback_works_in_new_threads():
    """Regresyon: COM iki kez açılınca kütüphane hata veriyordu. Yalnızca dinlenir, ses çalınmaz."""
    import threading
    soundcard = pytest.importorskip('soundcard')
    try:
        soundcard.default_speaker()
    except Exception:
        pytest.skip('hoparlör yok')
    results = []

    def run():
        try:
            source = listen.loopback()
            results.append(len(next(source)))
            source.close()
        except Exception as e:
            results.append(e)
    for _ in range(2):
        thread = threading.Thread(target=run)
        thread.start()
        thread.join(5)
    assert results == [listen.BLOCK, listen.BLOCK]
