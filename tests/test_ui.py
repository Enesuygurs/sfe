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
    paused, last_read, last_text = True, None, ''

    def __init__(self):
        self.resets = 0

    def reset(self):
        self.resets += 1

    region_changed = reset

    def set_paused(self, paused):
        self.paused = paused

    def submit_text(self, text):
        pass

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
    translator = SimpleNamespace(service=lambda *a: None, reset=lambda: None, cache=SimpleNamespace(configure=lambda *a: None, clear=lambda: None))
    reader = SimpleNamespace(ready_without_tesseract=lambda s: False, signature=lambda *a: None, read=lambda *a: None)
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
    shown = {key for name in gui.window.nav for key in gui.window.pages[name].fields}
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
    first._stop('f6')
    first._release()
    second.start()
    gui.flush()
    QTest.qWait(400)
    assert not gui.hotkeys.active and SETTINGS['alan_sec'] == 'f6'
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


def test_extra_area_has_its_own_overlay(gui):
    gui.change({'left': 0, 'top': 500, 'width': 400, 'height': 60, 'ek_alanlar': '0,100,300,50;0,300,300,50'})
    gui.flush()
    try:
        assert len(gui.areas) == 2
        gui.handle({'type': 'ceviri', 'area': 2, 'text': 'Görev', 'source': 'Quest', 'replace': False})
        assert gui.areas[1].overlay.texts == ['Görev'] and gui.overlay.texts == [] and gui.areas[0].overlay.texts == []
        gui.handle({'type': 'durum', 'area': 1, 'paused': True})  # ek alanın durumu asıl düğmeyi etkilemez
    finally:
        gui.change({'ek_alanlar': ''})
        gui.flush()
    assert gui.areas == []


def assert_fits(card):
    """Metin karta sığar, kaydırma çubuğu çıkmaz ve yazının arkasında kartın rengi görünür."""
    QTest.qWait(50)
    assert card.scroll.verticalScrollBar().maximum() == 0 and not card.scroll.verticalScrollBar().isVisible()
    image = card.grab().toImage()
    ratio = image.devicePixelRatio()
    at = card.scroll.mapTo(card, card.scroll.rect().topRight())
    inside, outside = (image.pixelColor(int((at.x() + dx) * ratio), int((at.y() + 3) * ratio)) for dx in (-2, 5))
    assert inside == outside


def test_spot_translation(gui, monkeypatch):
    from core.ocr import ReadResult
    from core.translate import Translation, TranslationError
    from ui.quick import QuickCard
    gui.reader.read = lambda img, s: ReadResult(text='A letter')
    gui.reader.retry_all_modes = lambda: None
    gui.translator.translate = lambda text, s, context=None: Translation('Bir mektup', 'x')
    assert gui._read_spot(None, dict(SETTINGS, kaynak_dil='eng', hedef_dil='TR')) == ('Bir mektup', 'A letter')
    region = {'left': 10, 'top': 10, 'width': 200, 'height': 40}
    gui._quick = card = QuickCard(region, QApplication.primaryScreen())
    gui._spot_ready(card, ('Bir mektup', 'A letter'))
    assert card.text.text() == 'Bir mektup' and gui.history.entries()[-1].source == 'A letter'
    assert_fits(card)
    gui._spot_ready(card, ('Uzun bir mektup satırı. ' * 6, 'A long line of the letter. ' * 6))
    assert_fits(card)
    tall = card.height()
    gui._spot_ready(card, TranslationError('ag'))
    assert_fits(card)
    assert card.height() < tall / 2
    assert card.text.text() == cfg.get_lang('translation_error_ag')
    card.close()


