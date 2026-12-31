import pytest

from core.textutil import (apply_rules, clean_text, is_growing, is_same, long_enough, looks_complete, parse_rules)


@pytest.mark.parametrize('raw, expected', [
    ('Hello world.', 'Hello world.'),
    ('Heeeello friends', 'Heello friends'),
    ('It costs 1000 gold.', 'It costs 1000 gold.'),
    ('2 hours later', '2 hours later'),
    ('He is well-known: 9:30, 50%', 'He is well-known: 9:30, 50%'),
    ('Wait......what', 'Wait...what'),
    ('| think so', 'I think so'),
    ('Ünlü şarkı', 'Ünlü şarkı'),
    ('Привет, мир!', 'Привет, мир!'),
    ('   spaced   out   ', 'spaced out'),
    ('Hi!!', 'Hi!!'),
    ('123', None), ('@@@ ### %%%', None), ('', None), ('??????????', None), ('a,.;:!?-,.;:', None),
])
def test_clean_text(raw, expected):
    assert clean_text(raw) == expected


def test_cjk_spaces_removed():
    assert clean_text('今日 は いい 天気', 'jpn') == '今日はいい天気'
    assert long_enough('はい', 3) and not long_enough('Hi', 3)


@pytest.mark.parametrize('new, old, same', [
    ('It is not over.', 'It is over.', False),
    ('Where are you going now?', 'Where are you going?', False),
    ('Take 100 coins from the chest.', 'Take 200 coins from the chest.', False),
    ('I think we should leave before dark.', 'l think we shou1d leave before dark.', True),
    ('We have been waiting here.', 'We have been waitinq here.', True),
    ('We have been waiting here .', 'We have been waiting here.', True),
    ('Completely different line', 'It is over.', False),
    ('Hello', '', False),
])
def test_is_same(new, old, same):
    assert is_same(new, old, 0.8) is same


def test_plain_similarity_keeps_old_behaviour():
    assert is_same('It is not over.', 'It is over.', 0.8, smart=False)


def test_typing_helpers():
    assert is_growing('Once upon a ti', 'Once upon')
    assert not is_growing('Once', 'Once upon') and not is_growing('Something else', 'Once upon')
    assert looks_complete('Really?"') and looks_complete('そうだ。') and not looks_complete('I was going')


def test_rules():
    rules = parse_rules('# yorum\nvv => w\nJohn => Can\nbozuk satır\n => bos\nC++ => dil\nx => \\1')
    assert apply_rules('John ve Johnny, C++ vv x', rules) == 'Can ve Johnny, dil w \\1'
