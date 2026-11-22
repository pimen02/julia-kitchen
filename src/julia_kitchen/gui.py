"""Antarmuka grafis Julia Kitchen (Tkinter — stdlib Python).

Dipilih Tkinter karena sudah termasuk di Python standar Windows + Linux:
tanpa ``pip install`` tambahan, tanpa PySide6/Qt. GUI memanggil lapisan
layanan yang SAMA dengan CLI (``kitchen.py``), jadi hasilnya identik.

Tab:
* Proyek & ROM — buat project, unpack ROM, deteksi versi/layout
* Mock Location — patch A/B/C, verifikasi, final check, repack (final)
* Boot & VBMeta — unpack/repack boot, dtbo, patch vbmeta, Magisk (terpisah)
* Images — super, filesystem, debloat, TAR, repack semua image
* APK — apktool decode/build, jadx, apksigner
* Flash — rencana flash + checklist keselamatan

Semua pekerjaan berat jalan di thread terpisah supaya jendela tidak
membeku; log tampil di panel bawah.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from pathlib import Path

from . import __version__, images, rom as rom_mod
from .apk import apktool_build, apktool_decode, jadx_decompile
from .debloat import list_system_apps, remove_apps
from .detect import detect
from .errors import KitchenError
from .flash import build_flash_plan
from .kitchen import (
    final_check,
    load_manifest,
    mark_debloated,
    mark_magisk_patched,
    patch_boot_file,
    patch_smali_folder,
    patch_vbmeta_file,
    require_safe_or_confirm,
)
from .project import ProjectStore
from .tools import check_tools

TITLE = f"Julia Kitchen v1.0.0 — Kitchen ROM + Patch Mock Location"


class KitchenApp(tk.Tk):
    """Jendela utama Julia Kitchen."""

    def __init__(self) -> None:
        super().__init__()
        self.title(TITLE)
        self.geometry("900x640")
        self._task_queue: queue.Queue = queue.Queue()
        self._build_widgets()
        self.after(100, self._poll_tasks)

    # -- kerangka ------------------------------------------------------
    def _build_widgets(self) -> None:
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        self._build_rom_tab()
        self._build_patch_tab()
        self._build_boot_tab()
        self._build_images_tab()
        self._build_debloat_tab()
        self._build_apk_tab()
        self._build_flash_tab()
        self._build_tools_tab()

        # Log + status di bawah.
        log_frame = ttk.LabelFrame(self, text="Log")
        log_frame.pack(fill=tk.BOTH, expand=False, padx=8, pady=(0, 8))
        self.log_text = tk.Text(log_frame, height=9, wrap=tk.WORD)
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.log_text.configure(state=tk.DISABLED)
        self.status_var = tk.StringVar(value="Siap.")
        self.status_bar = ttk.Label(self, textvariable=self.status_var, relief=tk.SUNKEN)
        self.status_bar.pack(fill=tk.X, padx=8, pady=(0, 8))
        self.progress = ttk.Progressbar(self, mode="indeterminate")
        self.progress.pack(fill=tk.X, padx=8, pady=(0, 8))

    # -- helper --------------------------------------------------------
    def log(self, text: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, text + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def set_status(self, text: str) -> None:
        self.status_var.set(text)

    def run_in_thread(self, label: str, func, *args, **kwargs) -> None:
        """Jalankan fungsi layanan di thread terpisah; hasilnya masuk log."""
        self.set_status(label + " ...")
        self.progress.start(10)

        def worker() -> None:
            try:
                result = func(*args, **kwargs)
                self._task_queue.put(("ok", label, result))
            except Exception as exc:  # noqa: BLE001 — tampilkan apa adanya
                self._task_queue.put(("error", label, exc))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_tasks(self) -> None:
        try:
            while True:
                kind, label, payload = self._task_queue.get_nowait()
                self.progress.stop()
                if kind == "ok":
                    self.set_status(f"{label}: selesai.")
                    self.log(f"[OK] {label}\n{payload}")
                else:
                    self.set_status(f"{label}: GAGAL — {payload}")
                    self.log(f"[GAGAL] {label}: {payload}")
                    if isinstance(payload, KitchenError) and payload.hint:
                        self.log(f"Petunjuk: {payload.hint}")
        except queue.Empty:
            pass
        self.after(100, self._poll_tasks)

    @staticmethod
    def _entry_row(parent, label: str, width: int = 60) -> tuple[ttk.Entry, tk.StringVar]:
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.X, padx=8, pady=3)
        ttk.Label(frame, text=label, width=22, anchor=tk.W).pack(side=tk.LEFT)
        var = tk.StringVar()
        entry = ttk.Entry(frame, textvariable=var, width=width)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        return entry, var

    def _pick_file(self, var: tk.StringVar, title: str = "Pilih file") -> None:
        path = filedialog.askopenfilename(title=title)
        if path:
            var.set(path)

    def _pick_dir(self, var: tk.StringVar, title: str = "Pilih folder") -> None:
        path = filedialog.askdirectory(title=title)
        if path:
            var.set(path)

    def _browse_buttons(self, parent, file_var, dir_var=None) -> None:
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.X, padx=8, pady=3)
        if file_var is not None:
            ttk.Button(frame, text="Pilih File...",
                       command=lambda: self._pick_file(file_var)).pack(side=tk.LEFT, padx=2)
        if dir_var is not None:
            ttk.Button(frame, text="Pilih Folder...",
                       command=lambda: self._pick_dir(dir_var)).pack(side=tk.LEFT, padx=2)

    # -- tab 1: Proyek & ROM -------------------------------------------
    def _build_rom_tab(self) -> None:
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="Proyek & ROM")

        _, self.rom_project_name = self._entry_row(tab, "Nama project")
        _, self.rom_source = self._entry_row(tab, "File/folder ROM")
        self._browse_buttons(tab, self.rom_source)
        _, self.rom_dest = self._entry_row(tab, "Folder kerja (unpack)")
        self._browse_buttons(tab, None, self.rom_dest)

        btns = ttk.Frame(tab)
        btns.pack(fill=tk.X, padx=8, pady=6)
        ttk.Button(btns, text="Buat Project",
                   command=self._on_create_project).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Unpack ROM",
                   command=self._on_unpack).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Deteksi Versi + Layout",
                   command=self._on_detect).pack(side=tk.LEFT, padx=2)

        ttk.Label(
            tab,
            text="Alur: buat project -> unpack ROM -> deteksi (API level, layout "
                 "mock 12+ / pre-12, services.jar ada atau stripped).",
            wraplength=820, justify=tk.LEFT,
        ).pack(fill=tk.X, padx=8, pady=6)

    def _on_create_project(self) -> None:
        name = self.rom_project_name.get().strip()
        if not name:
            messagebox.showwarning("Nama kosong", "Isi dulu nama project.")
            return
        store = ProjectStore()
        project = store.create(name)
        self.log(f"[OK] Project dibuat: {project.path}")
        self.set_status(f"Project {name} dibuat.")

    def _on_unpack(self) -> None:
        source, dest = self.rom_source.get(), self.rom_dest.get()
        if not source or not dest:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file ROM dan folder kerja.")
            return
        self.run_in_thread(
            "Unpack ROM",
            lambda: str(rom_mod.unpack_rom(source, dest).to_dict()),
        )

    def _on_detect(self) -> None:
        dest = self.rom_dest.get()
        if not dest:
            messagebox.showwarning("Belum lengkap", "Pilih dulu folder kerja (hasil unpack).")
            return
        self.run_in_thread("Deteksi", lambda: str(detect(dest).to_dict()))

    # -- tab 2: Mock Location -------------------------------------------
    def _build_patch_tab(self) -> None:
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="Mock Location")

        _, self.patch_smali_dir = self._entry_row(tab, "Folder .smali (baksmali)")
        self._browse_buttons(tab, None, self.patch_smali_dir)
        _, self.patch_jar = self._entry_row(tab, "services.jar (mode jar)")
        self._browse_buttons(tab, self.patch_jar)
        _, self.patch_project = self._entry_row(tab, "Folder project (manifest)")
        self._browse_buttons(tab, None, self.patch_project)

        check_frame = ttk.LabelFrame(tab, text="Patch yang dipakai")
        check_frame.pack(fill=tk.X, padx=8, pady=6)
        self.patch_a = tk.BooleanVar(value=True)
        self.patch_b = tk.BooleanVar(value=False)
        self.patch_c = tk.BooleanVar(value=False)
        ttk.Checkbutton(check_frame, text="A — mock-hide (wajib, NOP setIsFromMockProvider)",
                        variable=self.patch_a).pack(anchor=tk.W, padx=6)
        ttk.Checkbutton(check_frame, text="B — mock-permission (tanpa izin mock di Developer Options)",
                        variable=self.patch_b).pack(anchor=tk.W, padx=6)
        ttk.Checkbutton(check_frame, text="C — gnss-off (matikan update GPS asli)",
                        variable=self.patch_c).pack(anchor=tk.W, padx=6)

        btns = ttk.Frame(tab)
        btns.pack(fill=tk.X, padx=8, pady=6)
        ttk.Button(btns, text="Jalankan Patch",
                   command=self._on_patch).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Verifikasi Patch",
                   command=self._on_verify).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Final Check (boot+vbmeta)",
                   command=self._on_final_check).pack(side=tk.LEFT, padx=2)

        # Repack final dengan aturan keras.
        final_frame = ttk.LabelFrame(tab, text="Repack final (aturan keras)")
        final_frame.pack(fill=tk.X, padx=8, pady=6)
        ttk.Label(
            final_frame,
            text="ROM oprek WAJIB patch boot + vbmeta, kalau tidak = bootloop. "
                 "Repack final menolak lanjut kalau belum dipatch, kecuali "
                 "kamu centang konfirmasi risiko di bawah.",
            wraplength=820, justify=tk.LEFT,
        ).pack(fill=tk.X, padx=6, pady=4)
        self.confirm_risk = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            final_frame,
            text="Saya paham risikonya: lanjut repack TANPA patch boot/vbmeta "
                 "(HP hampir pasti bootloop)",
            variable=self.confirm_risk,
        ).pack(anchor=tk.W, padx=6)
        ttk.Button(final_frame, text="Repack Final (cek aturan)",
                   command=self._on_repack_final).pack(anchor=tk.W, padx=6, pady=6)

    def _selected_patches(self) -> tuple[str, ...]:
        patches = []
        if self.patch_a.get():
            patches.append("A")
        if self.patch_b.get():
            patches.append("B")
        if self.patch_c.get():
            patches.append("C")
        return tuple(patches) or ("A",)

    def _on_patch(self) -> None:
        smali_dir = self.patch_smali_dir.get().strip()
        project = self.patch_project.get().strip() or None
        if not smali_dir:
            messagebox.showwarning(
                "Belum lengkap",
                "Pilih dulu folder .smali hasil baksmali. "
                "Mode services.jar langsung butuh baksmali/smali terpasang — "
                "lihat tab Tools.",
            )
            return
        patches = self._selected_patches()
        self.run_in_thread(
            "Patch mock location",
            lambda: str(patch_smali_folder(smali_dir, patches, project)),
        )

    def _on_verify(self) -> None:
        from .kitchen import verify_path

        target = self.patch_smali_dir.get().strip() or self.patch_jar.get().strip()
        if not target:
            messagebox.showwarning("Belum lengkap", "Pilih dulu folder smali / services.jar.")
            return
        self.run_in_thread("Verifikasi", lambda: str(verify_path(target)))

    def _on_final_check(self) -> None:
        project = self.patch_project.get().strip()
        if not project:
            messagebox.showwarning("Belum lengkap", "Isi dulu folder project (manifest).")
            return
        self.run_in_thread("Final check", lambda: str(final_check(project).to_dict()))

    def _on_repack_final(self) -> None:
        project = self.patch_project.get().strip()
        if not project:
            messagebox.showwarning("Belum lengkap", "Isi dulu folder project (manifest).")
            return
        confirmed = self.confirm_risk.get()
        try:
            check = require_safe_or_confirm(project, confirmed_risk=confirmed)
        except KitchenError as exc:
            messagebox.showerror("DITOLAK — risiko bootloop", str(exc))
            self.log(f"[GAGAL] Repack final ditolak: {exc}")
            return
        if not check.safe_to_flash:
            self.log("[PERINGATAN] Repack final dilanjutkan dengan konfirmasi "
                     "risiko — hasil DITANDAI TIDAK AMAN DI-FLASH (bootloop).")
            messagebox.showwarning(
                "Tidak aman di-flash",
                "Repack dilanjutkan atas konfirmasimu, tapi hasil ini "
                "DITANDAI TIDAK AMAN DI-FLASH (berisiko bootloop).",
            )
        else:
            self.log("[OK] Final check lolos — repack final aman di-flash "
                     "(sesuai manifest).")
            self.set_status("Final check lolos.")

    # -- tab 3: Boot & VBMeta -------------------------------------------
    def _build_boot_tab(self) -> None:
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="Boot & VBMeta")

        _, self.boot_img = self._entry_row(tab, "boot.img / vbmeta.img")
        self._browse_buttons(tab, self.boot_img)
        _, self.boot_out = self._entry_row(tab, "Output (kosong = timpa asli)")
        self._browse_buttons(tab, self.boot_out)
        _, self.boot_project = self._entry_row(tab, "Folder project (manifest)")
        self._browse_buttons(tab, None, self.boot_project)

        btns = ttk.Frame(tab)
        btns.pack(fill=tk.X, padx=8, pady=6)
        ttk.Button(btns, text="Info Boot", command=self._on_boot_info).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Unpack Boot", command=self._on_boot_unpack).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Repack Boot", command=self._on_boot_repack).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Patch Boot", command=self._on_boot_patch).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Info VBMeta", command=self._on_vbmeta_info).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Patch VBMeta", command=self._on_vbmeta_patch).pack(side=tk.LEFT, padx=2)

        ttk.Label(
            tab,
            text="Patch boot/vbmeta di sini adalah patch VERIFIKASI (matikan "
                 "AVB/dm-verity supaya ROM oprek bisa boot). Ini BUKAN patch "
                 "Magisk buat root — Magisk dipisah di bawah dan tidak pernah "
                 "dipanggil alur utama.",
            wraplength=820, justify=tk.LEFT,
        ).pack(fill=tk.X, padx=8, pady=6)

        magisk_frame = ttk.LabelFrame(tab, text="Magisk — OPSIONAL, buat root (TERPISAH, bukan alur utama)")
        magisk_frame.pack(fill=tk.X, padx=8, pady=6)
        ttk.Label(
            magisk_frame,
            text="PERINGATAN: Magisk = root. HP jadi ter-root, aplikasi bank / "
                 "Play Integrity bisa bermasalah, dan image yang salah bisa "
                 "bikin bootloop. Jangan campur dengan alur ROM tanpa root "
                 "di atas — Magisk hanya jalan kalau kamu tekan tombol di "
                 "sini dan konfirmasi risikonya.",
            wraplength=820, justify=tk.LEFT, foreground="red",
        ).pack(fill=tk.X, padx=6, pady=4)
        _, self.magisk_patched = self._entry_row(magisk_frame, "magisk_patched.img (dari aplikasi Magisk)")
        self._browse_buttons(magisk_frame, self.magisk_patched)
        _, self.magisk_apk = self._entry_row(magisk_frame, "APK Magisk (untuk Jalur B — sebagian)")
        self._browse_buttons(magisk_frame, self.magisk_apk)
        mbtns = ttk.Frame(magisk_frame)
        mbtns.pack(fill=tk.X, padx=6, pady=6)
        ttk.Button(mbtns, text="Info risiko Magisk",
                   command=self._on_magisk_info).pack(side=tk.LEFT, padx=2)
        ttk.Button(mbtns, text="Verifikasi magisk_patched.img (Jalur A)",
                   command=self._on_magisk_verify).pack(side=tk.LEFT, padx=2)
        ttk.Button(mbtns, text="Patch via magiskboot — sebagian (Jalur B)",
                   command=self._on_magisk_patch).pack(side=tk.LEFT, padx=2)

    def _on_boot_info(self) -> None:
        path = self.boot_img.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file boot.img.")
            return
        self.run_in_thread("Info boot", lambda: str(images.parse_boot_image(path).to_dict()))

    def _on_boot_unpack(self) -> None:
        path, out = self.boot_img.get(), self.boot_out.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file boot.img.")
            return
        dest = Path(out) if out else Path(path).parent / (Path(path).stem + ".unpacked")
        self.run_in_thread("Unpack boot", lambda: str(images.unpack_boot_image(path, dest).to_dict()))

    def _on_boot_repack(self) -> None:
        folder, out = self.boot_img.get(), self.boot_out.get()
        if not folder:
            messagebox.showwarning("Belum lengkap", "Pilih dulu folder hasil unpack boot.")
            return
        dest = Path(out) if out else Path(folder).parent / (Path(folder).name + ".repacked.img")
        self.run_in_thread("Repack boot", lambda: str(images.repack_boot_image(folder, dest).to_dict()))

    def _on_boot_patch(self) -> None:
        path, out = self.boot_img.get(), self.boot_out.get()
        project = self.boot_project.get().strip() or None
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file boot.img.")
            return
        self.run_in_thread("Patch boot", lambda: str(patch_boot_file(path, out or None, project)))

    def _on_vbmeta_info(self) -> None:
        path = self.boot_img.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file vbmeta.img.")
            return
        self.run_in_thread("Info vbmeta", lambda: str(images.parse_vbmeta_image(path).to_dict()))

    def _on_vbmeta_patch(self) -> None:
        path, out = self.boot_img.get(), self.boot_out.get()
        project = self.boot_project.get().strip() or None
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file vbmeta.img.")
            return
        if not messagebox.askyesno(
            "Patch VBMeta",
            "Patch vbmeta (disable verity + verification) hanya bermakna "
            "dengan bootloader sudah unlock. Lanjutkan?",
        ):
            return
        self.run_in_thread("Patch vbmeta", lambda: str(patch_vbmeta_file(path, out or None, project)))

    def _on_magisk_info(self) -> None:
        from .magisk import MAGISK_RISKS

        messagebox.showinfo("Magisk — risiko root", images.MAGISK_WARNING +
                            "\n\n" + MAGISK_RISKS)

    def _magisk_confirm(self) -> bool:
        from .magisk import MAGISK_CONFIRM_TEXT

        return messagebox.askyesno(
            "Konfirmasi root — Magisk",
            images.MAGISK_WARNING + "\n\n" + MAGISK_CONFIRM_TEXT +
            "\n\nLanjutkan?",
        )

    def _on_magisk_verify(self) -> None:
        from .magisk import verify_magisk_patched

        stock, patched = self.boot_img.get(), self.magisk_patched.get()
        project = self.boot_project.get().strip() or None
        if not stock or not patched:
            messagebox.showwarning(
                "Belum lengkap",
                "Isi dulu boot.img stok (baris atas) dan magisk_patched.img "
                "(dari aplikasi Magisk).")
            return
        if not self._magisk_confirm():
            return

        def _do() -> str:
            result = verify_magisk_patched(stock, patched)
            if project:
                mark_magisk_patched(project, stock, patched, result)
            return str(result)

        self.run_in_thread("Verifikasi magisk_patched.img", _do)

    def _on_magisk_patch(self) -> None:
        from .magisk import patch_with_magiskboot

        boot, apk = self.boot_img.get(), self.magisk_apk.get()
        project = self.boot_project.get().strip() or None
        if not boot or not apk:
            messagebox.showwarning(
                "Belum lengkap",
                "Isi dulu boot.img stok (baris atas) dan APK Magisk.")
            return
        if not self._magisk_confirm():
            return
        work_dir = (Path(project) / "magisk-work") if project else "magisk-work"

        def _do() -> str:
            result = patch_with_magiskboot(boot, apk, work_dir)
            return str(result) + "\n\nPERHATIAN: ini HANYA SEBAGIAN — "
            "bukan patch Magisk penuh. Lanjutkan lewat aplikasi Magisk "
            "di HP (lihat still_needed)."

        self.run_in_thread("Patch Magisk via magiskboot (sebagian)", _do)

    # -- tab 4: Images ---------------------------------------------------
    def _build_images_tab(self) -> None:
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="Images")

        _, self.img_path = self._entry_row(tab, "File image / folder system")
        self._browse_buttons(tab, self.img_path, self.img_path)
        _, self.img_out = self._entry_row(tab, "Output")
        self._browse_buttons(tab, self.img_out)

        fs_row = ttk.Frame(tab)
        fs_row.pack(fill=tk.X, padx=8, pady=3)
        ttk.Label(fs_row, text="Filesystem tujuan", width=22, anchor=tk.W).pack(side=tk.LEFT)
        self.img_to_fs = tk.StringVar(value="ext4")
        ttk.Combobox(fs_row, textvariable=self.img_to_fs,
                     values=["ext4", "erofs", "f2fs"], width=10,
                     state="readonly").pack(side=tk.LEFT, padx=2)
        self.img_dry_run = tk.BooleanVar(value=False)
        ttk.Checkbutton(fs_row, text="Dry-run (hanya tampilkan perintah)",
                        variable=self.img_dry_run).pack(side=tk.LEFT, padx=6)

        btns = ttk.Frame(tab)
        btns.pack(fill=tk.X, padx=8, pady=6)
        ttk.Button(btns, text="Deteksi Jenis Image",
                   command=self._on_image_type).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Convert Filesystem",
                   command=self._on_convert_image).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Unpack Super (lpunpack)",
                   command=self._on_super_unpack).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Repack Semua Image",
                   command=self._on_repack_all).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Debloat (hapus APK)",
                   command=self._on_debloat).pack(side=tk.LEFT, padx=2)

        ttk.Label(
            tab,
            text="Super / ext4 / erofs / f2fs / payload / logo / kdz / ozip "
                 "butuh tool eksternal (lpunpack, lpmake, dsb). Kalau tool "
                 "belum terpasang, tombol akan memberi petunjuk install — "
                 "bukan pura-pura jalan. Debloat dan TAR jalan murni Python.",
            wraplength=820, justify=tk.LEFT,
        ).pack(fill=tk.X, padx=8, pady=6)

    def _on_image_type(self) -> None:
        path = self.img_path.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file image.")
            return
        self.run_in_thread("Deteksi image", lambda: f"{path}: {rom_mod.detect_file_type(path)}")

    def _on_convert_image(self) -> None:
        path, out = self.img_path.get(), self.img_out.get() or "out.img"
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file image / folder sistem.")
            return
        to_fs = self.img_to_fs.get()
        if self.img_dry_run.get():
            plan = images.convert_plan(path, "auto", to_fs, out)
            self.log("Rencana konversi (dry-run — tidak ada yang dijalankan):")
            for cmd in plan:
                self.log("  " + " ".join(cmd))
            self.set_status("Dry-run convert: selesai.")
            return
        self.run_in_thread(
            f"Convert filesystem ke {to_fs}",
            lambda: str(images.convert_image(path, "auto", to_fs, out)))

    def _on_super_unpack(self) -> None:
        path, out = self.img_path.get(), self.img_out.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file super.img.")
            return
        self.run_in_thread("Unpack super",
                           lambda: str(images.super_unpack(path, out or "super.unpacked")))

    def _on_repack_all(self) -> None:
        from .cli import repack_all

        path = self.img_path.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu folder kerja.")
            return
        self.run_in_thread("Repack semua image", lambda: str(repack_all(path)))

    def _on_debloat(self) -> None:
        # Tombol lama di tab Images: arahkan ke tab Debloat beneran
        # (daftar centang + perlindungan aplikasi kritis + backup),
        # dan bawa folder yang sedang dipilih sebagai root ROM.
        folder = self.img_path.get().strip()
        if folder:
            self.debloat_root.delete(0, tk.END)
            self.debloat_root.insert(0, folder)
        for index in range(self.notebook.index("end")):
            if self.notebook.tab(index, "text") == "Debloat":
                self.notebook.select(index)
                break
        self.log("Buka tab Debloat untuk memilih aplikasi yang dihapus.")

    # -- tab 4b: Debloat ----------------------------------------------------
    def _build_debloat_tab(self) -> None:
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="Debloat")

        _, self.debloat_root = self._entry_row(tab, "Root ROM / folder system")
        self._browse_buttons(tab, None, self.debloat_root)
        _, self.debloat_project = self._entry_row(tab, "Folder project (manifest)")
        self._browse_buttons(tab, None, self.debloat_project)

        btns = ttk.Frame(tab)
        btns.pack(fill=tk.X, padx=8, pady=6)
        ttk.Button(btns, text="Muat Daftar Aplikasi Sistem",
                   command=self._on_debloat_load).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Hapus yang Dipilih",
                   command=self._on_debloat_remove).pack(side=tk.LEFT, padx=2)

        ttk.Label(
            tab,
            text="Aplikasi KRITIS ditandai merah — menghapusnya hampir pasti "
                 "bikin ROM tidak bisa boot. Penghapusan kritis butuh "
                 "konfirmasi eksplisit. Setiap APK yang dihapus di-backup "
                 "dulu (lihat log).",
            wraplength=820, justify=tk.LEFT, foreground="red",
        ).pack(fill=tk.X, padx=8, pady=4)

        # Daftar checklist dengan scroll.
        list_frame = ttk.LabelFrame(tab, text="Aplikasi sistem (centang yang mau dihapus)")
        list_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)
        canvas = tk.Canvas(list_frame)
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=canvas.yview)
        self.debloat_inner = ttk.Frame(canvas)
        self.debloat_inner.bind(
            "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.create_window((0, 0), window=self.debloat_inner, anchor=tk.NW)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.debloat_vars: dict[str, tk.BooleanVar] = {}
        self.debloat_apps: list = []
        self.debloat_removed_var = tk.StringVar(value="Belum ada yang dihapus.")
        ttk.Label(tab, textvariable=self.debloat_removed_var,
                  wraplength=820, justify=tk.LEFT).pack(fill=tk.X, padx=8, pady=4)

    def _on_debloat_load(self) -> None:
        root = self.debloat_root.get().strip()
        if not root:
            messagebox.showwarning("Belum lengkap", "Pilih dulu root ROM / folder system.")
            return
        self.set_status("Memuat daftar APK sistem…")
        self._debloat_load_result: dict = {"done": False, "apps": None, "error": None}

        def load():
            try:
                self._debloat_load_result["apps"] = list_system_apps(root)
            except Exception as exc:  # noqa: BLE001 — tampilkan ke log
                self._debloat_load_result["error"] = str(exc)
            finally:
                self._debloat_load_result["done"] = True

        threading.Thread(target=load, daemon=True).start()
        self._poll_debloat_load()

    def _poll_debloat_load(self) -> None:
        result = getattr(self, "_debloat_load_result", None)
        if result is None or not result["done"]:
            self.after(200, self._poll_debloat_load)
            return
        if result["error"]:
            self.log(f"[ERR] Gagal memuat daftar APK: {result['error']}")
            self.set_status("Gagal memuat daftar APK.")
            return
        apps = result["apps"]
        self.debloat_apps = apps
        for widget in self.debloat_inner.winfo_children():
            widget.destroy()
        self.debloat_vars = {}
        for app in apps:
            var = tk.BooleanVar(value=False)
            self.debloat_vars[app.name] = var
            tag = ""
            if app.critical:
                tag = " [KRITIS — jangan hapus sembarangan]"
            elif app.caution:
                tag = " [hati-hati]"
            label = f"{app.name} ({app.size // 1024} KB) — {app.rel_path}{tag}"
            ttk.Checkbutton(self.debloat_inner, text=label, variable=var).pack(
                anchor=tk.W, padx=4
            )
        self.log(f"[OK] Ditemukan {len(apps)} APK sistem "
                 f"({sum(1 for a in apps if a.critical)} kritis).")
        self.set_status(f"{len(apps)} APK sistem dimuat.")

    def _on_debloat_remove(self) -> None:
        root = self.debloat_root.get().strip()
        selected = [name for name, var in self.debloat_vars.items() if var.get()]
        if not root:
            messagebox.showwarning("Belum lengkap", "Pilih dulu root ROM / folder system.")
            return
        if not selected:
            messagebox.showwarning("Belum dipilih", "Centang dulu aplikasi yang mau dihapus.")
            return
        critical = [a.name for a in self.debloat_apps
                    if a.name in selected and a.critical]
        if critical:
            if not messagebox.askyesno(
                "Konfirmasi aplikasi KRITIS",
                "Kamu memilih menghapus aplikasi KRITIS: "
                + ", ".join(critical)
                + ".\n\nMenghapusnya hampir pasti bikin ROM tidak bisa boot. "
                  "Lanjutkan?",
            ):
                return
        project = self.debloat_project.get().strip() or None

        def do_remove():
            report = remove_apps(root, selected, force_critical=bool(critical))
            if project:
                mark_debloated(
                    project,
                    [r["name"] for r in report.removed],
                    report.critical_removed,
                )
            return report.to_dict()

        self.run_in_thread("Debloat", do_remove)
        removed_names = ", ".join(selected)
        self.debloat_removed_var.set(f"Dihapus (lihat log): {removed_names}")

    # -- tab 5: APK -------------------------------------------------------
    def _build_apk_tab(self) -> None:
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="APK")

        _, self.apk_path = self._entry_row(tab, "File APK / folder decode")
        self._browse_buttons(tab, self.apk_path)
        _, self.apk_out = self._entry_row(tab, "Output")
        self._browse_buttons(tab, self.apk_out)

        btns = ttk.Frame(tab)
        btns.pack(fill=tk.X, padx=8, pady=6)
        ttk.Button(btns, text="Decode APK (apktool)",
                   command=self._on_apk_decode).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Build APK (apktool)",
                   command=self._on_apk_build).pack(side=tk.LEFT, padx=2)
        ttk.Button(btns, text="Decompile (jadx)",
                   command=self._on_jadx).pack(side=tk.LEFT, padx=2)

        ttk.Label(
            tab,
            text="APK butuh Java + apktool/jadx terpasang. Kalau belum ada, "
                 "tombol akan memberi petunjuk install (tab Tools).",
            wraplength=820, justify=tk.LEFT,
        ).pack(fill=tk.X, padx=8, pady=6)

    def _on_apk_decode(self) -> None:
        path, out = self.apk_path.get(), self.apk_out.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file APK.")
            return
        self.run_in_thread("Decode APK",
                           lambda: str(apktool_decode(path, out or (Path(path).stem + ".decoded"))))

    def _on_apk_build(self) -> None:
        path, out = self.apk_path.get(), self.apk_out.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu folder hasil decode.")
            return
        self.run_in_thread("Build APK",
                           lambda: str(apktool_build(path, out or "out.apk")))

    def _on_jadx(self) -> None:
        path, out = self.apk_path.get(), self.apk_out.get()
        if not path:
            messagebox.showwarning("Belum lengkap", "Pilih dulu file APK.")
            return
        self.run_in_thread("Jadx",
                           lambda: str(jadx_decompile(path, out or (Path(path).stem + ".jadx"))))

    # -- tab 6: Flash -----------------------------------------------------
    def _build_flash_tab(self) -> None:
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="Flash")

        _, self.flash_project = self._entry_row(tab, "Folder project (manifest)")
        self._browse_buttons(tab, None, self.flash_project)
        _, self.flash_device = self._entry_row(tab, "Perangkat")
        self.flash_device.set("HP target (generik)")
        _, self.flash_magisk = self._entry_row(tab, "Boot Magisk — OPSIONAL (kosong = tanpa root)")
        self._browse_buttons(tab, self.flash_magisk)
        ttk.Label(
            tab,
            text="Kalau diisi magisk_patched.img yang sudah terverifikasi, "
                 "perintah flash boot diganti image Magisk itu — HP jadi "
                 "ter-root. Kosongkan kalau tidak mau root.",
            wraplength=820, justify=tk.LEFT, foreground="red",
        ).pack(fill=tk.X, padx=8, pady=2)

        ttk.Button(tab, text="Tampilkan Rencana Flash + Checklist",
                   command=self._on_flash_plan).pack(anchor=tk.W, padx=8, pady=6)
        ttk.Label(
            tab,
            text="Tool ini TIDAK me-flash sendiri — ia mencetak perintah "
                 "fastboot yang harus kamu jalankan sendiri. Rencana flash "
                 "ditandai TIDAK AMAN kalau boot/vbmeta belum di-patch.",
            wraplength=820, justify=tk.LEFT,
        ).pack(fill=tk.X, padx=8, pady=6)

    def _on_flash_plan(self) -> None:
        project = self.flash_project.get().strip()
        manifest = load_manifest(project) if project else None
        magisk_boot = self.flash_magisk.get().strip()
        if not magisk_boot and manifest and manifest.magisk_patched.get("verified"):
            magisk_boot = manifest.magisk_patched.get("patched_boot", "")
        if magisk_boot and not self._magisk_confirm():
            return
        plan = build_flash_plan(
            {"vbmeta": "vbmeta.img", "boot": "boot.img", "super": "super.img"},
            device=self.flash_device.get() or "HP target (generik)",
            boot_patched=bool(manifest and manifest.boot_patched),
            vbmeta_patched=bool(manifest and manifest.vbmeta_patched),
            services_patched=bool(manifest and manifest.services_patched),
            magisk_boot=magisk_boot,
        )
        self.log("[Rencana flash]\n" + plan.text())
        if not plan.safe_to_flash:
            messagebox.showwarning("Tidak aman di-flash", plan.warnings[0] if plan.warnings else
                                   "Boot/vbmeta belum di-patch — risiko bootloop.")
        self.set_status("Rencana flash ditampilkan di log.")

    # -- tab 7: Tools -----------------------------------------------------
    def _build_tools_tab(self) -> None:
        tab = ttk.Frame(self.notebook)
        self.notebook.add(tab, text="Tools")

        ttk.Button(tab, text="Cek Semua Tool Eksternal",
                   command=self._on_check_tools).pack(anchor=tk.W, padx=8, pady=8)
        ttk.Label(
            tab,
            text="Engine inti Julia Kitchen jalan murni Python (tanpa tool "
                 "eksternal). Tool di bawah hanya dibutuhkan untuk: baksmali/"
                 "smali (patch services.jar langsung), apktool/jadx (APK), "
                 "magiskboot/lpunpack/lpmake (boot/super).",
            wraplength=820, justify=tk.LEFT,
        ).pack(fill=tk.X, padx=8, pady=6)

    def _on_check_tools(self) -> None:
        rows = check_tools()
        lines = []
        for row in rows:
            status = f"ADA di {row['path']}" if row["found"] else "BELUM TERPASANG"
            lines.append(f"- {row['name']}: {status} — {row['purpose']}")
            if not row["found"]:
                lines.append(f"    Windows: {row['windows_hint']}")
                lines.append(f"    Linux: {row['linux_hint']}")
        self.log("[Tools]\n" + "\n".join(lines))
        self.set_status("Cek tool selesai.")


def main() -> int:
    """Jalankan GUI. Kembalikan 0 kalau jendela ditutup normal."""
    app = KitchenApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
