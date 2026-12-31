"""Pakete girecek küçük Tesseract'ı hazırlar: program, yalnızca gereken DLL'ler ve İngilizce dil verisi.

Kurulu Tesseract'taki (Apache-2.0) dosyalar kopyalanır; DLL'lerdeki hata ayıklama bölümleri atılır (~120 MB -> ~25 MB).
Kurulu dosyalara dokunulmaz.
"""
import os
import re
import shutil
import sys

import pefile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def strip_debug(source, target):
    """MinGW'nin '/4', '/19' adlı DWARF bölümlerini ve simge tablosunu atar. Bölümler dosyanın sonunda olmalıdır."""
    pe = pefile.PE(source, fast_load=True)
    names = [s.Name.rstrip(b'\0').decode('latin1') for s in pe.sections]
    first = next((i for i, n in enumerate(names) if re.fullmatch(r'/\d+', n)), None)
    if first is None or not all(re.fullmatch(r'/\d+', n) for n in names[first:]):
        pe.close()
        shutil.copy2(source, target)
        return
    kept, last = pe.sections[:first], pe.sections[first - 1]
    end = max(s.PointerToRawData + s.SizeOfRawData for s in kept)
    align = pe.OPTIONAL_HEADER.SectionAlignment
    for section in pe.sections[first:]:
        pe.set_bytes_at_offset(section.get_file_offset(), b'\0' * section.sizeof())
    pe.FILE_HEADER.NumberOfSections = first
    pe.FILE_HEADER.PointerToSymbolTable = pe.FILE_HEADER.NumberOfSymbols = 0
    pe.OPTIONAL_HEADER.SizeOfImage = (last.VirtualAddress + last.Misc_VirtualSize + align - 1) // align * align
    pe.OPTIONAL_HEADER.CheckSum = 0
    data = pe.write()[:end]
    pe.close()
    with open(target, 'wb') as f:
        f.write(data)


def imports(path):
    pe = pefile.PE(path, fast_load=True)
    pe.parse_data_directories([pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
    result = [e.dll.decode().lower() for e in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', [])]
    pe.close()
    return result


def collect(tesseract_exe, out):
    home = os.path.dirname(tesseract_exe)
    here = {f.lower(): f for f in os.listdir(home)}
    needed, queue = set(), [os.path.basename(tesseract_exe).lower()]
    while queue:
        name = queue.pop()
        if name in here and name not in needed:
            needed.add(name)
            queue += imports(os.path.join(home, here[name]))
    os.makedirs(os.path.join(out, 'tessdata'), exist_ok=True)
    for name in sorted(needed):
        strip_debug(os.path.join(home, here[name]), os.path.join(out, here[name]))
    shutil.copy2(os.path.join(home, 'tessdata', 'eng.traineddata'), os.path.join(out, 'tessdata'))
    for folder in ('tessconfigs', 'configs'):
        if os.path.isdir(os.path.join(home, 'tessdata', folder)):
            shutil.copytree(os.path.join(home, 'tessdata', folder), os.path.join(out, 'tessdata', folder), dirs_exist_ok=True)
    return out


if __name__ == '__main__':
    sys.path.insert(0, ROOT)
    from core.winapi import find_tesseract
    exe = find_tesseract()
    if not exe or len(sys.argv) != 2:
        sys.exit('Kullanım: python tools/tesseract_topla.py <klasör>  (Tesseract kurulu olmalıdır)')
    collect(exe, sys.argv[1])
    print(sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(sys.argv[1]) for f in fs) // 1_000_000, 'MB')
