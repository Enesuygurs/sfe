"""Altyazı dosyası sayfası: SRT ya da VTT seçilir, çevrilmiş hâli yanına yazılır."""
import os
import subprocess

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFileDialog, QWidget

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from core.languages import SOURCE_LANGUAGES, same_language
from core.subtitles import EXTENSIONS, SubtitleError, SubtitleJob
from .form import SERVICE_NAMES, Page
from .icons import pixmap
from .theme import C
from .widgets import Card, Row, Select, Switch, box, button, label, row_layout


class Progress(QWidget):
    def __init__(self):
        super().__init__()
        self.value = 0.0
        self.setFixedHeight(6)

    def set(self, value):
        self.value = value
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        area = QRectF(self.rect())
        for color, share in ((C.raised, 1.0), (C.accent, self.value)):
            if share:
                p.setBrush(QColor(color))
                p.drawRoundedRect(QRectF(0, 0, max(6, area.width() * share), 6), 3, 3)


class DropCard(Card):
    """Dosya seçme ve sürükleyip bırakma alanı."""

    def __init__(self, on_file, choose):
        super().__init__()
        self._on_file = on_file
        self.setAcceptDrops(True)
        image = label()
        image.setPixmap(pixmap('subtitles', C.muted, 34))
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text = label(get_lang('file_drop'), 'muted', 14, wrap=True)
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body = QWidget()
        body.setLayout(row_layout(image, text, row_layout(None, button(get_lang('file_choose'), choose, 'primary', 'folder'), None),
                                  vertical=True, spacing=12, margins=(18, 30, 18, 30)))
        self.add(body)

    def dragEnterEvent(self, event):
        if self._path(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self._on_file(self._path(event))

    @staticmethod
    def _path(event):
        paths = [u.toLocalFile() for u in event.mimeData().urls()]
        return next((p for p in paths if p.lower().endswith(EXTENSIONS)), '')


class FilePage(Page):
    title = 'nav_file'

    def build(self):
        self._timer = QTimer(self, interval=200)
        self._timer.timeout.connect(self.update_state)
        self.column.addWidget(label(get_lang('file_hint'), 'muted', 13, wrap=True))
        self.column.addSpacing(6)
        self.column.addWidget(DropCard(self.open, self.choose))

        self.work = Card()
        self.name = Row(' ', hint=' ')
        self.work.add(self.name)
        job = self.app.file_job
        source = job.settings['kaynak_dil'] if job else SETTINGS['kaynak_dil']
        target = job.settings['hedef_dil'] if job else SETTINGS['hedef_dil']
        # Dosyanın dili ekrandaki altyazınınkinden farklı olabilir: buradaki seçim ayarları değiştirmez
        self.source = Select({name: code for code, (name, _, _) in SOURCE_LANGUAGES.items()}, source, 190)
        self.target = Select(cfg.SUPPORTED_TARGET_LANGUAGES, target, 190)
        arrow = label()
        arrow.setPixmap(pixmap('arrow', C.muted))
        for control, key in ((self.source, 'settings_source_language'), (self.target, 'settings_target_language')):
            control.setAccessibleName(get_lang(key))
            control.changed.connect(lambda _v: self._configure())
        self.work.add(Row(get_lang('file_languages'), box(self.source, arrow, self.target, spacing=12)))
        self.both = Switch(bool(job and job.keep_source))
        self.both.setAccessibleName(get_lang('file_keep_source'))
        self.work.add(Row(get_lang('file_keep_source'), self.both, get_lang('file_keep_source_desc')))
        self.progress = Progress()
        self.status = label('', 'muted', 13, wrap=True)
        self.start_button = button(get_lang('file_start'), self.start, 'primary', 'translate')
        self.stop_button = button(get_lang('file_stop'), self.stop)
        self.folder_button = button(get_lang('file_show'), self.show_in_folder, name='folder')
        body = QWidget()
        buttons = row_layout(self.start_button, self.stop_button, self.folder_button, None)
        body.setLayout(row_layout(self.progress, self.status, buttons, vertical=True, spacing=12, margins=(18, 10, 18, 14)))
        self.work.add(body)
        self.column.addWidget(self.work)
        self.update_state()

    # --- Dosya ---

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, get_lang('file_choose'), '', 'SRT, VTT (*.srt *.vtt)')
        if path:
            self.open(os.path.normpath(path))

    def _settings(self):
        return {**SETTINGS, 'kaynak_dil': self.source.currentData(), 'hedef_dil': self.target.currentData()}

    def open(self, path):
        job = self.app.file_job
        if not path or (job and job.running):
            if path:
                self.app.toast(get_lang('file_busy'))
            return
        try:
            self.app.file_job = SubtitleJob(path, self._settings())
        except SubtitleError as e:
            self.app.toast(get_lang('file_error_' + e.kind))
            return
        self.update_state()

    def _configure(self):
        job = self.app.file_job
        if job and not job.running:
            job.configure(self._settings())
            self.update_state()

    def start(self):
        job = self.app.file_job
        if job.state in ('hazir', 'bitti') or not job.done:
            job.configure(self._settings())  # bu arada değişen hizmet ve düzeltmeler de geçerli olsun
        else:  # kaldığı yerden: eldeki çeviriler korunur
            job.settings.update({k: v for k, v in SETTINGS.items() if k not in ('kaynak_dil', 'hedef_dil')})
        job.keep_source = self.both.isChecked()
        job.start()
        self.update_state()

    def stop(self):
        self.app.file_job.stop()

    def show_in_folder(self):
        subprocess.Popen(['explorer', '/select,', os.path.normpath(self.app.file_job.output)])

    # --- Durum ---

    def _status(self, job):
        """(metin, ton)"""
        if job.state == 'hazir':
            text = get_lang('file_ready', service=SERVICE_NAMES[SETTINGS['ceviri_servis']], lines=len(job.file.cues),
                            characters=f'{job.file.characters:,}'.replace(',', ' '))
            quota = self.app.quota
            if SETTINGS['ceviri_servis'] == 'deepl' and quota:
                left = max(0, quota[1] - quota[0])
                text += ' ' + get_lang('file_quota', left=f'{left:,}'.replace(',', ' '))
                if left < job.file.characters:
                    return text, 'danger'
            return text, 'muted'
        if job.state == 'bitti':
            return get_lang('file_done', name=os.path.basename(job.output)), 'accent'
        percent = round(100 * job.done / job.total)
        if job.state == 'hata':
            text = get_lang('file_error_yazma' if job.error == 'yazma' else 'translation_error_' + job.error)
            return f'{text} %{percent}', 'danger'
        return get_lang({'calisiyor': 'file_running', 'bekliyor': 'file_waiting', 'durdu': 'file_stopped'}[job.state], percent=percent), 'muted'

    def update_state(self):
        job = self.app.file_job
        self.work.setVisible(bool(job))
        if not job:
            return
        same = same_language(self.source.currentData(), self.target.currentData())
        self.name.title.setText(os.path.basename(job.path))
        self.name.hint.setText(os.path.dirname(job.path))
        text, tone = (get_lang('file_same_language'), 'danger') if same else self._status(job)
        self.status.setText(text)
        if self.status.property('tone') != tone:
            self.status.setProperty('tone', tone)
            self.status.style().polish(self.status)
        self.progress.setVisible(job.state != 'hazir')
        self.progress.set(job.done / job.total)
        for control in (self.source, self.target, self.both):
            control.setEnabled(not job.running)
        self.start_button.setVisible(not job.running and job.state != 'bitti')
        self.start_button.setEnabled(not same)
        self.start_button.setText(get_lang('file_resume' if job.done and job.state in ('durdu', 'hata') else 'file_start'))
        self.stop_button.setVisible(job.running)
        self.folder_button.setVisible(job.state == 'bitti')

    def changed(self, _keys):
        self.update_state()

    def shown(self):
        self.app.refresh_quota()
        self._timer.start()
        self.update_state()

    def left(self):
        self._timer.stop()
