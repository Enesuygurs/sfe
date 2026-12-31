"""İlk kurulum: Tesseract, diller ve hizmet tek sayfada ayarlanır, ardından altyazı alanı seçilir."""
import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QLabel, QLineEdit, QScrollArea, QWidget

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from core.winapi import find_tesseract
from .icons import logo_pixmap
from .pages import ServiceRow
from .widgets import Card, Row, Select, box, button, label, row_layout

TESSERACT_PAGE = 'https://github.com/UB-Mannheim/tesseract/wiki'
DEEPL_PAGE = 'https://www.deepl.com/pro-api'


class SetupPage(QWidget):
    def __init__(self, app):
        super().__init__(objectName='page')
        self.app = app
        self.path = SETTINGS['tesseract_yolu'] if os.path.isfile(SETTINGS['tesseract_yolu']) else find_tesseract()
        ratio = self.devicePixelRatioF()
        logo = QLabel()
        logo.setPixmap(logo_pixmap(52, ratio=ratio))
        intro = label(get_lang('setup_intro'), 'muted', 14, wrap=True)

        card = Card()
        self.reading = card.add(Row(get_lang('setup_step_reading'), self._reading_buttons(), ' '))
        self.interface = Select({n: c for c, n in cfg.SUPPORTED_INTERFACE_LANGUAGES.items()}, SETTINGS['arayuz_dili'], 230)
        self.interface.changed.connect(lambda code: self.app.change({'arayuz_dili': code}))
        card.add(Row(get_lang('settings_interface_language'), self.interface))
        self.target = Select(cfg.SUPPORTED_TARGET_LANGUAGES, SETTINGS['hedef_dil'], 230)
        card.add(Row(get_lang('settings_target_language'), self.target))

        services = Card()
        self.google = services.add(ServiceRow('Google', get_lang('svc_google_desc')))
        self.deepl = services.add(ServiceRow('DeepL', get_lang('svc_deepl_desc')))
        self.key = QLineEdit(SETTINGS['api_anahtari'])
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setFixedWidth(260)
        self.key_row = services.add(Row(get_lang('settings_deepl_api_key'), box(
            button(get_lang('setup_get_key'), lambda: QDesktopServices.openUrl(QUrl(DEEPL_PAGE)), 'ghost'), self.key)))
        (self.deepl if SETTINGS['api_anahtari'] else self.google).setChecked(True)
        self.deepl.toggled.connect(lambda _on: self._refresh())

        self.error = label('', 'danger', 13)
        self.start = button(get_lang('setup_start'), self.finish, 'primary', 'area')
        column = QWidget(objectName='column')
        column.setFixedWidth(680)
        layout = row_layout(logo, vertical=True, spacing=10, margins=(20, 44, 20, 30))
        layout.addSpacing(6)
        layout.addWidget(label(get_lang('setup_welcome'), px=28, weight=600, display=True))
        layout.addWidget(intro)
        layout.addSpacing(12)
        layout.addWidget(card)
        layout.addSpacing(12)
        layout.addWidget(label(get_lang('settings_translation_service'), 'muted', 13, 600))
        layout.addWidget(services)
        layout.addSpacing(10)
        layout.addLayout(row_layout(self.error, None, self.start))
        layout.addStretch(1)
        column.setLayout(layout)
        scroll = QScrollArea(widgetResizable=True)
        holder = box(None, column, None, spacing=0)
        holder.setObjectName('page')
        scroll.setWidget(holder)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLayout(row_layout(scroll))
        self._refresh()

    def _reading_buttons(self):
        self.get_button = button(get_lang('settings_download_language'),
                                 lambda: QDesktopServices.openUrl(QUrl(TESSERACT_PAGE)), name='import')
        return box(self.get_button, button(get_lang('settings_button_browse'), self._browse))

    def _refresh(self):
        found = os.path.isfile(self.path)
        hint = self.reading.hint
        hint.setText(get_lang('setup_tesseract_ok' if found else 'setup_get_tesseract'))
        hint.setProperty('tone', 'accent' if found else 'danger')
        hint.style().polish(hint)
        self.get_button.setVisible(not found)
        self.key_row.set_shown(self.deepl.isChecked())
        self.error.setText('')

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, 'tesseract.exe', self.path, 'tesseract.exe (*.exe)')
        if path:
            self.path = os.path.normpath(path)
            self._refresh()

    def finish(self):
        self.path = self.path if os.path.isfile(self.path) else find_tesseract()  # bu arada kurulmuş olabilir
        self._refresh()
        key = self.key.text().strip()
        if not os.path.isfile(self.path) and not self.app.reader.ready_without_tesseract(SETTINGS):
            self.error.setText(get_lang('ocr_error_yol'))
        elif self.deepl.isChecked() and not key:
            self.error.setText(get_lang('translation_error_anahtar'))
            self.key.setFocus()
        else:
            self.app.finish_setup({'tesseract_yolu': self.path, 'api_anahtari': key, 'hedef_dil': self.target.currentData(),
                                   'ceviri_servis': 'deepl' if self.deepl.isChecked() else 'google'})
