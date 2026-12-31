"""SFE'yi kurulum gerektirmeyen bir Windows klasörüne paketler (dist/SFE/SFE.exe).

Kullanım:  python -m pip install -r requirements-dev.txt
           python tools/paketle.py [--cikti klasör]
config.ini pakete girmez. Tesseract ayrıca kurulu olmalıdır.
"""
import argparse
import os
import shutil
import sys
import tempfile

import PyInstaller.__main__
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = (256, 128, 64, 48, 40, 32, 24, 20, 16)
DATA = ('lang', 'target_languages.json', 'interface_languages.json')


def write_icon(path, work):
    """Simge her boyut için ayrı çizilir; küçükleri büyüğünden küçültülmez."""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    sys.path.insert(0, ROOT)
    from PySide6.QtGui import QGuiApplication
    from ui.icons import logo_pixmap
    app = QGuiApplication.instance() or QGuiApplication([])
    images = []
    for size in SIZES:
        png = os.path.join(work, f'{size}.png')
        logo_pixmap(size).save(png)
        images.append(Image.open(png).convert('RGBA'))
    images[0].save(path, sizes=[(s, s) for s in SIZES], append_images=images[1:])
    del app


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cikti', default=os.path.join(ROOT, 'dist'))
    out = parser.parse_args().cikti
    work = tempfile.mkdtemp(prefix='sfe_paket_')
    icon = os.path.join(work, 'sfe.ico')
    write_icon(icon, work)
    args = [os.path.join(ROOT, 'sfe.py'), '--name=SFE', '--windowed', '--noconfirm', f'--icon={icon}', f'--distpath={out}',
            f'--workpath={work}', f'--specpath={work}', f'--paths={ROOT}', '--exclude-module=tkinter']
    for item in DATA:
        target = item if os.path.isdir(os.path.join(ROOT, item)) else '.'
        args.append(f'--add-data={os.path.join(ROOT, item)}{os.pathsep}{target}')
    PyInstaller.__main__.run(args)
    # Arayüzün kullanmadığı büyük parçalar: yazılımsal OpenGL ve Qt'nin kendi çevirileri
    qt = os.path.join(out, 'SFE', '_internal', 'PySide6')
    if os.path.exists(os.path.join(qt, 'opengl32sw.dll')):
        os.remove(os.path.join(qt, 'opengl32sw.dll'))
    shutil.rmtree(os.path.join(qt, 'translations'), ignore_errors=True)
    print(f"Hazır: {os.path.join(out, 'SFE', 'SFE.exe')}")


if __name__ == '__main__':
    sys.exit(main())
