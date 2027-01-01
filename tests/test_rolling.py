"""Kelime kelime akan altyazı: her kelime bir kez ve öbek hâlinde verilir; sıradan altyazıya karışılmaz."""
from core.rolling import RollingCaption, news

WORDS = ('so today we are going to talk about something different i have been working on this project for three years '
         'and honestly nobody believed it would work the first prototype caught fire on day two').split()


def play(rolling, words, line=7, gap=0.4):
    now, chunks, first = 0.0, [], None
    for n in range(1, len(words) + 1):
        now += gap
        row = (n - 1) // line
        text = ' '.join(words[max(0, row - 1) * line:row * line] + ['-'] * (n % 3 == 0) + words[row * line:n])
        on, chunk = rolling.feed(text, now)
        first = n if on and first is None else first
        chunks += [chunk] if chunk else []
    chunks += [rolling.feed(text, now + 2)[1]]
    return first, chunks


def test_every_word_once_in_chunks():
    first, chunks = play(RollingCaption(), WORDS)
    assert first <= 6 and ' '.join(chunks).split() == WORDS[first:] and len(chunks) <= 5


def test_ordinary_subtitles_are_left_alone():
    rolling = RollingCaption()
    lines = ['Where did you put the keys?', 'It is not over yet, captain.', 'It is not over yet, captain. Not for me.', 'We have to leave.', 'We have to leave now.']
    assert not any(rolling.feed(text, i * 1.5)[0] for i, text in enumerate(line for line in lines for _ in range(3)))


def test_returns_to_normal_when_the_caption_changes():
    rolling = RollingCaption()
    play(rolling, WORDS)
    answers = [rolling.feed('A completely new sentence is here.', 60 + i)[0] for i in range(3)]
    assert answers == [True, True, False] and not rolling.active


def test_misread_last_word_does_not_break_the_link():
    assert news('we had no money'.split(), 'we had no mony and almost'.split()) == ['and', 'almost']
    assert news('we had no xx'.split(), 'we had no money and'.split()) == ['and']
    assert news('we had no money'.split(), 'something else entirely here'.split()) is None
