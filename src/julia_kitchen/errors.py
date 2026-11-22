"""Error khusus Julia Kitchen.

Semua error yang bisa dijelaskan ke pengguna memakai kelas-kelas ini, supaya
CLI dan GUI bisa menampilkan pesan yang sama dan exit code yang konsisten.
"""


class KitchenError(Exception):
    """Error umum yang pesannya aman ditampilkan ke pengguna."""

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.message = message
        self.hint = hint


class PatchFailed(KitchenError):
    """Patch gagal — dipakai untuk gagal keras (fail loudly).

    Dipakai kalau kelas target tidak ditemukan sama sekali, supaya tool
    TIDAK PERNAH menghasilkan jar yang kelihatan ter-patch padahal tidak
    ada yang diubah (silent no-op ala Smali Patcher fOmey di Android 12).
    """


class ToolMissing(KitchenError):
    """Tool eksternal (baksmali, apktool, magiskboot, ...) belum terpasang.

    ``tool`` adalah nama tool-nya, ``hint`` berisi cara install di
    Windows dan Linux.
    """

    def __init__(self, tool: str, hint: str = ""):
        super().__init__(f"Tool eksternal belum terpasang: {tool}", hint)
        self.tool = tool