def test_word_lookup_and_saving(gui):
    from core.translate import Translation
    from ui.home import word_links
    from urllib.parse import unquote
    import re
    text = "Don't touch <that>, John!"
    links = word_links(text)
    assert [unquote(x) for x in re.findall(r'href="([^"]*)"', links)] == ["Don't", 'touch', 'that', 'John'] and '<that>' not in links
    gui.translator.translate = lambda word, s, context=None: Translation('dokunmak' if context == text else '?', 'x')
    event = {'type': 'ceviri', 'text': 'Ona dokunma John!', 'source': text, 'replace': False}
    gui.look_up('touch', event)
    end = time.monotonic() + 3
    while gui._quick.text.text() != 'dokunmak' and time.monotonic() < end:
        QTest.qWait(20)
    gui._quick.save.click()
    word = gui.words.entries()[-1]
    assert (word.source, word.translation, word.sentence, word.meaning) == ('touch', 'dokunmak', text, 'Ona dokunma John!')
    page = gui.window.pages['words']
    page.reload(force=True)
    assert len(page.model.rows) == 1 and not page.clear_button.isEnabled()


def test_listening_needs_no_area(gui, monkeypatch):
    started = []
    monkeypatch.setattr(gui.listener, 'start', lambda *a: started.append(a))
    gui.change({'width': 0, 'sesten_cevir': True})
    gui.flush()
    assert gui.can_run()
    gui.toggle_pause()
    gui.handle({'type': 'durum', 'paused': False})
    assert not started and gui.window.pages['home'].problem()[0] == cfg.get_lang('listen_missing')
    monkeypatch.setattr('core.listen.installed', lambda *a: True)
    gui.update_listener()
    assert started == [('base', 'eng')]


def test_speaker_name_has_its_own_colour(gui):
    from ui.home import named_html
    SETTINGS.update(font_rengi='#FFFFFF', isim_rengi='#FF0000')
    event = {'type': 'ceviri', 'text': 'Mira: Kaç <!>\nDur', 'source': 'x', 'replace': False, 'names': ['Mira'], 'plain': 'Kaç'}
    gui.handle(event)
    block = gui.overlay._art.boxes[0][3][0]
    runs = [(text, color) for _, text, color in block._runs(100, 0, 'beyaz', 'kirmizi')]
    assert runs == [('Mira:', 'kirmizi'), (' Kaç <!>', 'beyaz'), ('Dur', 'beyaz')]
    html = named_html(event)
    assert html.count('<span') == 1 and '&lt;!&gt;<br>Dur' in html


def test_subtitle_file_page(gui, tmp_path, monkeypatch):
    path = tmp_path / 'film.srt'
    path.write_text('1\n00:00:01,000 --> 00:00:02,000\nHello\n', encoding='utf-8')
    monkeypatch.setattr('core.subtitles.Translator.translate_many', lambda self, texts, s, context=None: ['Merhaba'] * len(texts))
    page = gui.window.pages['file']
    assert page.work.isHidden()
    page.open(str(path))
    assert not page.work.isHidden() and '5' in page.status.text()
    page.target.setCurrentIndex(page.target.findData('EN-US'))
    page.target.changed.emit('EN-US')
    assert not page.start_button.isEnabled() and SETTINGS['hedef_dil'] != 'EN-US'
    page.target.setCurrentIndex(page.target.findData('TR'))
    page.target.changed.emit('TR')
    page.start_button.click()
    end = time.monotonic() + 3
    while gui.file_job.running and time.monotonic() < end:
        QTest.qWait(20)
    page.update_state()
    assert 'Merhaba' in (tmp_path / 'film.tr.srt').read_text(encoding='utf-8-sig')
    assert not page.folder_button.isHidden() and page.start_button.isHidden()


