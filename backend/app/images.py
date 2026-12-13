"""Image upload validation, magic-byte inspection, and filename sanitization."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath


ALLOWED_FORMATS = {
    "png": ("image/png", {".png"}),
    "jpg": ("image/jpeg", {".jpg", ".jpeg"}),
    "pdf": ("application/pdf", {".pdf"}),
}

_SANITIZE_RE = re.compile(r"[^A-Za-z0-9_-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")


class ImageValidationError(ValueError):
    """Raised when an uploaded image fails size, type, or content checks."""


@dataclass(frozen=True)
class ValidatedImage:
    sanitized_filename: str
    relative_path: str
    kind: str
    content_type: str
    data: bytes


def detect_magic_format(data: bytes) -> str | None:
    """Detect PNG, JPG, or PDF strictly from leading magic bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"%PDF-"):
        return "pdf"
    return None


def sanitize_figure_filename(original_name: str, canonical_ext: str) -> str:
    """Sanitize a filename to remove spaces and special characters."""
    leaf = original_name.replace("\\", "/").split("/")[-1].strip()
    pure = PurePosixPath(leaf)
    raw_stem = pure.stem if pure.suffix else leaf
    cleaned = _SANITIZE_RE.sub("_", raw_stem)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned).strip("_-")
    if not cleaned:
        cleaned = "figure"
    # Keep filenames reasonably bounded
    cleaned = cleaned[:80]
    ext = canonical_ext if canonical_ext.startswith(".") else f".{canonical_ext}"
    return f"{cleaned}{ext.lower()}"


def build_renamed_figure_path(current_path: str, new_name: str) -> str:
    """Sanitize a new figure name while preserving the file's original format extension."""
    current_ext = PurePosixPath(current_path).suffix.lower()
    if not current_ext:
        raise ImageValidationError("Current figure has no file extension.")

    leaf = new_name.replace("\\", "/").split("/")[-1].strip()
    if not leaf:
        raise ImageValidationError("New image name cannot be blank.")

    # Only strip the suffix if the user typed an accepted image/PDF extension;
    # otherwise preserve dots inside the stem (e.g. "fig.1.2" -> "fig_1_2.png").
    candidate_suffix = PurePosixPath(leaf).suffix.lower()
    known_exts = {".png", ".jpg", ".jpeg", ".pdf"}
    stem_input = PurePosixPath(leaf).stem if candidate_suffix in known_exts else leaf
    cleaned = _SANITIZE_RE.sub("_", stem_input)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned).strip("_-")
    if not cleaned:
        raise ImageValidationError("New image name must contain letters or digits.")
    cleaned = cleaned[:80]
    return f"figures/{cleaned}{current_ext}"


def build_figure_snippet(relative_path: str) -> str:
    """Return a ready-to-insert LaTeX figure block for the given project path."""
    stem = PurePosixPath(relative_path).stem
    caption_text = stem.replace("_", " ").replace("-", " ").strip() or "Figure caption"
    label_slug = _SANITIZE_RE.sub("-", stem.lower()).strip("-") or "figure"
    return (
        "\\begin{figure}[htbp]\n"
        "    \\centering\n"
        f"    \\includegraphics[width=0.8\\linewidth]{{{relative_path}}}\n"
        f"    \\caption{{{caption_text}}}\n"
        f"    \\label{{fig:{label_slug}}}\n"
        "\\end{figure}"
    )


def validate_image_upload(
    filename: str,
    declared_content_type: str | None,
    data: bytes,
    max_size_bytes: int,
    existing_paths: set[str] | None = None,
) -> ValidatedImage:
    """Validate upload size, magic bytes, declared MIME type, and sanitize path."""
    if not data:
        raise ImageValidationError("Uploaded file is empty.")

    if len(data) > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        raise ImageValidationError(
            f"File exceeds the maximum upload size of {max_mb:.1f} MB."
        )

    detected = detect_magic_format(data)
    if detected is None:
        raise ImageValidationError(
            "Unsupported file contents. Only PNG, JPG, and PDF files are accepted."
        )

    expected_mime, valid_exts = ALLOWED_FORMATS[detected]

    # Check declared MIME type if client supplied a non-generic one
    if declared_content_type:
        normalized_mime = declared_content_type.split(";")[0].strip().lower()
        generic_mimes = {"", "application/octet-stream", "binary/octet-stream"}
        allowed_for_jpg = {"image/jpeg", "image/jpg", "image/pjpeg"}
        if normalized_mime not in generic_mimes:
            if detected == "jpg" and normalized_mime not in allowed_for_jpg:
                raise ImageValidationError(
                    f"Content-Type '{normalized_mime}' does not match JPEG file contents."
                )
            elif detected != "jpg" and normalized_mime != expected_mime:
                raise ImageValidationError(
                    f"Content-Type '{normalized_mime}' does not match {detected.upper()} file contents."
                )

    # Check extension consistency if an extension was provided
    leaf = filename.replace("\\", "/").split("/")[-1].strip()
    ext = PurePosixPath(leaf).suffix.lower()
    if ext and ext not in valid_exts:
        raise ImageValidationError(
            f"File extension '{ext}' does not match detected {detected.upper()} contents. "
            "Accepted formats are PNG, JPG, and PDF."
        )

    canonical_ext = ext if ext in valid_exts else f".{detected}"
    sanitized_name = sanitize_figure_filename(leaf, canonical_ext)

    existing = existing_paths or set()
    candidate_path = f"figures/{sanitized_name}"
    if candidate_path in existing:
        stem = PurePosixPath(sanitized_name).stem
        suffix = PurePosixPath(sanitized_name).suffix
        counter = 1
        while f"figures/{stem}_{counter}{suffix}" in existing:
            counter += 1
        sanitized_name = f"{stem}_{counter}{suffix}"
        candidate_path = f"figures/{sanitized_name}"

    kind = "pdf" if detected == "pdf" else "image"
    return ValidatedImage(
        sanitized_filename=sanitized_name,
        relative_path=candidate_path,
        kind=kind,
        content_type=expected_mime,
        data=data,
    )
