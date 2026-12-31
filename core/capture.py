"""Ekran yakalama: GDI (mss) ve DXGI (dxcam).

GDI her yerde çalışır ama bazı tam ekran oyunlarda siyah görüntü verir. Otomatik yöntemde görüntü bütünüyle siyahsa
DXGI denenir; o görüyorsa onunla devam edilir. DXGI nesneleri tek kilitle korunur: önizleme ve tarama ayrı iş parçacığıdır.
"""
import logging
import threading
import time

import mss
import numpy as np

log = logging.getLogger('sfe.yakalama')
METHODS = ('otomatik', 'gdi', 'dxgi')
RETRY = 10  # DXGI açılamazsa bu kadar saniye sonra yeniden denenir

method = 'otomatik'
_local = threading.local()
_lock = threading.Lock()
_cameras = {}
_blocked_until = 0.0
_prefer_dxgi = False


def set_method(name):
    global method, _prefer_dxgi, _blocked_until
    method, _prefer_dxgi, _blocked_until = name, False, 0.0


def is_black(image):
    return not (image[:, :, :3] if image.ndim == 3 else image).any()


def grab_gdi(region):
    """mss nesnesi iş parçacığı başına bir kez açılır."""
    sct = getattr(_local, 'sct', None)
    if sct is None:
        factory = getattr(mss, 'MSS', None) or mss.mss  # mss 10.2 öncesi yalnızca mss.mss içerir
        sct = _local.sct = factory()
    try:
        return np.array(sct.grab(region))
    except Exception:
        # Ekran çözünürlüğü değişince ya da kilit ekranından dönünce eski tutamaç geçersiz kalabilir.
        _local.sct = None
        raise


def _find_output(region):
    """Bölgenin bulunduğu ekran: (aygıt, çıkış, sol, üst, sağ, alt). Bölge ekrana sığmıyorsa None."""
    import dxcam
    factory = getattr(dxcam, '__factory')
    for d, outputs in enumerate(factory.outputs):
        for o, output in enumerate(outputs):
            output.update_desc()
            c = output.desc.DesktopCoordinates
            if (c.left <= region['left'] and c.top <= region['top'] and region['left'] + region['width'] <= c.right
                    and region['top'] + region['height'] <= c.bottom):
                return d, o, c.left, c.top
    return None


def grab_dxgi(region):
    """Başarısızsa None; hata tarama döngüsünü durdurmaz."""
    global _blocked_until
    if time.monotonic() < _blocked_until:
        return None
    with _lock:
        try:
            import dxcam
            found = _find_output(region)
            if not found:
                return None
            device, output, left, top = found
            camera = _cameras.get((device, output))
            if camera is None:
                camera = _cameras[device, output] = dxcam.create(device_idx=device, output_idx=output, output_color='BGRA')
            x, y = region['left'] - left, region['top'] - top
            frame = camera.grab(region=(x, y, x + region['width'], y + region['height']), new_frame_only=False)
            return None if frame is None else np.array(frame)
        except Exception as e:  # sürücü, uzak masaüstü ya da çözünürlük değişimi
            log.warning('DXGI yakalama kullanılamadı: %s', type(e).__name__)
            _blocked_until = time.monotonic() + RETRY
            for camera in _cameras.values():
                try:
                    camera.release()
                except Exception:
                    pass
            _cameras.clear()
            return None


def grab(region):
    """Bölgeyi BGRA dizi olarak yakalar."""
    global _prefer_dxgi
    if method == 'gdi':
        return grab_gdi(region)
    if method == 'dxgi' or _prefer_dxgi:
        image = grab_dxgi(region)
        if image is not None and (method == 'dxgi' or not is_black(image)):
            return image
        _prefer_dxgi = False
        return grab_gdi(region)
    image = grab_gdi(region)
    if is_black(image):
        other = grab_dxgi(region)
        if other is not None and not is_black(other):
            log.info('GDI siyah görüntü verdi, DXGI ile devam ediliyor')
            _prefer_dxgi = True
            return other
    return image


def screen_is_black(region):
    """Bölgenin bulunduğu ekranın tamamı iki yöntemle de siyah mı? (film şeridindeki siyah bant yanlış alarm vermesin)"""
    sct = (getattr(mss, 'MSS', None) or mss.mss)()
    try:
        x, y = region['left'] + region['width'] / 2, region['top'] + region['height'] / 2
        area = next((m for m in sct.monitors[1:] if m['left'] <= x < m['left'] + m['width']
                     and m['top'] <= y < m['top'] + m['height']), None)
    finally:
        sct.close()
    if not area:
        return False
    area = {k: area[k] for k in ('left', 'top', 'width', 'height')}
    if not is_black(grab_gdi(area)):
        return False
    other = grab_dxgi(area)
    return other is None or is_black(other)
