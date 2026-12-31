"""SFE (Subtitles for Everyone) - ekrandaki altyazıyı okuyup çeviren uygulamanın giriş noktası."""
import ctypes
import logging
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from core.history import History
from core.hotkeys import Hotkeys
from core.imaging import region_valid
from core.logs import setup_logging
from core.ocr import Reader
from core.pipeline import Pipeline
from core.translate import TranslationCache, Translator
from core.winapi import acquire_single_instance
from gui import GuiManager, cache_path

log = logging.getLogger('sfe')


class App:
    def __init__(self):
        # Kesirli ekran ölçekleri (%125, %150) yuvarlanmaz: tarama alanı pikseli pikseline tutmalı
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        self.qt = QApplication.instance() or QApplication(sys.argv[:1])
        self.history = History(SETTINGS['gecmis_boyutu'])
        self.translator = Translator(TranslationCache(SETTINGS['onbellek_boyutu'], cache_path()))
        self.reader = Reader(cfg.DATA_DIR)
        self.gui = None
        self.pipeline = Pipeline(SETTINGS, self.reader, self.translator, self.history, lambda event: self.gui.post(event))
        self.hotkeys = Hotkeys({
            'alan_sec': lambda: self.command('select_area'),
            'durdur_devam_et': lambda: self.command('toggle_pause'),
            'programi_kapat': lambda: self.command('quit'),
            'anlik_ceviri': lambda: self.command('translate_once'),
            'katmani_gizle': lambda: self.command('toggle_overlay'),
            'gecmisi_ac': lambda: self.command('open_history'),
        })
        self.gui = GuiManager(self.pipeline, self.reader, self.translator, self.history, self.hotkeys)

    def command(self, name, *args):
        """Kısayollar kendi iş parçacığında çalışır; komut arayüz iş parçacığına bırakılır."""
        self.gui.post({'type': 'komut', 'name': name, 'args': args})

    def run(self):
        self.pipeline.start()
        self.gui.suspend_hotkeys(False)
        if cfg.FIRST_RUN or not SETTINGS['tesseract_yolu']:
            self.gui.open_setup()
        else:
            if not SETTINGS['tepside_baslat']:
                self.gui.show_window()
            if SETTINGS['baslangicta_baslat'] and region_valid(SETTINGS):
                self.pipeline.set_paused(False)
        log.info('SFE %s başladı', cfg.APP_VERSION)
        try:
            self.gui.run()
        finally:
            self.hotkeys.unregister()
            log.info('SFE kapandı')


def main():
    if sys.platform == 'win32':  # görev çubuğunda Python yerine kendi simgesi görünür
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('SFE.SubtitlesForEveryone')
    if not acquire_single_instance():
        ctypes.windll.user32.MessageBoxW(None, get_lang('already_running'), get_lang('app_title'), 0x40)
        return
    setup_logging(cfg.DATA_DIR, lambda: [SETTINGS.get('api_anahtari')], SETTINGS['ayrintili_gunluk'])
    App().run()
    logging.shutdown()
    if sys.stdout:
        sys.stdout.flush()
    os._exit(0)  # tarama ve klavye iş parçacıkları kapanışı bekletmesin


if __name__ == '__main__':
    main()
