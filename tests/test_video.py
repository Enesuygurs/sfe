"""Videonun yeri: sayfadaki oynatıcı, tam ekran, kayan sayfa ve eski gölge ayarı."""
import cv2
import numpy as np

from core.video import VideoArea

W, H = 1600, 900
PLAYER = (80, 96, 1104, 672)


def page(i, box=PLAYER, shift=0):
    img = np.full((H, W, 4), 20, np.uint8)
    left, top, right, bottom = box
    noise = cv2.resize(np.random.default_rng(3).integers(0, 220, (8, 14, 4), dtype=np.uint8), (right - left, bottom - top), interpolation=cv2.INTER_CUBIC)
    for y in range(40):  # başlık, açıklama ve yan liste
        cv2.putText(img, 'Some title and words here', (90, 720 + y * 28 - shift), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (240,) * 4, 2)
        cv2.putText(img, f'Side item {y}', (1200, 60 + y * 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (240,) * 4, 2)
    img[top:bottom, left:right] = np.roll(noise, i * 31, 1)
    return img


def test_player_in_a_page():
    video = VideoArea()
    for i in range(8):
        assert not video.update(page(i), [])
    assert not video.full and all(abs(a - b) <= 32 for a, b in zip(video.rect, PLAYER))


def test_full_window():
    video = VideoArea()
    for i in range(8):
        video.update(page(i, (0, 0, W, H)), [])
    assert video.full


def test_scrolled_page_starts_again():
    video = VideoArea()
    for i in range(8):
        video.update(page(i), [])
    assert video.update(page(9, shift=47), []) and video.rect is None


def test_still_page_has_no_video():
    video = VideoArea()
    for _ in range(8):
        video.update(page(0), [])
    assert video.rect is None


def test_glow_around_the_player_is_not_video():
    """YouTube koyu temada videonun çevresini onun renkleriyle aydınlatır; sınır yine oynatıcıda bulunur."""
    video = VideoArea()
    left, top, right, bottom = PLAYER
    for i in range(8):
        img = page(i)
        glow = np.zeros((H, W), np.float32)
        glow[top:bottom, left:right] = 60
        glow = cv2.blur(cv2.blur(glow, (241, 241)), (241, 241)).astype(np.uint8)
        around = np.ones((H, W), bool)
        around[top:bottom, left:right] = False
        img[around] = cv2.add(img, cv2.merge([glow] * 4))[around]
        video.update(img, [])
    assert not video.full and all(abs(a - b) <= 32 for a, b in zip(video.rect, PLAYER))
