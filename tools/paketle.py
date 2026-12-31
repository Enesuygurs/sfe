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
DATA = ('lang', 'target_languages.json', 'interface_languages.json')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cikti', default=os.path.join(ROOT, 'dist'))
    out = parser.parse_args().cikti
    work = tempfile.mkdtemp(prefix='sfe_paket_')
    icon = os.path.join(work, 'sfe.ico')
    Image.open(os.path.join(ROOT, 'images', 'icon.png')).convert('RGBA').save(icon, sizes=[(s, s) for s in (16, 32, 48, 256)])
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
