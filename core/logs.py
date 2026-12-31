"""Günlük kaydı: konsol + dönen dosya. Bilinen gizli değerler (API anahtarı) kayda yazılmaz."""
import logging
import os
import sys
from logging.handlers import RotatingFileHandler


class SecretFilter(logging.Filter):
    """İletide geçen gizli değerleri maskeler (hata iletileri dahil)."""

    def __init__(self, get_secrets):
        super().__init__()
        self.get_secrets = get_secrets

    def filter(self, record):
        message = record.getMessage()
        if record.exc_info:
            message += '\n' + logging.Formatter().formatException(record.exc_info)
            record.exc_info = record.exc_text = None
        for secret in self.get_secrets():
            if secret and len(secret) >= 6:
                message = message.replace(secret, '***')
        record.msg, record.args = message, ()
        return True


def setup_logging(data_dir, get_secrets, verbose=False):
    root = logging.getLogger('sfe')
    for handler in root.handlers[:]:
        root.removeHandler(handler)
        handler.close()
    root.propagate = False
    formatter = logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s')
    handlers = []
    if sys.stderr is not None:  # penceresiz .exe'de konsol yoktur
        handlers.append(logging.StreamHandler())
    try:
        handlers.append(RotatingFileHandler(os.path.join(data_dir, 'sfe.log'), maxBytes=1_000_000, backupCount=2,
                                            encoding='utf-8', delay=True))
    except OSError:
        pass
    for handler in handlers:
        handler.setFormatter(formatter)
        handler.addFilter(SecretFilter(get_secrets))
        root.addHandler(handler)
    set_verbose(verbose)


def set_verbose(verbose):
    logging.getLogger('sfe').setLevel(logging.DEBUG if verbose else logging.INFO)
