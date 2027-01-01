import pytest

from core.speakers import split_speakers, translate_spoken
from core.translate import Translation


@pytest.mark.parametrize('text, parts', [
    ('Mira: Where are we?', [('Mira', 'Where are we?')]),
    ('GUARD 2 : Stop!', [('GUARD 2', 'Stop!')]),
    ('Dr. Mira: Sit down.', [('Dr. Mira', 'Sit down.')]),
    ('Lady of the Lake: Take it.', [('Lady of the Lake', 'Take it.')]),
    ('Mira: Hi. Jon: Hello! Come in.', [('Mira', 'Hi.'), ('Jon', 'Hello! Come in.')]),
    ('No. Mira: Yes.', [(None, 'No.'), ('Mira', 'Yes.')]),
    ('Охранник: Стой!', [('Охранник', 'Стой!')]), ('ミラ：こんにちは', [('ミラ', 'こんにちは')]), ('경비병: 멈춰!', [('경비병', '멈춰!')])])
def test_names_are_split(text, parts):
    assert split_speakers(text) == parts


@pytest.mark.parametrize('text', ['We leave at 10:30 today.', 'Quest: find the old key', 'Chapter 2: The End', 'The plan is simple: we run.', 'Mira:',
                                  'See http://example.com now', 'Hello, Mira: wait', '注意：危険', 'Dikkat: kapı kapanıyor', 'Remember: never go back.'])
def test_sentences_are_not_split(text):
    assert split_speakers(text) == [(None, text)]


class Fake:
    def __init__(self):
        self.calls = []

    def translate(self, text, _s, context=None):
        self.calls.append(text)
        return Translation(f'[{text}]', 'x', ms=10)


def test_only_the_words_are_translated(settings):
    settings['sozluk'] = 'Guard => Muhafız'
    fake = Fake()
    r = translate_spoken(fake, 'Mira: Run! Guard: Stop!', settings, finish=lambda t: t.replace('Run', 'Kaç'))
    assert fake.calls == ['Run!', 'Stop!']
    assert (r.text, r.plain, r.names, r.ms) == ('Mira: [Kaç!]\nMuhafız: [Stop!]', '[Kaç!]\n[Stop!]', ['Mira', 'Muhafız'], 20)
    settings['konusani_ayir'] = False
    assert translate_spoken(fake, 'Mira: Run!', settings).text == '[Mira: Run!]'
