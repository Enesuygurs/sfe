"""Arayüz, gerçek pencere açmadan (offscreen) denenir: ayar bağlantıları, kısayollar, düzeltmeler, katman."""
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

import config_manager as cfg
from config_manager import SETTINGS
from core.history import History


class FakePipeline:
    paused, last_read = True, None

    def __init__(self):
        self.resets = 0

    def reset(self):
        self.resets += 1

    def set_paused(self, paused):
        self.paused = paused

    def hold(self, on):
        pass


class FakeHotkeys:
    def __init__(self):
        self.active = False

    def register(self):
        self.active = True
        return []

    def unregister(self):
        self.active = False


@pytest.fixture
def gui(config_dir, monkeypatch):
    from gui import GuiManager
    from core import imaging
    monkeypatch.setattr(imaging, 'grab', lambda region: np.zeros((region['height'], region['width'], 4), np.uint8))
    QApplication.instance() or QApplication([])
    translator = SimpleNamespace(reset=lambda: None, cache=SimpleNamespace(configure=lambda *a: None, clear=lambda: None))
    reader = SimpleNamespace(signature=lambda *a: None, read=lambda *a: None)
    g = GuiManager(FakePipeline(), reader, translator, History(), FakeHotkeys())
    yield g
    g._save.stop()
    g.tray.hide()
    g.overlay.clear()
    for page in g.window.pages.values():
        page.left()
    g.window.hide()
    g.window.deleteLater()
    cfg.load_interface_language(cfg.DEFAULTS['arayuz_dili'])
    QApplication.processEvents()


def control(gui, page, key):
    return gui.window.pages[page].fields[key].__self__


def test_every_setting_is_reachable(gui):
    shown = {key for page in gui.window.pages.values() for key in page.fields}
    assert set(cfg.SCHEMA) - {'top', 'left', 'width', 'height'} == shown


def test_change_is_applied_and_saved(gui, config_dir):
    gui.change({'hedef_dil': 'DE', 'font_boyutu': 9999})
    assert SETTINGS['hedef_dil'] == 'DE' and SETTINGS['font_boyutu'] == cfg.SCHEMA['font_boyutu'].hi
    assert control(gui, 'home', 'hedef_dil').currentData() == 'DE'
    assert control(gui, 'translation', 'hedef_dil').currentData() == 'DE'
    gui.flush()
    assert gui.pipeline.resets == 1
    assert 'hedef_dil = DE' in (config_dir / 'config.ini').read_text(encoding='utf-8')
    gui.change({'font_rengi': '#112233'})
    gui.flush()
    assert gui.pipeline.resets == 1  # yalnızca görünüm değişti: okunan metin unutulmaz


def test_text_is_committed_when_typing_ends(gui):
    field = control(gui, 'translation', 'api_anahtari')
    QTest.keyClicks(field, 'sahte')
    assert SETTINGS['api_anahtari'] == ''
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert SETTINGS['api_anahtari'] == 'sahte'


def test_language_and_theme_rebuild_the_window(gui):
    from ui.theme import C, LIGHT
    gui.window.go('general')
    gui.change({'arayuz_dili': 'EN', 'tema': 'acik'})
    gui.flush()
    assert gui.window.nav['home'].text() == 'Home' and gui.window.current == 'general' and C.bg == LIGHT['bg']


def test_consecutive_hotkey_captures_keep_hotkeys_off(gui):
    """Regresyon: önceki alanın bekleyen açılışı, yeni alan tuş beklerken F10'u devreye sokup programı kapatıyordu."""
    page = gui.window.pages['hotkeys']
    first, second = (page.fields[k].__self__ for k in ('alan_sec', 'anlik_ceviri'))
    gui.suspend_hotkeys(False)
    first.start()
    assert not gui.hotkeys.active
    first._stop('f7')
    first._release()
    second.start()
    gui.flush()
    QTest.qWait(400)
    assert not gui.hotkeys.active and SETTINGS['alan_sec'] == 'f7'
    second._stop('f9')  # başka işlevde kullanılıyor
    second._release()
    QTest.qWait(400)
    assert gui.hotkeys.active and SETTINGS['anlik_ceviri'] == '' and second.keys == ''


def test_corrections_keep_comments(gui):
    SETTINGS['kaynak_duzeltmeleri'] = '# isimler\nJon => John\nl => I'
    page = gui.window.pages['corrections']
    page.refresh()
    assert [(a.text(), b.text()) for a, b in page.rules] == [('Jon', 'John'), ('l', 'I')]
    page._add('Kate', 'Cate')
    page._save()
    assert SETTINGS['kaynak_duzeltmeleri'] == '# isimler\nJon => John\nl => I\nKate => Cate'


def test_missing_key_is_shown_on_the_panel(gui, monkeypatch):
    import ui.home
    monkeypatch.setattr(ui.home.os.path, 'isfile', lambda _p: True)
    monkeypatch.setattr(gui, 'installed_languages', lambda: {'eng'})
    gui.change({'ceviri_servis': 'deepl', 'api_anahtari': ''})
    home = gui.window.pages['home']
    assert home.banner is not None
    gui.change({'api_anahtari': 'x'})
    assert home.banner is None


def test_overlay_order_and_busy_interface(gui):
    overlay = gui.overlay
    SETTINGS.update(left=100, top=600, width=400, height=50, konum_modu='bolge_ustu', azami_satir=3)
    overlay.add('eski')
    overlay.add('yeni')
    texts = [box[3][0].lines[0][0] for box in overlay._art.boxes]
    assert texts == ['eski', 'yeni']  # en yenisi altyazıya en yakın
    for item in overlay.items:
        item['death'] = time.monotonic() - 1
    overlay._ticked = time.monotonic() - 3  # arayüz 3 saniye meşguldü
    overlay._tick()
    assert overlay.texts == ['yeni', 'eski']
    overlay.items[0]['death'] = overlay.items[1]['death'] = 0
    overlay._tick()
    assert overlay.texts == [] and not overlay.visible


def test_color_popover(gui):
    from ui.widgets import ColorPopover
    field = control(gui, 'appearance', 'font_rengi')
    popover = ColorPopover('#FFFFFF', field)
    seen = []
    popover.changed.connect(seen.append)
    edit = popover.findChild(QLineEdit)
    edit.selectAll()
    QTest.keyClicks(edit, '#12ab')
    assert not seen
    QTest.keyClicks(edit, '34')
    assert seen == ['#12ab34']
    QTest.mouseClick(popover.plane, Qt.MouseButton.LeftButton, pos=QPoint(0, popover.plane.height() - 1))
    assert len(seen) == 2


def test_history_search(gui):
    for i, text in enumerate(('First line', 'Second line', 'Third')):
        gui.history.add(text, f'çeviri {i}', start=1000 + i * 10)
    page = gui.window.pages['history']
    page.reload()
    assert [e.source for e in page.model.rows] == ['Third', 'Second line', 'First line']
    page.query.setText('line')
    assert len(page.model.rows) == 2
