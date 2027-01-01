"""Altyazının yerini bulma: satır seçimi, pencere izleme ve alan hafızası sahte ekranla; algılama RapidOCR ile."""
import numpy as np
import pytest

from core import finder

SIZE = (1920, 1080)


def line(text, y, x=None, h=40):
    w = len(text) * 18
    return ((SIZE[0] - w) / 2 if x is None else x, y, w, h), text


class Screen:
    """Kareleri sırayla Seeker'a verir."""

    def __init__(self):
        self.seeker, self.now = finder.Seeker(), 0.0

    def show(self, *lines, times=1):
        found = None
        for _ in range(times):
            self.now += 0.6
            texts = dict(lines)
            found = self.seeker.step([box for box, _ in lines], SIZE, lambda g: ' '.join(texts[b] for b in g), self.now) or found
        return found


MENU = line('Settings and more', 1000, x=20)


def test_first_subtitle_in_an_empty_place_is_enough():
    s = Screen()
    assert s.show(MENU, times=4) is None
    left, top, width, height = s.show(MENU, line('We should go now.', 950))
    assert top < 920 and top + height > 990 and width >= 0.7 * 1920 - 1 and abs(left + width / 2 - 960) <= 1


def test_text_already_there_needs_a_change():
    s = Screen()
    assert s.show(line('We should go now.', 950), times=5) is None
    assert s.show(line('I will wait for you here.', 950))


def test_static_and_growing_text_is_not_a_subtitle():
    s = Screen()
    assert s.show(MENU, line('Chapter 1', 300, x=100), times=3) is None
    for text in ('Dear', 'Dear all', 'Dear all, I am', 'Dear all, I am writing'):
        assert s.show(MENU, line(text, 600, x=100)) is None


def test_scrolling_page_is_ignored():
    s = Screen()
    for i in range(6):
        assert s.show(*[line(f'{w} paragraph of the page', 420 + 60 * k, x=200) for k, w in enumerate(('abcdefgh' * 9)[i * 7:i * 7 + 9])]) is None


def test_lowest_changing_line_wins():
    s = Screen()
    s.show(MENU, times=3)
    region = s.show(MENU, line('Mission: find the old harbour', 800), line('We should go now.', 980))
    assert region[1] > 850


def test_two_lines_are_one_block():
    rows = finder.merge_rows([b for b, _ in (line('Second line', 950), line('First line here', 900), line('far', 600))])
    assert sorted(len(g) for g in finder.blocks(rows)) == [1, 2]


class Windows:
    """Sahte masaüstü: front öndeki pencere; places pencerelerin yeri."""

    def __init__(self):
        self.front, self.places, self.hidden = 1, {1: (100, 50, *SIZE)}, False

    def target_window(self, _current):
        return self.front

    def window_area(self, w):
        return self.places.get(w)

    def is_open(self, w):
        return w in self.places

    def program_of(self, w):
        return f'oyun{w}.exe'

    def covered(self, _w, _region):
        return self.hidden

    def own_areas(self):
        return []


class Eyes:
    lines = ()

    def boxes(self, image):
        top = SIZE[1] - image.shape[0]  # arama görüntüsü pencerenin altına dayanır
        return [(x, y - top, w, h) for (x, y, w, h), _ in self.lines]

    def read(self, _image, group):
        return ' '.join(text for (x, _y, _w, _h), text in self.lines if any(x == b[0] for b in group))


@pytest.fixture
def area(tmp_path):
    sent, windows, eyes, shade = [], Windows(), Eyes(), [0]

    def grab(region):
        shade[0] = (shade[0] + 40) % 250  # görüntü her karede değişir
        return np.full((region['height'], region['width'], 4), shade[0], np.uint8)
    a = finder.AutoArea(grab, sent.append, lambda: a.text, finder.AreaMemory(str(tmp_path / 'alanlar.json')), windows=windows, eyes=eyes)
    a.text, a.sent_regions, a.win, a.eye, a.now = '', sent, windows, eyes, 0.0

    def run(seconds):
        for _ in range(round(seconds / 0.25)):
            a.now += 0.25
            a.tick(a.now)
    a.run = run
    return a


def find(a):
    a.run(3)
    a.eye.lines = [line('We should go now.', 950)]
    a.run(1)
    return a.sent_regions[-1]


def test_region_is_found_and_follows_the_window(area):
    region = find(area)
    assert region['top'] < 50 + 950 and region['left'] >= 100
    area.win.places[1] = (400, 200, *SIZE)
    area.run(0.25)
    assert area.sent_regions[-1] is None  # taşınırken okunmaz
    area.run(0.25)
    assert area.sent_regions[-1] == {**region, 'left': region['left'] + 300, 'top': region['top'] + 150}


def test_covered_window_is_not_read(area):
    region = find(area)
    area.win.hidden = True
    area.run(0.5)
    assert area.sent_regions[-1] is None
    area.win.hidden = False
    area.run(0.5)
    assert area.sent_regions[-1] == region


def test_known_program_needs_no_search(area):
    region = find(area)
    area.stop()
    area._clear()
    area.eye.lines = []
    area.run(1)
    assert area.sent_regions[-1] == region and not area.confirmed


def test_closed_window_releases_the_region(area):
    find(area)
    area.win.front, area.win.places = None, {}
    area.run(0.5)
    assert area.sent_regions[-1] is None and area.window is None


def test_region_grows_for_longer_lines(area):
    region = find(area)
    area.text = 'We should go now.'
    wide = 'This is a very long line that does not fit into the area at all, not even close to it'
    area.eye.lines = [line(wide, 950)]
    area.run(3)
    assert area.sent_regions[-1]['width'] > region['width']


