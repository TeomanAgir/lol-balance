"""Windows DPI farkındalığı + ekran ölçeği (arayüz turu, 2026-12-04 — bulanıklık düzeltmesi).

Sorun: exe DPI farkındalığı bildirmiyordu; %125 (120 dpi) ölçekli ekranda Windows pencereyi
96 dpi'da çizdirip BİT EŞLEM olarak büyütüyor → yazılar bulanık. Çözüm: Tk kökü kurulmadan
ÖNCE süreç DPI-farkında yapılır (`enable_dpi_awareness`); Tk o zaman gerçek dpi'yı görür,
punto cinsinden yazı tiplerini kendisi ölçekler, piksel ölçüleri `gui_theme.px` ile ölçeklenir.

Bu modül tkinter İMPORT ETMEZ (ekransız test edilir); Windows dışında her şey no-op'tur ve
her hata sessizce yutulur — DPI ayarı başarısız olsa bile pencere eskisi gibi açılır.
"""

from __future__ import annotations

import sys
from typing import Any, Optional

#: `SetProcessDpiAwareness` değeri: SİSTEM DPI farkındalığı. Monitör başına farkındalık (2)
#: seçilmez: Tk 8.6 `WM_DPICHANGED`'i işlemez, farklı dpi'lı ekrana taşınan pencere yanlış
#: boyutta kalırdı; sistem farkındalığında Windows o durumda yine kendisi ölçekler.
PROCESS_SYSTEM_DPI_AWARE = 1
#: `E_ACCESSDENIED`: farkındalık zaten (manifest ya da önceki çağrıyla) ayarlanmış — başarı sayılır.
E_ACCESSDENIED = -2147024891  # 0x80070005 (işaretli HRESULT)

SPI_GETWORKAREA = 0x0030

#: Tasarım ölçüleri 96 dpi'ya (Windows %100) göredir.
BASE_DPI = 96.0


def enable_dpi_awareness(*, platform: Optional[str] = None, windll: Any = None) -> Optional[str]:
    """Süreci DPI-farkında yapar. Dönüş: kullanılan yol (`"shcore"` / `"user32"`) ya da None
    (Windows değil / ikisi de olmadı). ASLA istisna fırlatmaz; Tk kökünden ÖNCE çağrılmalı."""
    if not (platform or sys.platform).startswith("win"):
        return None
    try:
        if windll is None:
            import ctypes

            windll = ctypes.windll  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return None
    try:  # Windows 8.1+
        result = windll.shcore.SetProcessDpiAwareness(PROCESS_SYSTEM_DPI_AWARE)
        if result in (0, None, E_ACCESSDENIED):
            return "shcore"
    except Exception:  # noqa: BLE001 — shcore.dll yok (Windows 7) ya da çağrı başarısız
        pass
    try:  # Windows Vista/7
        if windll.user32.SetProcessDPIAware():
            return "user32"
    except Exception:  # noqa: BLE001
        pass
    return None


def scale_from_dpi(dpi: Any) -> float:
    """`dpi / 96`, [1, 4] aralığına kısılır (bozuk/okunamayan değer → 1). Saf."""
    try:
        value = float(dpi) / BASE_DPI
    except (TypeError, ValueError):
        return 1.0
    if value != value:  # NaN
        return 1.0
    return min(4.0, max(1.0, value))


def work_area(*, platform: Optional[str] = None, windll: Any = None) -> Optional[tuple[int, int]]:
    """Ekranın görev çubuğu hariç kullanılabilir alanı (piksel) — Windows dışında / hata → None."""
    if not (platform or sys.platform).startswith("win"):
        return None
    try:
        import ctypes
        from ctypes import wintypes

        if windll is None:
            windll = ctypes.windll  # type: ignore[attr-defined]
        rect = wintypes.RECT()
        if not windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return None
        width, height = rect.right - rect.left, rect.bottom - rect.top
    except Exception:  # noqa: BLE001
        return None
    if width <= 0 or height <= 0:
        return None
    return int(width), int(height)
