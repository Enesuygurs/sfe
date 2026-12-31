"""Çeviri hizmetleri, önbellek ve yedek hizmete geçiş."""
import logging
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

import requests

from .languages import SOURCE_LANGUAGES, google_target, libre_target

log = logging.getLogger('sfe.ceviri')
TIMEOUT = 5  # canlı altyazıda bundan geç gelen çeviri işe yaramaz


class TranslationError(Exception):
    """kind: anahtar | kota | hiz | ag | dil | servis"""

    def __init__(self, kind, detail=''):
        super().__init__(f'{kind}: {detail}' if detail else kind)
        self.kind = kind


@dataclass
class Translation:
    text: str
    service: str
    cached: bool = False
    ms: float = 0.0


class DeepLService:
    name = 'deepl'
    uses_context = True

    def __init__(self, api_key):
        import deepl
        if not api_key:
            raise TranslationError('anahtar')
        self._deepl = deepl
        # Tek istemci açık tutulur: bağlantı her cümlede yeniden kurulmaz.
        self._client = deepl.DeepLClient(api_key, max_retries=1, timeout_s=TIMEOUT)

    def _call(self, func, *args, **kwargs):
        d = self._deepl
        try:
            return func(*args, **kwargs)
        except d.AuthorizationException as e:
            raise TranslationError('anahtar') from e
        except d.QuotaExceededException as e:
            raise TranslationError('kota') from e
        except d.TooManyRequestsException as e:
            raise TranslationError('hiz') from e
        except d.ConnectionException as e:
            raise TranslationError('ag', type(e).__name__) from e
        except d.DeepLException as e:
            raise TranslationError('servis', str(e)) from e

    def translate(self, text, source, target, context=None, formality='default'):
        options = {'source_lang': SOURCE_LANGUAGES[source][1], 'target_lang': target}
        if context:
            options['context'] = context  # bağlam çevrilmez ve ücretlendirilmez
        if formality != 'default':
            options['formality'] = formality
        return self._call(self._client.translate_text, text, **options).text

    def usage(self):
        """(kullanılan karakter, sınır); çeviri kotası harcamaz."""
        character = self._call(self._client.get_usage).character
        return character.count, character.limit

    def close(self):
        self._client.close()


class _HttpService:
    uses_context = False

    def __init__(self):
        self._session = requests.Session()

    def _request(self, method, url, **kwargs):
        try:
            response = self._session.request(method, url, timeout=TIMEOUT, **kwargs)
        except requests.RequestException as e:
            raise TranslationError('ag', type(e).__name__) from e
        if response.status_code == 429:
            raise TranslationError('hiz')
        if response.status_code in (401, 403):
            raise TranslationError('anahtar')
        if response.status_code == 400:
            raise TranslationError('dil')
        if response.status_code >= 400:
            raise TranslationError('servis', f'HTTP {response.status_code}')
        try:
            return response.json()
        except ValueError as e:
            raise TranslationError('servis', 'geçersiz yanıt') from e

    def close(self):
        self._session.close()


class GoogleService(_HttpService):
    """Google Çeviri'nin anahtarsız web uç noktası. Resmî değildir: sınırlanabilir ya da değişebilir."""
    name = 'google'
    urls = ('https://translate.googleapis.com/translate_a/single', 'https://clients5.google.com/translate_a/single')

    def translate(self, text, source, target, context=None, formality='default'):
        params = {'client': 'gtx', 'sl': SOURCE_LANGUAGES[source][2], 'tl': google_target(target), 'dt': 't', 'q': text}
        error = None
        for url in self.urls:
            try:
                data = self._request('GET', url, params=params)
                result = ''.join(part[0] for part in data[0] if part and part[0])
                if result:
                    return result
                error = TranslationError('servis', 'boş yanıt')
            except TranslationError as e:
                error = e
            except (TypeError, IndexError, KeyError):
                error = TranslationError('servis', 'beklenmeyen yanıt')
        raise error


class LibreTranslateService(_HttpService):
    """Kendi bilgisayarınızda çalıştırılabilen açık kaynaklı hizmet: metin dışarı gönderilmez."""
    name = 'libretranslate'

    def __init__(self, url):
        super().__init__()
        self._url = url.rstrip('/') + '/translate'

    def translate(self, text, source, target, context=None, formality='default'):
        source_code = {'zh-CN': 'zh-Hans', 'zh-TW': 'zh-Hant'}.get(SOURCE_LANGUAGES[source][2], SOURCE_LANGUAGES[source][2])
        data = self._request('POST', self._url, json={'q': text, 'source': source_code, 'target': libre_target(target),
                                                      'format': 'text'})
        result = data.get('translatedText') if isinstance(data, dict) else None
        if not result:
            raise TranslationError('servis', 'boş yanıt')
        return result