def test_memory_survives_and_ignores_broken_files(tmp_path):
    path = tmp_path / 'a.json'
    finder.AreaMemory(str(path)).put('oyun.exe', SIZE, (1, 2, 300, 40))
    assert finder.AreaMemory(str(path)).get('oyun.exe', SIZE) == (1, 2, 300, 40)
    assert finder.AreaMemory(str(path)).get('oyun.exe', (800, 600)) is None
    path.write_text('[1', encoding='utf-8')
    assert finder.AreaMemory(str(path)).get('oyun.exe', SIZE) is None


def test_detection_on_a_busy_background():
    pytest.importorskip('rapidocr_onnxruntime')
    import cv2
    img = cv2.resize(np.random.default_rng(1).integers(0, 150, (20, 35, 3), dtype=np.uint8), SIZE, interpolation=cv2.INTER_CUBIC)
    text = 'We have to leave this place'
    w = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.5, 3)[0][0]
    for color, thick in (((0, 0, 0), 10), ((255, 255, 255), 3)):
        cv2.putText(img, text, ((1920 - w) // 2, 960), cv2.FONT_HERSHEY_SIMPLEX, 1.5, color, thick, cv2.LINE_AA)
    img = np.dstack([img, np.full((1080, 1920), 255, np.uint8)])
    eyes = finder.Eyes()
    rows = finder.merge_rows(eyes.boxes(img))
    assert len(rows) == 1 and 900 < rows[0][1] < 960 and abs(rows[0][2] - w) < 60
    assert eyes.read(img, rows).replace(' ', '') == text.replace(' ', '')


def test_growing_stops_at_the_text_beside_it(area):
    find(area)
    area.text = 'We should go now.'
    wide = line('This line is somewhat longer than the area that was found before, really', 950)
    menu = line('Options', 950, x=wide[0][0] - 220)
    area.eye.lines = [wide, menu]
    area.run(3)
    left = area.sent_regions[-1]['left'] - 100
    assert menu[0][0] + menu[0][2] < left < wide[0][0]


def test_moved_window_is_not_in_place(area):
    find(area)
    area._thread = True  # çalışıyor say
    assert area.in_place()
    area.win.places[1] = (400, 200, *SIZE)
    assert not area.in_place()


def test_rolling_credits_are_ignored():
    s = Screen()
    names = ('John Carter', 'Mary Stone', 'Alan Reed', 'Costumes', 'Music by', 'Directed by')
    for i in range(20):
        rows = [line(names[(q + i * 37 // 100) % 6], q * 100 + 100 - (i * 37) % 100) for q in range(3, 10)]
        assert s.show(*rows) is None


def test_first_line_is_provisional_until_a_second_one(area):
    area.run(3)
    area.eye.lines = [line('Achievement unlocked', 800)]  # bildirim
    area.run(2)
    assert area.sent_regions[-1] and not area.confirmed
    area.eye.lines = []
    area.run(3)
    area.eye.lines = [line('We should go now.', 1000)]  # asıl altyazı
    area.run(3)
    assert area.sent_regions[-1]['top'] + area.sent_regions[-1]['height'] > 1000 + 50
    area.eye.lines = [line('I will wait for you here.', 1000)]
    area.run(3)
    assert area.confirmed


def test_unreadable_language_uses_the_line_width():
    eyes = finder.Eyes('kor')
    a, b = eyes.read(None, [(100, 900, 500, 40)]), eyes.read(None, [(60, 900, 580, 40)])
    assert a and b and a != b and eyes.read(None, [(98, 900, 506, 40)]) == a


def test_browser_areas_are_not_remembered(tmp_path):
    memory = finder.AreaMemory(str(tmp_path / 'a.json'))
    memory.items['chrome.exe 1920x1080'] = [1500, 800, 300, 90]  # önceki sürümden kalan yanlış yer
    memory.put('msedge.exe', SIZE, (1, 2, 300, 40))
    assert memory.get('chrome.exe', SIZE) is None and memory.get('msedge.exe', SIZE) is None


def test_second_line_growing_under_a_longer_one_is_seen():
    s = Screen()
    first = 'the first line is the longer one'
    s.show(line(first, 900, x=500), line('and we', 950, x=500))
    before = s.seeker.spots[0].lines
    s.show(line(first, 900, x=500), line('and we go on', 950, x=500))
    assert s.seeker.spots[0].lines != before


def test_caption_is_found_although_the_video_edge_is_wrong():
    """Videonun sınırı yanlış bilinse de farklı uzunlukta, aynı yere ortalanan satırlar altyazıdır; duran yazılar sayılmaz."""
    from core.finder import Seeker
    seeker, found = Seeker(), None
    still = [(1500, 300 + 60 * i, 200, 24) for i in range(12)]  # yandaki liste
    lines = [('Where did you put the keys', 500), ('It is not over yet, captain', 700), ('We have to leave before dawn', 620)]
    for i in range(9):
        text, width = lines[i // 3]
        boxes = [*still, (560 - width // 2, 800, width, 36)]
        found = seeker.step(boxes, (1900, 1000), lambda g: text if g[0][1] == 800 else 'side title here', i * 0.8, (0, 0, 1900, 1000)) or found
    assert found and found[0] < 210 and found[0] + found[2] > 910 and found[1] < 800 < found[1] + found[3]


def test_still_text_does_not_block_the_search():
    """Ekran değiştikten sonra duran yazılar değişme sayılmaz; arama sürekli baştan başlamaz."""
    from core.finder import Seeker
    seeker = Seeker()
    for i in range(6):
        rows = [(200 + (i == 0) * 300, 400 + 70 * n, 260, 26) for n in range(7)]
        seeker.step(rows, (1900, 1000), lambda g: f'still line {g[0][1]}', i * 0.8)
    assert seeker.frames > 3 and not seeker.best
