"""Sesten çeviri: bilgisayarın çaldığı ses dinlenir, konuşma bu bilgisayarda Whisper ile yazıya dökülür.

Ses hiçbir yere kaydedilmez ve gönderilmez. Modeller kullanıcı isteyince indirilir; özeti tutmayan dosya kullanılmaz.
"""
import hashlib
import logging
import os
import queue
import re
import threading

import requests

from .languages import SOURCE_LANGUAGES
from .textutil import clean_text

log = logging.getLogger('sfe.dinleme')
RATE = 16000
BLOCK = RATE // 10
_HUB = 'https://huggingface.co/csukuangfj/sherpa-onnx-whisper-{model}/resolve/{commit}/'
_TOKENS = 'a4edf0b719c10d28cd83f8c294449f99ff5d5dc0'  # git nesne özeti
MODELS = {  # ad -> (sürüm, kodlayıcı özeti, çözücü özeti)
    'tiny': ('65176e2deb88badc814a94058666cadccc29b61c', 'd24fb083ae3b1041fc24e97971d60e280c9342201fbb67b0ab428a8b4a51a434',
             'd2fece8dd42771f1df975c6c0445770d0c292bf7547c2cae04a6c0cc57540925'),
    'base': ('bb53ee204431c90d314c1cc08d28d23e5b7927cc', '0b8fb1304b6109976038efff5ace81720e00386f3ff6b54ee8c75291ca0a1e11',
             '9759d217388a01b3a4c7c15533201067b48ae819c4daafc8624e64b9409dc02d'),
    'small': ('8f3c18b358db4d1f2fc1eae49d75cd20989e4309', '4cbe7b22fa9026b843b60a68640c747de05bafb1a11b57edc0e66c232d9f33a9',
              'acad50b5c782696e91b55914cc5ab4f756f1532f76e22aa6fc615f39fb69a8ee'),
}
VAD = ('silero_vad.onnx', 'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx',
       '9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6')


def model_files(model):
    """[(dosya adı, adres, özet)]"""
    commit, encoder, decoder = MODELS[model]
    base = _HUB.format(model=model, commit=commit)
    return [(f'{model}-encoder.int8.onnx', base + f'{model}-encoder.int8.onnx', encoder),
            (f'{model}-decoder.int8.onnx', base + f'{model}-decoder.int8.onnx', decoder),
            (f'{model}-tokens.txt', base + f'{model}-tokens.txt', _TOKENS), VAD]


def folder(data_dir):
    return os.path.join(data_dir, 'ses_modelleri')


def installed(model, data_dir):
    return all(os.path.isfile(os.path.join(folder(data_dir), name)) for name, _, _ in model_files(model))


