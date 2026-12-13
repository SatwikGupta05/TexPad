"""Local object storage abstraction scoped per project."""

from __future__ import annotations

import re
import shutil
from pathlib import Path, PurePosixPath


RESERVED_PREFIX = ".compiled"
_DRIVE_PREFIX_RE = re.compile(r"^[a-zA-Z]:")


class InvalidStoragePathError(ValueError):
    """Raised when a relative path fails validation or attempts traversal."""


class LocalObjectStorage:
    """Stores project files in an isolated directory per project."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def normalize_relative_path(raw_path: str) -> str:
        """Validate and normalize a project-relative POSIX path."""
        if not raw_path or "\x00" in raw_path:
            raise InvalidStoragePathError("File path cannot be empty.")

        cleaned = raw_path.replace("\\", "/").strip()
        if cleaned.startswith("/") or _DRIVE_PREFIX_RE.match(cleaned):
            raise InvalidStoragePathError("Absolute paths are not allowed.")

        while cleaned.startswith("./"):
            cleaned = cleaned[2:]

        if not cleaned or cleaned.endswith("/"):
            raise InvalidStoragePathError("Invalid file path.")

        parts = PurePosixPath(cleaned).parts
        if any(part in ("", ".", "..") for part in parts):
            raise InvalidStoragePathError("Path traversal segments are not allowed.")

        if parts[0] == RESERVED_PREFIX:
            raise InvalidStoragePathError("Reserved path prefix.")

        return "/".join(parts)

    def project_dir(self, project_id: str) -> Path:
        """Return the resolved storage root for a single project."""
        if not project_id or "/" in project_id or "\\" in project_id or ".." in project_id:
            raise InvalidStoragePathError("Invalid project identifier.")
        target = (self.root / project_id).resolve()
        if not target.is_relative_to(self.root):
            raise InvalidStoragePathError("Invalid project directory.")
        return target

    def resolve_object_path(self, project_id: str, relative_path: str) -> Path:
        """Resolve a validated project file path inside the project's storage."""
        normalized = self.normalize_relative_path(relative_path)
        proj_root = self.project_dir(project_id)
        target = (proj_root / normalized).resolve()
        if not target.is_relative_to(proj_root):
            raise InvalidStoragePathError("Path escapes project directory.")
        return target

    def put_bytes(self, project_id: str, relative_path: str, data: bytes) -> int:
        """Write bytes to object storage and return byte length."""
        target = self.resolve_object_path(project_id, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return len(data)

    def get_bytes(self, project_id: str, relative_path: str) -> bytes:
        """Read bytes for a stored object."""
        target = self.resolve_object_path(project_id, relative_path)
        if not target.is_file():
            raise FileNotFoundError(relative_path)
        return target.read_bytes()

    def delete_object(self, project_id: str, relative_path: str) -> None:
        """Delete a stored object if it exists."""
        target = self.resolve_object_path(project_id, relative_path)
        if target.is_file():
            target.unlink()

    def rename_object(
        self, project_id: str, old_relative_path: str, new_relative_path: str
    ) -> None:
        """Move an object inside the same project's storage."""
        src = self.resolve_object_path(project_id, old_relative_path)
        if not src.is_file():
            raise FileNotFoundError(old_relative_path)
        dst = self.resolve_object_path(project_id, new_relative_path)
        if dst == src:
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))

    def delete_project(self, project_id: str) -> None:
        """Remove all stored objects for a project."""
        proj_root = self.project_dir(project_id)
        if proj_root.exists():
            shutil.rmtree(proj_root)

    def compiled_pdf_path(self, project_id: str) -> Path:
        """Return the internal path where the latest compiled PDF is persisted."""
        proj_root = self.project_dir(project_id)
        compiled_dir = proj_root / RESERVED_PREFIX
        compiled_dir.mkdir(parents=True, exist_ok=True)
        return compiled_dir / "output.pdf"

    def save_compiled_pdf(self, project_id: str, pdf_bytes: bytes) -> Path:
        """Persist the latest compiled PDF for a project."""
        pdf_path = self.compiled_pdf_path(project_id)
        pdf_path.write_bytes(pdf_bytes)
        return pdf_path

    def compiled_synctex_path(self, project_id: str) -> Path:
        """Return the internal path where the latest SyncTeX archive is persisted."""
        proj_root = self.project_dir(project_id)
        compiled_dir = proj_root / RESERVED_PREFIX
        compiled_dir.mkdir(parents=True, exist_ok=True)
        return compiled_dir / "output.synctex.gz"

    def save_compiled_synctex(self, project_id: str, synctex_bytes: bytes) -> Path:
        """Persist the latest SyncTeX archive for a project."""
        synctex_path = self.compiled_synctex_path(project_id)
        synctex_path.write_bytes(synctex_bytes)
        return synctex_path

    def copy_project_files_to_dir(
        self, project_id: str, destination: Path, allowed_paths: list[str]
    ) -> None:
        """Copy only the specified files belonging to this project into destination."""
        dest_root = destination.resolve()
        for rel_path in allowed_paths:
            src = self.resolve_object_path(project_id, rel_path)
            if not src.is_file():
                continue
            normalized = self.normalize_relative_path(rel_path)
            dst = (dest_root / normalized).resolve()
            if not dst.is_relative_to(dest_root):
                raise InvalidStoragePathError("Destination path escapes compile workspace.")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
