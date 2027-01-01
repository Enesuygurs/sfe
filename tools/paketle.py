"""SFE'yi kurulum gerektirmeyen bir Windows klasörüne paketler (dist/SFE/SFE.exe).

Kullanım:  python -m pip install -r requirements-dev.txt
           python tools/paketle.py [--cikti klasör] [--zip] [--kurulum]
--zip: indirilebilir arşiv, --kurulum: kurulum dosyası (Inno Setup 6 gerekir).
config.ini pakete girmez. Bilgisayarda kurulu Tesseract'ın küçültülmüş bir kopyası pakete eklenir.
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import PyInstaller.__main__
from PyInstaller.utils.hooks import collect_data_files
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


def read_version():
    with open(os.path.join(ROOT, 'config_manager.py'), encoding='utf-8') as f:
        return re.search(r"^APP_VERSION = '([\d.]+)'", f.read(), re.M).group(1)


def make_zip(folder, target):
    """Klasörü arşivler; kullanıcı verisi olabilecek dosyalar alınmaz."""
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for parent, _, files in os.walk(folder):
            for name in sorted(files):
                if name in ('config.ini', 'kelimeler.json') or name.endswith(('.log', '.db', '.sqlite')):
                    continue
                path = os.path.join(parent, name)
                z.write(path, os.path.join('SFE', os.path.relpath(path, folder)))


def find_iscc():
    places = [shutil.which('iscc')] + [os.path.join(os.environ.get(k, ''), 'Inno Setup 6', 'ISCC.exe')
                                       for k in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')]
    return next((p for p in places if p and os.path.isfile(p)), None)


def write_version_info(path, name, version):
    """Görev Yöneticisi'nde, bildirimlerde ve dosya özelliklerinde görünen ad ve sürüm."""
    numbers = tuple(int(n) for n in re.findall(r'\d+', version)[:3]) + (0,)
    fields = {'FileDescription': name, 'ProductName': name, 'CompanyName': 'Enesuygurs', 'FileVersion': version, 'ProductVersion': version,
              'InternalName': 'SFE', 'OriginalFilename': 'SFE.exe'}
    strings = ', '.join(f'StringStruct({k!r}, {v!r})' for k, v in fields.items())
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}), kids=[StringFileInfo([StringTable('040904B0', "
                f"[{strings}])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--cikti', default=os.path.join(ROOT, 'dist'))
    parser.add_argument('--zip', action='store_true')
    parser.add_argument('--kurulum', action='store_true')
    parser.add_argument('--etiket', default='')
    options = parser.parse_args()
    sys.path.insert(0, ROOT)
    version = read_version()
    if options.etiket and options.etiket != 'v' + version:
        sys.exit(f'Etiket {options.etiket}, programın sürümü {version}: APP_VERSION güncellenmeli')
    out = os.path.abspath(options.cikti)
    work = tempfile.mkdtemp(prefix='sfe_paket_')
    icon = os.path.join(work, 'sfe.ico')
    write_icon(icon, work)
    info = os.path.join(work, 'surum.txt')
    write_version_info(info, 'Subtitles for Everyone', version)
    args = [os.path.join(ROOT, 'sfe.py'), '--name=SFE', '--windowed', '--noconfirm', f'--icon={icon}',
            f'--version-file={info}', f'--distpath={out}', f'--workpath={work}', f'--specpath={work}', f'--paths={ROOT}', '--exclude-module=tkinter']
    for item in DATA:
        target = item if os.path.isdir(os.path.join(ROOT, item)) else '.'
        args.append(f'--add-data={os.path.join(ROOT, item)}{os.pathsep}{target}')
    for source, target in collect_data_files('rapidocr_onnxruntime'):
        args.append(f'--add-data={source}{os.pathsep}{target}')
    args += ['--hidden-import=dxcam', '--hidden-import=rapidocr_onnxruntime', '--hidden-import=sherpa_onnx', '--hidden-import=soundcard',
             '--hidden-import=comtypes.client', '--collect-binaries=sherpa_onnx', '--collect-data=soundcard',
             '--hidden-import=py3langid', '--collect-data=py3langid']
    PyInstaller.__main__.run(args)
    inside = os.path.join(out, 'SFE', '_internal')
    from core.winapi import find_tesseract
    if find_tesseract():
        from tesseract_topla import collect
        collect(find_tesseract(), os.path.join(inside, 'tesseract'))
    else:
        print('UYARI: Tesseract bulunamadı, pakete eklenmedi')
    for path in glob.glob(os.path.join(inside, 'cv2', 'opencv_videoio_ffmpeg*.dll')):
        os.remove(path)  # yalnızca video dosyası okumak için
    # Arayüzün kullanmadığı büyük parçalar: yazılımsal OpenGL ve Qt'nin kendi çevirileri
    qt = os.path.join(out, 'SFE', '_internal', 'PySide6')
    if os.path.exists(os.path.join(qt, 'opengl32sw.dll')):
        os.remove(os.path.join(qt, 'opengl32sw.dll'))
    shutil.rmtree(os.path.join(qt, 'translations'), ignore_errors=True)
    folder = os.path.join(out, 'SFE')
    shutil.copy2(os.path.join(ROOT, 'LISANSLAR.md'), folder)
    if options.zip:
        make_zip(folder, os.path.join(out, f'SFE-{version}-windows-x64.zip'))
    if options.kurulum:
        iscc = find_iscc()
        if not iscc:
            sys.exit('Inno Setup 6 bulunamadı: https://jrsoftware.org/isinfo.php')
        subprocess.run([iscc, '/Qp', f'/DSurum={version}', f'/DKaynak={folder}', f'/DCikti={out}', f'/DSimge={icon}',
                        os.path.join(ROOT, 'tools', 'kurulum.iss')], check=True)
    print(f"Hazır: {os.path.join(out, 'SFE', 'SFE.exe')}")


if __name__ == '__main__':
    sys.exit(main())
