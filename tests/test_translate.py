"""Hizmetler yerel sahte sunucuyla sınanır; gerçek anahtar ve kota kullanılmaz."""
import json
import threading

import pytest

import core.translate as tr
from core.languages import google_target, libre_target, same_language
from core.translate import (DeepLService, GoogleService, LibreTranslateService, TranslationCache, TranslationError,
                            Translator)


@pytest.fixture
def deepl_server(http_server, monkeypatch):
    import deepl
    original = deepl.DeepLClient
    monkeypatch.setattr(deepl, 'DeepLClient', lambda key, **kw: original(key, server_url=http_server.url, **{**kw, 'max_retries': 0}))
    http_server.handler = lambda path, body: (200, json.dumps(
        {'translations': [{'detected_source_language': 'EN', 'text': 'Merhaba.'}]}).encode())
    return http_server


def test_deepl_request_and_connection_reuse(deepl_server):
    service = DeepLService('sahte:fx')
    assert service.translate('Hello.', 'eng', 'TR', 'Önceki satır', 'prefer_less') == 'Merhaba.'
    service.translate('Bye.', 'eng', 'TR')
    first, second = (json.loads(r[2]) for r in deepl_server.requests)
    sent = {k: first[k] for k in ('text', 'source_lang', 'target_lang', 'context', 'formality')}
    assert sent == {'text': ['Hello.'], 'source_lang': 'EN', 'target_lang': 'TR', 'context': 'Önceki satır',
                    'formality': 'prefer_less'}
    assert 'context' not in second and 'formality' not in second
    assert deepl_server.requests[0][3] == deepl_server.requests[1][3]  # aynı bağlantı


@pytest.mark.parametrize('status, kind', [(403, 'anahtar'), (456, 'kota'), (429, 'hiz'), (500, 'servis')])
def test_deepl_errors(deepl_server, status, kind):
    deepl_server.handler = lambda *_: (status, b'{}')
    with pytest.raises(TranslationError) as e:
        DeepLService('sahte:fx').translate('Hello.', 'eng', 'TR')
    assert e.value.kind == kind


def test_deepl_without_key_and_offline(monkeypatch):
    with pytest.raises(TranslationError) as e:
        DeepLService('')
    assert e.value.kind == 'anahtar'
    with pytest.raises(TranslationError) as e:
        LibreTranslateService('http://127.0.0.1:1').translate('x', 'eng', 'TR')
    assert e.value.kind == 'ag'


def test_google(http_server, monkeypatch):
    monkeypatch.setattr(GoogleService, 'urls', (http_server.url + '/bozuk', http_server.url + '/iyi'))
    good = json.dumps([[['Merhaba. ', 'Hello. ', None], ['Nasılsın?', 'How are you?', None]], None, 'en']).encode()
    http_server.handler = lambda path, _b: (200, b'<html>') if path.startswith('/bozuk') else (200, good)
    assert GoogleService().translate('Hello. How are you?', 'eng', 'EN-US') == 'Merhaba. Nasılsın?'
    assert 'tl=en&' in http_server.requests[-1][1]
    http_server.handler = lambda *_: (429, b'')
    with pytest.raises(TranslationError) as e:
        GoogleService().translate('x', 'eng', 'TR')
    assert e.value.kind == 'hiz'


def test_libretranslate(http_server):
    http_server.handler = lambda *_: (200, b'{"translatedText": "Merhaba"}')
    assert LibreTranslateService(http_server.url + '/').translate('Hello', 'chi_sim', 'PT-BR') == 'Merhaba'
    assert json.loads(http_server.requests[0][2]) == {'q': 'Hello', 'source': 'zh-Hans', 'target': 'pt-BR', 'format': 'text'}


def test_language_codes():
    assert google_target('ZH-HANT') == 'zh-TW' and google_target('TR') == 'tr' and libre_target('EN-GB') == 'en'
    assert same_language('eng', 'EN-US') and not same_language('eng', 'TR') and not same_language('chi_sim', 'ZH-HANT')


def test_cache_lru_and_disk(tmp_path):
    path = str(tmp_path / 'c.db')
    cache = TranslationCache(2, path)
    for key in 'ab':
        cache.put(key, key.upper())
    cache.get('a')
    cache.put('c', 'C')
    assert cache.get('b') is None and cache.get('a') == 'A'
    again = TranslationCache(10, path)
    assert again.get('c') == 'C'
    again.clear()
    assert len(TranslationCache(10, path)) == 0
    off = TranslationCache(0)
    off.put('x', 'y')
    assert off.get('x') is None


class Fake:
    def __init__(self, name, error=None):
        self.name, self.error, self.calls = name, error, []

    def translate(self, text, source, target, context, formality):
        self.calls.append((text, context))
        if self.error:
            raise TranslationError(self.error)
        return f'{self.name}:{text}'

    def close(self):
        pass


@pytest.fixture
def fakes(monkeypatch):
    services = {'deepl': Fake('deepl'), 'google': Fake('google')}
    monkeypatch.setattr(Translator, '_create', lambda self, name, s: services[name])
    return services


def test_cache_depends_on_context(fakes, settings):
    t = Translator()
    assert not t.translate('Bank', settings, 'river').cached
    assert t.translate('Bank', settings, 'river').cached
    assert not t.translate('Bank', settings, 'money').cached
    assert len(fakes['deepl'].calls) == 2


def test_fallback_and_cooldown(fakes, settings, monkeypatch):
    settings['yedek_servis'] = 'google'
    fakes['deepl'].error = 'kota'
    t = Translator()
    assert t.translate('A', settings).text == 'google:A' and t.translate('B', settings).service == 'google'
    assert len(fakes['deepl'].calls) == 1  # kota dolunca her satırda yeniden denenmez
    fakes['google'].error = 'ag'
    with pytest.raises(TranslationError) as e:
        t.translate('C', settings)
    assert e.value.kind == 'kota'
    fakes['deepl'].error = None
    t.reset()
    assert t.translate('D', settings).service == 'deepl'


def test_translator_is_thread_safe(fakes, settings):
    t, errors = Translator(), []

    def work(n):
        try:
            for i in range(50):
                assert t.translate(str(i % 7), settings).text == f'deepl:{i % 7}'
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert not errors
