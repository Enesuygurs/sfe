"""Altyazı dosyası çevirme: biçim, zamanlar ve yarıda kalan iş. Ağa çıkılmaz."""
import time

import pytest

from core import subtitles
from core.subtitles import SubtitleError, SubtitleFile, SubtitleJob, target_path, wrap
from core.translate import TranslationError, Translator

SRT = '''1
00:00:01,000 --> 00:00:03,000
<i>Where are
we going?</i>

2
00:00:03,500 --> 00:00:05,000
- Mira: Run!
- Stop!

3
00:00:05,500 --> 00:00:06,000
♪ ♪

4
00:00:07,000 --> 00:00:08,000
{\\an8}Line one

still the same
'''


class Fake:
    def __init__(self):
        self.calls, self.fail, self.hook = [], [], None

    def translate_many(self, texts, _s, context=None):
        self.calls.append((list(texts), context))
        if self.hook:
            self.hook()
        if self.fail:
            raise TranslationError(self.fail.pop(0))
        return [t.upper() for t in texts]


def wait(job):
    end = time.monotonic() + 5
    while job.running and time.monotonic() < end:
        time.sleep(0.01)


def make(path, text, settings, **values):
    path.write_bytes(text.encode('utf-8'))
    settings.update(values)
    job = SubtitleJob(str(path), settings, Fake())
    return job


def test_srt_keeps_times_and_formatting(tmp_path, settings):
    job = make(tmp_path / 'film.en.srt', SRT.replace('\n', '\r\n'), settings)
    assert job.texts == ['Where are we going?', 'Run!', 'Stop!', 'Line one still the same'] and len(job.file.cues) == 3
    job.start(), wait(job)
    assert job.state == 'bitti' and job.output == str(tmp_path / 'film.tr.srt')
    assert open(job.output, encoding='utf-8-sig').read() == '''1
00:00:01,000 --> 00:00:03,000
<i>WHERE ARE WE GOING?</i>

2
00:00:03,500 --> 00:00:05,000
- Mira: RUN!
- STOP!

3
00:00:05,500 --> 00:00:06,000
♪ ♪

4
00:00:07,000 --> 00:00:08,000
{\\an8}LINE ONE STILL THE SAME
'''
    assert (tmp_path / 'film.en.srt').read_bytes() == SRT.replace('\n', '\r\n').encode() and len(list(tmp_path.iterdir())) == 2


def test_vtt_and_both_languages(tmp_path, settings):
    text = 'WEBVTT\n\nNOTE a comment\n\nintro\n00:01.000 --> 00:02.000 line:0\n<v Mira>Hello there\n\nSTYLE\n::cue {}\n\n00:03.000 --> 00:04.000\nBye\n'
    job = make(tmp_path / 'a.vtt', text, settings)
    job.keep_source = True
    job.start(), wait(job)
    assert open(job.output, encoding='utf-8').read() == text.replace('<v Mira>Hello there', '<v Mira>HELLO THERE\n<v Mira>Hello there').replace('Bye', 'BYE\nBye')


def test_stopped_and_failed_jobs_continue(tmp_path, settings, monkeypatch):
    text = ''.join(f'{i}\n00:00:{i:02},000 --> 00:00:{i:02},900\nLine {i} a\n\n' for i in range(1, 60))
    job = make(tmp_path / 'b.srt', text, settings, ceviri_servis='deepl')
    job.translator.hook = job.stop
    job.start(), wait(job)
    assert job.state == 'durdu' and job.done == 25 and not job.output
    job.translator.hook = None
    job.translator.fail = ['kota']
    job.start(), wait(job)
    assert (job.state, job.error, job.done) == ('hata', 'kota', 25)
    monkeypatch.setattr(Translator, 'COOLDOWN', {'ag': 0})
    job.translator.fail = ['ag', 'ag']
    job.start(), wait(job)
    assert job.state == 'bitti' and len(job.translator.calls) == 6
    assert job.translator.calls[-1] == ([f'Line {i} a' for i in range(51, 60)], 'Line 49 a\nLine 50 a')


def test_reading_errors_and_encodings(tmp_path, settings):
    with pytest.raises(SubtitleError):
        make(tmp_path / 'c.srt', 'Hello\n', settings)
    with pytest.raises(SubtitleError):
        SubtitleFile.read(str(tmp_path / 'yok.srt'))
    cue = '1\n00:00:01,000 --> 00:00:02,000\n{}\n'
    (tmp_path / 'd.srt').write_bytes(cue.format('Şimdi değil').encode('cp1254'))
    assert SubtitleFile.read(str(tmp_path / 'd.srt'), 'tur').cues[0].lines == ['Şimdi değil']
    (tmp_path / 'e.srt').write_bytes(cue.format('Привет').encode('utf-16'))
    assert SubtitleFile.read(str(tmp_path / 'e.srt')).cues[0].lines == ['Привет']


def test_output_name_and_wrapping(tmp_path):
    assert target_path(str(tmp_path / 'My.Film.srt'), 'EN-US') == str(tmp_path / 'My.Film.en.srt')
    (tmp_path / 'x.tr.srt').write_text('')
    assert target_path(str(tmp_path / 'x.eng.srt'), 'TR') == str(tmp_path / 'x.tr (2).srt')
    assert wrap('Kısa satır.') == ['Kısa satır.']
    lines = wrap('Bu köprüden yıllardır kimse geçmedi çünkü geçenler geri dönmedi.')
    assert len(lines) == 2 and abs(len(lines[0]) - len(lines[1])) < 15


def test_deepl_gets_lines_together(monkeypatch, settings):
    import deepl
    from types import SimpleNamespace as NS
    calls = []

    class Client:
        fail = False

        def __init__(self, *a, **k): pass
        def close(self): pass

        def translate_text(self, text, **options):
            calls.append((text, options.get('context')))
            if self.fail:
                raise deepl.QuotaExceededException('dolu')
            return [NS(text=t.upper()) for t in text] if isinstance(text, list) else NS(text=text.upper())
    monkeypatch.setattr(deepl, 'DeepLClient', Client)
    t = Translator()
    settings.update(api_anahtari='x', ceviri_servis='deepl', otomatik_gecis=False)
    assert t.translate_many(['a', 'b'], settings, 'önce') == ['A', 'B'] and calls == [(['a', 'b'], 'önce')]
    Client.fail = True
    with pytest.raises(TranslationError):
        t.translate_many(['c', 'd'], settings)
    assert len(calls) == 2  # kota doldu: satır satır yeniden istenmez
    settings['otomatik_gecis'] = True
    monkeypatch.setattr('core.translate.GoogleService.translate', lambda self, text, *a, **k: 'g:' + text)
    assert t.translate_many(['c', 'd'], settings) == ['g:c', 'g:d']
