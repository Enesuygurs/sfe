"""Ses sayfası: çevirilerin sesli okunması ve sesten çeviri."""
from PySide6.QtCore import Signal

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from core import listen
from core.speech import pick_voice, voices
from .form import Page
from .pages import Worker
from .widgets import button


class SoundPage(Page):
    title = 'nav_sound'
    progress = Signal(int)

    def build(self):
        self._loading = False
        self.section('group_speech')
        self.switch('sesli_oku', 'desc_speak')
        self.voice_row = self.select('ses_adi', self._voices(), hint='voice_missing', width=300,
                                     extra=button(get_lang('voice_try'), self._try, name='play'))
        self.slider('ses_hizi')
        self.slider('ses_duzeyi', unit='%')

        self.section('group_listen')
        self.switch('sesten_cevir', 'desc_listen')
        self.get_button = button(get_lang('settings_download_language'), self.download, name='import')
        self.model_row = self.select('konusma_modeli', hint='desc_listen_model', extra=self.get_button)
        self.progress.connect(lambda n: self.get_button.setText(f'%{n}'))
        self.changed({'konusma_modeli'})

    def _voices(self):
        return {get_lang('voice_auto'): '', **{name: key for key, (name, _) in voices().items()}}

    def changed(self, _keys):
        self.voice_row.hint.setVisible(not pick_voice(SETTINGS['ses_adi'], SETTINGS['hedef_dil'], voices()))
        self.get_button.setVisible(self._loading or not listen.installed(SETTINGS['konusma_modeli'], cfg.DATA_DIR))

    def refresh(self):
        super().refresh()
        self.changed(())

    def shown(self):
        self.fields['ses_adi'].__self__.set_options(self._voices(), SETTINGS['ses_adi'])
        self.changed(())

    def _try(self):
        last = self.app.last_event
        self.app.speaker.say(last['text'] if last else get_lang('preview_sample'), SETTINGS)

    def download(self):
        """Dosyalar kullanıcının isteğiyle indirilir; indirilen her dosyanın özeti denetlenir."""
        if self._loading:
            return
        self._loading = True
        self.get_button.setEnabled(False)
        model = SETTINGS['konusma_modeli']

        def done(result):
            self._loading = False
            self.get_button.setEnabled(True)
            self.get_button.setText(get_lang('settings_download_language'))
            if isinstance(result, Exception):
                self.app.toast(get_lang('download_failed', error=type(result).__name__))
            else:
                self.app.toast(get_lang('download_done', name='Whisper ' + model))
                self.app.update_listener()
                self.app.window.pages['home'].update_state()
            self.changed(())
        Worker(self, lambda: listen.download(model, cfg.DATA_DIR, self.progress.emit), done)
