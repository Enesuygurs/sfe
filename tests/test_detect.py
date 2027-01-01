"""Altyazı dilini tanıma: emin olunca geçer, yabancı isim ve kısa sözde yerinde kalır."""
import pytest

from core import pipeline as pl
from core.detect import LATIN, LanguageWatcher, guess

# RapidOCR'ın okuduğu gibi: aksanların bir bölümü kayıp
SCRIPTS = {
    'eng': ('I told you not to open that door.', 'She never came back from the forest.'),
    'tur': ('Butun gece neredeydin?', 'Yapabilecegimiz hicbir sey yok.'),
    'deu': ('Ich habe dir gesagt, mach die Tur nicht auf.', 'Morgen wird alles anders sein.'),
    'fra': ("Je t'avais dit de ne pas ouvrir cette porte.", 'Les soldats arrivent, cache-toi !'),
    'spa': ('Te dije que no abrieras esa puerta.', 'Gracias por salvarme la vida.'),
    'ita': ('Ti avevo detto di non aprire quella porta.', 'Grazie per avermi salvato la vita.'),
    'por': ('Eu disse para nao abrir aquela porta.', 'Voce ouviu o que ele disse?'),
    'nld': ('Ik zei toch dat je die deur niet moest openen.', 'Mijn vader heeft dit huis gebouwd.'),
    'pol': ('Mowilem ci, zebys nie otwieral tych drzwi.', 'Dziekuje, ze uratowales mi zycie.'),
}


@pytest.mark.parametrize('lang', LATIN)
def test_two_lines_decide(lang):
    other, watcher = 'eng' if lang != 'eng' else 'deu', LanguageWatcher()
    first, second = SCRIPTS[lang]
    assert watcher.add(first, other, 'JA') is None and watcher.add(second, other, 'JA') == lang


def test_stays_when_not_sure():
    watcher = LanguageWatcher()
    for line in ("C'est la vie.", 'Merci beaucoup!', 'Hans, Klaus!', 'I told you not to open it.', 'Je ne sais quoi, as they say.',
                 'Auf Wiedersehen, my friend.', 'We have to go now, Marco.', 'TAe tbl 6bis bco houb?', 'e th byb ycho hiy?'):
        assert watcher.add(line, 'eng', 'TR') is None
    a, b = SCRIPTS['deu']
    assert [watcher.add(t, 'eng', 'TR') for t in (a[:30], a, a)] == [None] * 3  # aynı satırın yazılışı iki satır sayılmaz
    assert [watcher.add(t, 'eng', 'DE') for t in (b, a)] == [None] * 2          # zaten hedef dilde
    watcher.rejected.add('deu')
    assert [watcher.add(t, 'eng', 'TR') for t in (b, a)] == [None] * 2


def test_chinese_is_known_but_never_chosen():
    assert guess('我告诉过你不要开那扇门。')[0] == 'chi_sim' and 'chi_sim' not in LATIN


def run(settings, lines, monkeypatch, **change):
    import numpy as np
    from core.history import History
    from core.ocr import ReadResult
    settings.update(width=400, height=40, **change)
    events, now = [], {'text': ''}

    class Reader:
        retry_all_modes = staticmethod(lambda: None)
        signature = staticmethod(lambda img, _s: img)
        read = staticmethod(lambda _img, _s: ReadResult(text=now['text'], confidence=95, reason='ok'))
    monkeypatch.setattr(pl.time, 'monotonic', iter(range(100, 10 ** 6, 100)).__next__)
    monkeypatch.setattr(pl.rapid, 'installed', lambda: True)
    monkeypatch.setattr(pl.rapid, 'shared', lambda: type('R', (), {'read': lambda self, img: (now['latin'], 97)})())
    grab = lambda _r: np.full((40, 400), now['shade'], np.uint8)
    p = pl.Pipeline(settings, Reader(), None, History(), events.append, grab=grab)
    for i, (text, latin) in enumerate(lines):
        now.update(text=text, latin=latin, shade=i * 60 + 20)
        p.scan_once()
    return [e['lang'] for e in events if e['type'] == 'dil']


def test_pipeline_reports_the_language(settings, monkeypatch):
    a, b = SCRIPTS['deu']
    assert run(settings, [(a, ''), (b, '')], monkeypatch) == ['deu']
    assert run(settings, [(a, ''), (b, '')], monkeypatch, otomatik_dil=False) == []
    a, b = SCRIPTS['eng']  # Rusça seçiliyken Latin yazı yanlış harflerle okunur, RapidOCR'ın okuduğuna bakılır
    assert run(settings, [('Шпеге', a), ('Бфе', b)], monkeypatch, kaynak_dil='rus', otomatik_dil=True) == ['eng']
