"""Tes Julia Kitchen — pytest. Semua tes pakai direktori sementara (tmp_path).

Tidak ada tes yang menyentuh file beneran di luar tmp_path, tidak ada
yang butuh Java, ROM nyata, atau HP.
"""

import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

FIXTURES = Path(__file__).parent / "fixtures"


def copy_fixture_smali(tmp_path: Path, name: str = "smali") -> Path:
    """Salin folder fixture smali ke tmp_path (tes tidak mengubah fixture asli)."""
    dest = tmp_path / name
    shutil.copytree(FIXTURES / "smali", dest)
    return dest