def test_shared_profile_is_added_and_shown_before_sharing(gui, monkeypatch):
    from PySide6.QtWidgets import QPlainTextEdit
    page = gui.window.pages['profiles']
    page.titles = ['Bir Oyun', 'Başka']
    page._show_gallery()
    page.install_shared('Bir Oyun', {'oyun': 'oyun.exe', 'ekran': [1920, 1080], 'alanlar': [[500, 900, 900, 90]], 'ayarlar': {'esik_degeri': 77}})
    assert cfg.profile_game('Bir Oyun') == 'oyun.exe' and SETTINGS['esik_degeri'] != 77
    gui.load_profile('Bir Oyun')
    assert SETTINGS['esik_degeri'] == 77 and SETTINGS['width'] >= 10
    page.install_shared('Bozuk', {'ayarlar': {}})
    assert 'Bozuk' not in cfg.list_profiles()
    opened = []
    monkeypatch.setattr('ui.pages.QDesktopServices.openUrl', lambda url: opened.append(url.toString()))
    page._share('Bir Oyun')
    from ui.widgets import Confirm
    dialog = gui.window.findChildren(Confirm)[-1]
    assert '"esik_degeri": 77' in dialog.findChild(QPlainTextEdit).toPlainText() and not opened
    dialog.accept.click()
    assert len(opened) == 1 and opened[0].startswith('https://github.com/Enesuygurs/sfe/new/main/oyun_profilleri?filename=')


def test_found_area_is_not_saved_and_manual_choice_wins(gui, monkeypatch):
    monkeypatch.setattr(gui.finder, 'start', lambda: setattr(gui.finder, '_thread', True))
    region = {'left': 10, 'top': 10, 'width': 200, 'height': 40}
    assert SETTINGS['otomatik_alan'] and gui.can_run()
    gui.pipeline.paused = False
    gui.handle({'type': 'durum', 'paused': False})
    gui.change({'font_boyutu': 31})  # bekleyen bir ayar varken bulunan alan değişiklik sayılmaz
    gui.handle({'type': 'alan', 'region': region})
    assert SETTINGS['width'] == 200
    gui.flush()
    assert SETTINGS['width'] == 200 and gui.finder.running
    gui._set_region({**region, 'width': 300})
    assert not SETTINGS['otomatik_alan'] and not gui.finder.running and SETTINGS['width'] == 300
    gui.handle({'type': 'alan', 'region': region})  # geç kalan olay
    assert SETTINGS['width'] == 300


def test_cover_hides_only_the_real_subtitle(gui):
    SETTINGS.update(konum_modu='bolge_uzeri', left=100, top=400, width=900, height=160)
    shown = []
    gui.overlay.solid.put = lambda rect, _through: shown.append(rect)
    gui.handle({'type': 'ortu', 'box': (300, 480, 400, 50), 'keep': False})
    assert gui.overlay.items[0]['blank'] and shown[-1].contains(300, 480) and shown[-1].contains(699, 529) and shown[-1].width() < 500
    gui.handle({'type': 'ceviri', 'text': 'Merhaba', 'source': 'Hello', 'replace': False})
    assert gui.overlay.texts == ['Merhaba'] and len(gui.overlay.items) == 1 and shown[-1].contains(300, 480)
    gui.handle({'type': 'ortu', 'box': (300, 430, 400, 100), 'keep': True})
    assert gui.overlay.texts == ['Merhaba'] and shown[-1].contains(300, 430)


def test_cover_goes_away_when_translation_fails(gui):
    SETTINGS.update(konum_modu='bolge_uzeri', left=100, top=400, width=900, height=160)
    gui.handle({'type': 'ortu', 'box': (300, 480, 400, 50), 'keep': False})
    gui.overlay.keep_alive()
    assert gui.overlay.items[0]['death'] < time.monotonic() + 3.1
    gui.handle({'type': 'hata', 'kind': 'ag'})
    assert not any(item.get('blank') for item in gui.overlay.items)


def test_theme_changes_at_once_and_keeps_the_page(gui):
    from ui.theme import C
    gui.window.go('appearance')
    gui.change({'tema': 'acik'})
    QTest.qWait(20)
    assert C.bg == '#F1F3EF' and gui.window.current == 'appearance' and set(gui.window.pages) <= {'appearance', 'home'}


def test_the_same_name_is_shown_everywhere(gui):
    import json
    from pathlib import Path
    name = 'Subtitles for Everyone'
    assert gui.window.windowTitle() == name and gui.tray.toolTip().startswith(name + ' ')
    for path in Path('lang').glob('*.json'):
        texts = json.loads(path.read_text(encoding='utf-8'))
        assert name in texts['setup_welcome'] and not any('SFE' in t for t in texts.values()), path.name
