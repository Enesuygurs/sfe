"""Testler gerçek config.ini'ye dokunmaz: veri klasörü, modüller yüklenmeden önce geçici klasöre alınır."""
import os
import sys
import tempfile

os.environ['QT_QPA_PLATFORM'] = 'offscreen'  # testler pencere açmaz
os.environ['SFE_DATA_DIR'] = tempfile.mkdtemp(prefix='sfe_test_')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import config_manager as cfg


@pytest.fixture
def settings():
    """Varsayılan ayarların bağımsız kopyası."""
    return dict(cfg.DEFAULTS)


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(cfg, 'CONFIG_FILE', str(tmp_path / 'config.ini'))
    monkeypatch.setattr(cfg, 'PROFILE_DIR', str(tmp_path / 'profiller'))
    cfg.load_settings()
    yield tmp_path
    cfg.SETTINGS.update(cfg.DEFAULTS)


@pytest.fixture
def http_server():
    """Yerel sahte sunucu: `files` sabit yanıtlar, `handler` özel yanıtlar içindir. Ağa çıkılmaz."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def _answer(self):
            body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
            server.requests.append((self.command, self.path, body, self.client_address[1]))
            if server.handler:
                status, data = server.handler(self.path, body)
            else:
                data = server.files.get(self.path)
                status, data = (200, data) if data is not None else (404, b'')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    server.files, server.requests, server.handler = {}, [], None
    server.url = f'http://127.0.0.1:{server.server_port}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()
