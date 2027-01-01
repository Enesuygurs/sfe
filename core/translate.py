"""Çeviri hizmetleri, önbellek ve öbür hizmete geçiş."""
import hashlib
import logging
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

import requests

from .languages import SOURCE_LANGUAGES, google_target
from .textutil import apply_rules, parse_rules, parse_terms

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
        self._glossaries = {}  # (kaynak, hedef, terimler) -> sözlük kimliği; kurulamadıysa None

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

    def glossary(self, source, target, terms):
        """Terimler için DeepL sözlüğü; hesap ya da dil çifti desteklemiyorsa None.

        Hesapta yalnızca adı 'SFE-' ile başlayan, yani programın kendi oluşturduğu sözlükler silinir.
        """
        source, target = source.split('-')[0], target.split('-')[0]
        pair = f'SFE-{source}-{target}-'
        digest = hashlib.sha256(repr((source, target, sorted(terms.items()))).encode()).hexdigest()[:16]
        if digest not in self._glossaries:
            self._glossaries[digest] = None
            name = pair + digest
            try:
                own = [g for g in self._client.list_glossaries() if g.name.startswith('SFE-')]
                found = next((g for g in own if g.name == name), None)
                if not found:
                    for old in own:  # başka dil çiftinin sözlüğü hâlâ kullanılıyor olabilir (altyazı dosyası çevirirken)
                        if old.name.startswith(pair) or old.name.count('-') < 3:
                            self._client.delete_glossary(old)
                    found = self._client.create_glossary(name, source, target, terms)
                self._glossaries[digest] = found.glossary_id
            except (self._deepl.DeepLException, ValueError) as e:
                log.warning('DeepL sözlüğü kurulamadı, terimler metinde değiştirilecek: %s', type(e).__name__)
        return self._glossaries[digest]

    def translate(self, text, source, target, context=None, formality='default', terms=None):
        """text: tek metin ya da tek istekte gidecek metin listesi."""
        options = {'source_lang': SOURCE_LANGUAGES[source][1], 'target_lang': target}
        if terms:
            glossary = self.glossary(options['source_lang'], target, terms)
            if glossary:
                options['glossary'] = glossary
            else:
                text = [replace_terms(t, terms) for t in text] if isinstance(text, list) else replace_terms(text, terms)
        if context:
            options['context'] = context  # bağlam çevrilmez ve ücretlendirilmez
        if formality != 'default':
            options['formality'] = formality
        result = self._call(self._client.translate_text, text, **options)
        return [r.text for r in result] if isinstance(text, list) else result.text

    def usage(self):
        """(kullanılan karakter, sınır); çeviri kotası harcamaz."""
        character = self._call(self._client.get_usage).character
        return character.count, character.limit

    def close(self):
        self._client.close()


def replace_terms(text, terms):
    """Sözlüğü olmayan hizmetler için: terim, çevrilmeden önce karşılığıyla değiştirilir."""
    return apply_rules(text, parse_rules('\n'.join(f'{a} => {b}' for a, b in terms.items())))


class _HttpService:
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
    """Seçili hizmeti kullanır; hata olursa (otomatik geçiş açıksa) öbür hizmete geçer."""

    COOLDOWN = {'anahtar': 300, 'kota': 300, 'hiz': 20, 'ag': 5, 'servis': 5, 'dil': 20}

    def __init__(self, cache=None):
        self.cache = cache or TranslationCache()
        self._lock = threading.Lock()
        self._services = {}
        self._blocked = {}  # hizmet anahtarı -> (yeniden deneme zamanı, hata)

    @staticmethod
    def _service_key(name, s):
        return name, s['api_anahtari'] if name == 'deepl' else ''

    def _create(self, name, s):
        if name == 'deepl':
            return DeepLService(s['api_anahtari'])
        return GoogleService()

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
        other = 'google' if names[0] == 'deepl' else 'deepl'
        if s['otomatik_gecis'] and (other != 'deepl' or s['api_anahtari']):
            names.append(other)
        first_error = None
        for name in names:
            try:
                return self._translate_with(name, text, s, context)
            except TranslationError as e:
                log.warning('%s hizmeti: %s', name, e)
                first_error = first_error or e
        raise first_error

    def translate_many(self, texts, s, context=None):
        """Ardışık satırlar. DeepL'e tek istekte gider; olmazsa (ya da başka hizmette) satır satır çevrilir."""
        if s['ceviri_servis'] == 'deepl' and len(texts) > 1:
            service_key = self._service_key('deepl', s)
            if time.monotonic() >= self._blocked.get(service_key, (0, None))[0]:
                try:
                    return self.service('deepl', s).translate(texts, s['kaynak_dil'], s['hedef_dil'], context=context,
                                                              formality=s['deepl_uslup'], terms=parse_terms(s['sozluk']) or None)
                except TranslationError as e:
                    log.warning('deepl hizmeti: %s', e)
                    self._blocked[service_key] = (time.monotonic() + self.COOLDOWN[e.kind], e)
        return [self.translate(t, s, context).text for t in texts]

    def _translate_with(self, name, text, s, context):
        rich = name == 'deepl'
        used_context = context if rich else None
        formality = s['deepl_uslup'] if rich else ''
        terms = parse_terms(s['sozluk'])
        here = {a: b for a, b in terms.items() if a in text}  # önbellek yalnızca bu satırı etkileyen terimlere bağlıdır
        extra = [f'{a}={b}' for a, b in sorted(here.items())]
        cache_key = self.cache.key(name, s['kaynak_dil'], s['hedef_dil'], formality, used_context, *extra, text)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return Translation(cached, name, cached=True)
        service_key = self._service_key(name, s)
        until, error = self._blocked.get(service_key, (0, None))
        if time.monotonic() < until:
            raise error
        start = time.perf_counter()
        try:
            options = {'context': used_context, 'formality': formality} if rich else {}
            if here:
                if rich:
                    options['terms'] = terms
                else:
                    text = replace_terms(text, here)
            result = self.service(name, s).translate(text, s['kaynak_dil'], s['hedef_dil'], **options)
        except TranslationError as e:
            self._blocked[service_key] = (time.monotonic() + self.COOLDOWN[e.kind], e)
            raise
        self._blocked.pop(service_key, None)
        self.cache.put(cache_key, result)
        return Translation(result, name, ms=(time.perf_counter() - start) * 1000)
