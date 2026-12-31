"""Altyazının yerini bulma: satır seçimi sahte okuyucuyla, uçtan uca RapidOCR ile."""
import numpy as np
import pytest

from core import finder

SCREEN = {'left': 100, 'top': 0, 'width': 1920, 'height': 1080}


def line(text, y, x=None, h=40):
    w = len(text) * 18
    return ((1920 - w) / 2 if x is None else x, y, w, h, text, 95)


class Engine:
    def __init__(self, *frames):
        self.frames = list(frames)

    def boxes(self, _img):
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]


def find(engine, seconds=1.0):
    finder.FRAME_GAP = 0.02
    return finder.find(lambda area: None, [SCREEN], engine, seconds)


def test_changing_line_is_the_subtitle():
    menu = line('Settings and more', 1000, x=20)
    region = find(Engine([menu, line('We should go now.', 900)], [menu, line('I will wait for you here.', 900)]))
    assert region['top'] < 880 and region['top'] + region['height'] > 940
    assert region['width'] >= 0.7 * 1920 - 1 and abs(region['left'] - 100 + region['width'] / 2 - 960) <= 1


def test_static_line_is_accepted_after_timeout_and_nothing_is_none():
    assert find(Engine([line('A line that stays there', 850)]), 0.3)
    assert find(Engine([line('Title at the top', 40), line('left corner text', 900, x=10)]), 0.2) is None


def test_two_lines_are_one_block():
    both, _ = sorted(finder.blocks([line('Second line of the text', 950), line('First line of the text', 900), line('far', 600)]), key=len, reverse=True)
    assert [b[4] for b in both] == ['First line of the text', 'Second line of the text']


def test_real_frames():
    pytest.importorskip('rapidocr_onnxruntime')
    import cv2
    frames = []
    for i, text in enumerate(('We have to leave this place', 'Nobody told me about that')):
        img = cv2.resize(np.random.default_rng(i).integers(0, 150, (20, 35, 3), dtype=np.uint8), (1920, 1080), interpolation=cv2.INTER_CUBIC)
        w = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.5, 3)[0][0]
        for color, thick in (((0, 0, 0), 10), ((255, 255, 255), 3)):
            cv2.putText(img, text, ((1920 - w) // 2, 960), cv2.FONT_HERSHEY_SIMPLEX, 1.5, color, thick, cv2.LINE_AA)
        frames.append(np.dstack([img, np.full((1080, 1920), 255, np.uint8)]))
    region = finder.find(lambda area: frames.pop(0) if len(frames) > 1 else frames[0], [SCREEN], None, 8)
    assert region and region['top'] < 920 and region['top'] + region['height'] > 965


def test_changing_text_elsewhere_loses_to_the_lowest_line():
    page = [line(f'Paragraph line number {i}', 520 + 45 * i) for i in range(5)]
    first = [*page, line('Clock says eleven', 560 + 300), line('We should go now.', 980)]
    second = [*page, line('Weather is quite nice', 560 + 300), line('I will wait for you here.', 980)]
    assert find(Engine(first, second))['top'] > 900