class TranslationCache:
    """En son kullanılanları tutan önbellek; istenirse SQLite dosyasında kalıcıdır."""

    def __init__(self, size=500, path=None):
        self._lock = threading.Lock()
        self._items = OrderedDict()
        self._db = None
        self.configure(size, path)

    def configure(self, size, path=None):
        with self._lock:
            self._size = size
            if self._db:
                self._db.close()
                self._db = None
            if path and size:
                try:
                    self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
                    self._db.execute('CREATE TABLE IF NOT EXISTS ceviri (anahtar TEXT PRIMARY KEY, metin TEXT, zaman REAL)')
                    self._db.execute('DELETE FROM ceviri WHERE anahtar NOT IN '
                                     '(SELECT anahtar FROM ceviri ORDER BY zaman DESC LIMIT ?)', (size,))
                    for key, text in self._db.execute('SELECT anahtar, metin FROM ceviri ORDER BY zaman'):
                        self._items[key] = text
                except sqlite3.Error as e:
                    log.warning('Önbellek dosyası açılamadı: %s', e)
                    self._db = None
            self._trim()

    def _trim(self):
        while len(self._items) > self._size:
            self._items.popitem(last=False)

    @staticmethod
    def key(*parts):
        return '\x1f'.join(str(p or '') for p in parts)

    def get(self, key):
        with self._lock:
            if key not in self._items:
                return None
            self._items.move_to_end(key)
            return self._items[key]

    def put(self, key, text):
        if not self._size:
            return
        with self._lock:
            self._items[key] = text
            self._items.move_to_end(key)
            self._trim()
            if self._db:
                try:
                    self._db.execute('INSERT OR REPLACE INTO ceviri VALUES (?, ?, ?)', (key, text, time.time()))
                except sqlite3.Error as e:
                    log.warning('Önbelleğe yazılamadı: %s', e)

    def clear(self):
        with self._lock:
            self._items.clear()
            if self._db:
                self._db.execute('DELETE FROM ceviri')

    def __len__(self):
        return len(self._items)


class Translator:
    """Seçili hizmeti kullanır; hata olursa (seçilmişse) yedek hizmete geçer."""

    COOLDOWN = {'anahtar': 300, 'kota': 300, 'hiz': 20, 'ag': 5, 'servis': 5, 'dil': 20}

    def __init__(self, cache=None):
        self.cache = cache or TranslationCache()
        self._lock = threading.Lock()
        self._services = {}
        self._blocked = {}  # hizmet anahtarı -> (yeniden deneme zamanı, hata)

    @staticmethod
    def _service_key(name, s):
        return (name, {'deepl': s['api_anahtari'], 'libretranslate': s['libretranslate_adresi']}.get(name, ''))

    def _create(self, name, s):
        if name == 'deepl':
            return DeepLService(s['api_anahtari'])
        if name == 'google':
            return GoogleService()
        return LibreTranslateService(s['libretranslate_adresi'])

    def service(self, name, s):
        key = self._service_key(name, s)
        with self._lock:
            if key not in self._services:
                self._services[key] = self._create(name, s)
            return self._services[key]

    def reset(self):
        """Ayar değişince eski istemciler ve beklemeler bırakılır."""
        with self._lock:
            services, self._services = self._services, {}
            self._blocked.clear()
        for service in services.values():
            service.close()

    def translate(self, text, s, context=None):
        names = [s['ceviri_servis']]
        if s['yedek_servis'] not in ('yok', names[0]):
            names.append(s['yedek_servis'])
        first_error = None
        for name in names:
            try:
                return self._translate_with(name, text, s, context)
            except TranslationError as e:
                log.warning('%s hizmeti: %s', name, e)
                first_error = first_error or e
        raise first_error

    def _translate_with(self, name, text, s, context):
        used_context = context if name == 'deepl' else None
        formality = s['deepl_uslup'] if name == 'deepl' else ''
        cache_key = self.cache.key(name, s['kaynak_dil'], s['hedef_dil'], formality, used_context, text)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return Translation(cached, name, cached=True)
        service_key = self._service_key(name, s)
        until, error = self._blocked.get(service_key, (0, None))
        if time.monotonic() < until:
            raise error
        start = time.perf_counter()
        try:
            result = self.service(name, s).translate(text, s['kaynak_dil'], s['hedef_dil'], used_context, formality or 'default')
        except TranslationError as e:
            self._blocked[service_key] = (time.monotonic() + self.COOLDOWN[e.kind], e)
            raise
        self._blocked.pop(service_key, None)
        self.cache.put(cache_key, result)
        return Translation(result, name, ms=(time.perf_counter() - start) * 1000)
