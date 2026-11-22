"""Manajemen project kitchen (mirip MIO-KITCHEN: multiple project support).

Satu project = satu folder kerja berisi satu ROM yang sedang dioprek.
Project disimpan di bawah satu folder dasar (default
``~/julia-kitchen-projects``; bisa diubah lewat CLI/GUI).
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Project:
    name: str
    path: Path

    def to_dict(self) -> dict:
        return {"name": self.name, "path": str(self.path)}


class ProjectStore:
    """Kelola folder-folder project di satu folder dasar."""

    def __init__(self, base_dir: str | Path | None = None):
        if base_dir is None:
            base_dir = Path.home() / "julia-kitchen-projects"
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def create(self, name: str) -> Project:
        """Buat project baru. Nama hanya boleh huruf/angka/dash/underscore."""
        clean = name.strip().replace(" ", "_")
        if not clean or any(c in clean for c in "/\\:"):
            raise ValueError(f"Nama project tidak valid: {name!r}")
        path = self.base_dir / clean
        if path.exists():
            raise ValueError(f"Project sudah ada: {clean}")
        path.mkdir(parents=True)
        (path / "README.txt").write_text(
            f"Project Julia Kitchen: {clean}\n"
            "Taruh file ROM (zip) atau folder hasil unpack di sini.\n",
            encoding="utf-8",
        )
        return Project(name=clean, path=path)

    def list(self) -> list[Project]:
        return [
            Project(name=p.name, path=p)
            for p in sorted(self.base_dir.iterdir())
            if p.is_dir()
        ]

    def get(self, name: str) -> Project:
        path = self.base_dir / name
        if not path.is_dir():
            raise ValueError(f"Project tidak ditemukan: {name}")
        return Project(name=name, path=path)

    def delete(self, name: str) -> None:
        """Hapus satu project beserta isinya (tidak bisa dibatalkan)."""
        project = self.get(name)
        shutil.rmtree(project.path)

    def delete_partition(self, project_name: str, partition: str) -> Path:
        """Hapus satu partisi (file/folder) di dalam project. Kembalikan path-nya."""
        project = self.get(project_name)
        target = project.path / partition
        if not target.exists():
            raise ValueError(
                f"Partisi tidak ditemukan di project {project_name}: {partition}"
            )
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return target
