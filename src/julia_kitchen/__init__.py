"""Julia Kitchen — kitchen ROM Android ala MIO-KITCHEN + patch mock location.

Aplikasi PC (Linux + Windows) berbasis Python stdlib. Konsep: level sistem
via ROM, tanpa root dan tanpa Magisk saat jalan — edit
``/system/framework/services.jar`` di dalam ROM, build ulang, lalu flash
ROM hasil build ke HP target. Patch boot/vbmeta hanya untuk mematikan
verifikasi (AVB/dm-verity).
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