def _digest(path, like):
    h = hashlib.sha1(b'blob %d\0' % os.path.getsize(path)) if len(like) == 40 else hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def download(model, data_dir, progress=None, stop=None):
    """Eksik dosyaları indirir; progress(yüzde)."""
    target = folder(data_dir)
    os.makedirs(target, exist_ok=True)
    todo = [f for f in model_files(model) if not os.path.isfile(os.path.join(target, f[0]))]
    sizes = [int(requests.head(url, allow_redirects=True, timeout=15).headers.get('Content-Length') or 0) for _, url, _ in todo]
    total, done = sum(sizes) or 1, 0
    for name, url, digest in todo:
        path = os.path.join(target, name)
        temp = path + '.part'
        try:
            with requests.get(url, stream=True, timeout=20) as response:
                response.raise_for_status()
                with open(temp, 'wb') as f:
                    for chunk in response.iter_content(1 << 18):
                        if stop and stop.is_set():
                            raise OSError('durduruldu')
                        f.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(min(99, 100 * done // total))
            if _digest(temp, digest) != digest:
                raise OSError('dosya bozuk')
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.remove(temp)


def clean_speech(text, lang):
    """Whisper'ın konuşma olmayan sesler için yazdığı [Müzik], (alkış), ♪ gibi notları ayıklar."""
    text = re.sub(r'\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]', ' ', text)
    text = clean_text(text, lang)
    if not text:
        return ''
    words = text.lower().split()
    if len(words) >= 6 and len(set(words)) <= len(words) // 4:  # takılıp aynı kelimeyi yineleyen model
        return ''
    return text


class Recognizer:
    def __init__(self, model, lang, data_dir):
        import sherpa_onnx
        at = lambda name: os.path.join(folder(data_dir), name)
        code = SOURCE_LANGUAGES[lang][2].split('-')[0]
        self._engine = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=at(f'{model}-encoder.int8.onnx'), decoder=at(f'{model}-decoder.int8.onnx'), tokens=at(f'{model}-tokens.txt'),
            language=code, num_threads=max(2, min(6, (os.cpu_count() or 4) // 2)))
        self._lang = lang

    def read(self, samples):
        stream = self._engine.create_stream()
        stream.accept_waveform(RATE, samples)
        self._engine.decode_stream(stream)
        return clean_speech(stream.result.text, self._lang)


def make_vad(path):
    """Konuşmanın başını ve sonunu bulur; uzun konuşma altyazı uzunluğunda parçalanır."""
    import sherpa_onnx
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = path
    config.silero_vad.min_silence_duration = 0.35
    config.silero_vad.min_speech_duration = 0.25
    config.silero_vad.max_speech_duration = 8
    config.sample_rate = RATE
    return sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)


def loopback():
    """Varsayılan hoparlörden çıkan sesi 0,1 saniyelik bloklar hâlinde verir."""
    import ctypes
    import soundcard  # ilk yüklemede COM'u kendisi açar; önceden açılmışsa hata verir
    ctypes.windll.ole32.CoInitializeEx(None, 0)  # sonraki dinlemeler başka iş parçacığındadır
    microphone = soundcard.get_microphone(soundcard.default_speaker().id, include_loopback=True)
    with microphone.recorder(samplerate=RATE, channels=1, blocksize=BLOCK) as recorder:
        while True:
            yield recorder.record(numframes=BLOCK)[:, 0]


class Listener:
    """submit(metin, başlangıç): yazıya dökülen her konuşma parçası için çağrılır."""

    def __init__(self, data_dir, submit, on_error, muted=lambda: False, source=loopback, recognizer=Recognizer, vad=None):
        self._data_dir, self._submit, self._on_error, self._muted = data_dir, submit, on_error, muted
        self._source, self._recognizer = source, recognizer
        self._vad = vad or (lambda: make_vad(os.path.join(folder(data_dir), VAD[0])))
        self._stop = None

    @property
    def active(self):
        return self._stop is not None

    def start(self, model, lang):
        self.stop()
        stop = self._stop = threading.Event()
        parts = queue.Queue(maxsize=3)
        threading.Thread(target=self._capture, args=(stop, parts), daemon=True, name='dinleme').start()
        threading.Thread(target=self._recognize, args=(stop, parts, model, lang), daemon=True, name='konusma').start()

    def stop(self):
        if self._stop:
            self._stop.set()
            self._stop = None

    def _capture(self, stop, parts):
        try:
            vad = self._vad()
            for block in self._source():
                if stop.is_set():
                    break
                if self._muted():
                    continue
                vad.accept_waveform(block)
                while not vad.empty():
                    samples = vad.front.samples
                    vad.pop()
                    if parts.full():  # bilgisayar yetişemiyor: en eskisi bırakılır
                        try:
                            parts.get_nowait()
                        except queue.Empty:
                            pass
                    parts.put(samples)
        except Exception as e:
            log.error('Ses alınamadı: %s: %s', type(e).__name__, e)
            if not stop.is_set():
                self._on_error()
        parts.put(None)

    def _recognize(self, stop, parts, model, lang):
        try:
            recognizer = self._recognizer(model, lang, self._data_dir)
            while (samples := parts.get()) is not None and not stop.is_set():
                text = recognizer.read(samples)
                if text and not stop.is_set():
                    self._submit(text)
        except Exception as e:
            log.error('Konuşma yazıya dökülemedi: %s: %s', type(e).__name__, e)
            if not stop.is_set():
                self._on_error()
