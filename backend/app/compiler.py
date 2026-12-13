"""Isolated per-project LaTeX compilation and structured error extraction."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from .schemas import CompileErrorItem, CompileResponse
from .storage import LocalObjectStorage

# Matches `-file-line-error` output like: ./main.tex:14: Undefined control sequence.
# and Tectonic stderr lines like: error: main.tex:14: Undefined control sequence
_FILE_LINE_ERR_RE = re.compile(
    r"^(?:error:\s*)?(?:\./)?([^\n:]+?\.(?:tex|bib|sty|cls)):(\d+):\s*(.+)$"
)
# Matches classic TeX `! Error message` and subsequent `l.14 ...`
_CLASSIC_BANG_RE = re.compile(r"^!\s+(.+)$")
_CLASSIC_LINE_RE = re.compile(r"^l\.(\d+)\b")

_MAX_PARSED_ERRORS = 25

_STANDARD_DOC_CLASS_RE = re.compile(
    r"(^|\r?\n)([ \t]*\\documentclass(?:\[[^\]]*\])?\{(?:article|report|book)\})"
)
_TEX_COMMENT_RE = re.compile(r"(?<!\\)%.*")
_CUSTOM_MARGIN_RE = re.compile(
    r"\\(?:(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\{[^}]*\b(?:geometry|fullpage|anysize|vmargin|typearea)\b[^}]*\}|"
    r"geometry\s*\{|PassOptionsToPackage\s*\{[^}]*\}\s*\{geometry\}|"
    r"(?:oddsidemargin|evensidemargin|textwidth|textheight|hoffset|voffset|topmargin)\b)"
)


def apply_default_margins(tex_source: str) -> str:
    """Inject modern 1-inch geometry margins for standard classes lacking custom layout settings.

    Injects on the same line as ``\\documentclass`` so line numbers remain identical for SyncTeX
    and compiler error reporting.
    """
    uncommented = "\n".join(_TEX_COMMENT_RE.sub("", line) for line in tex_source.splitlines())
    if _CUSTOM_MARGIN_RE.search(uncommented):
        return tex_source

    return _STANDARD_DOC_CLASS_RE.sub(
        r"\1\2\\usepackage[margin=1in]{geometry}",
        tex_source,
        count=1,
    )


@dataclass(frozen=True)
class StatelessCompileResult:
    success: bool
    status: Literal["success", "error", "timeout", "unavailable"]
    summary: str
    errors: list[CompileErrorItem]
    duration_ms: int
    pdf_bytes: bytes | None = None
    synctex_bytes: bytes | None = None
    work_dir_hint: str = ""


def _clean_error_message(message: str) -> str:
    msg = " ".join(message.strip().split())
    if msg.startswith("LaTeX Error:"):
        msg = msg[len("LaTeX Error:") :].strip()
    return msg


def parse_latex_errors(
    log_text: str, stderr_text: str, default_file: str = "main.tex"
) -> list[CompileErrorItem]:
    """Extract structured line-numbered errors without exposing raw compiler logs."""
    combined = "\n".join(part for part in (log_text, stderr_text) if part)
    lines = combined.splitlines()
    errors: list[CompileErrorItem] = []
    seen: set[tuple[str, int | None, str]] = set()

    def add_error(file_name: str, line_no: int | None, msg: str) -> None:
        cleaned = _clean_error_message(msg)
        if not cleaned:
            return
        norm_file = file_name.replace("\\", "/").lstrip("./") or default_file
        key = (norm_file, line_no, cleaned)
        if key not in seen and len(errors) < _MAX_PARSED_ERRORS:
            seen.add(key)
            errors.append(
                CompileErrorItem(file=norm_file, line=line_no, message=cleaned)
            )

    # Pass 1: `-file-line-error` style (`file.tex:12: message`)
    for raw_line in lines:
        match = _FILE_LINE_ERR_RE.match(raw_line.strip())
        if match:
            file_name, line_str, msg = match.groups()
            add_error(file_name, int(line_str), msg)

    # Pass 2: classic TeX `! ...` + `l.<n>` style (if not already captured)
    idx = 0
    while idx < len(lines) and len(errors) < _MAX_PARSED_ERRORS:
        bang_match = _CLASSIC_BANG_RE.match(lines[idx].strip())
        if bang_match:
            msg = bang_match.group(1)
            if "Emergency stop" in msg or "Fatal error occurred" in msg:
                idx += 1
                continue
            found_line: int | None = None
            for lookahead in range(idx + 1, min(idx + 12, len(lines))):
                line_match = _CLASSIC_LINE_RE.match(lines[lookahead].strip())
                if line_match:
                    found_line = int(line_match.group(1))
                    break
                if _CLASSIC_BANG_RE.match(lines[lookahead].strip()):
                    break
            # Avoid adding a duplicate without line if pass 1 already recorded same msg with a line
            already_has_msg = any(
                e.message == _clean_error_message(msg) and e.line is not None
                for e in errors
            )
            if not already_has_msg:
                add_error(default_file, found_line, msg)
        idx += 1

    return errors


def resolve_compiler_command(
    configured_bin: str, main_file: str
) -> tuple[str, list[str]] | None:
    """Resolve an available LaTeX compiler command (latexmk, tectonic, or pdflatex)."""

    def _find_bin(name: str) -> str | None:
        found = shutil.which(name)
        if found:
            return found
        if name == "tectonic":
            scoop_shim = Path.home() / "scoop" / "shims" / "tectonic.exe"
            if scoop_shim.is_file():
                return str(scoop_shim)
        return None

    def _build_cmd(kind: str, exe: str) -> tuple[str, list[str]]:
        if kind == "tectonic":
            return (
                "tectonic",
                [exe, "-X", "compile", main_file, "--keep-logs", "--synctex", "--untrusted"],
            )
        if kind == "pdflatex":
            return (
                "pdflatex",
                [
                    exe,
                    "-interaction=nonstopmode",
                    "-file-line-error",
                    "-synctex=1",
                    "-no-shell-escape",
                    main_file,
                ],
            )
        return (
            "latexmk",
            [
                exe,
                "-pdf",
                "-interaction=nonstopmode",
                "-file-line-error",
                "-synctex=1",
                "-no-shell-escape",
                main_file,
            ],
        )

    configured_lower = Path(configured_bin).stem.lower()
    if configured_exe := _find_bin(configured_bin):
        if "tectonic" in configured_lower:
            return _build_cmd("tectonic", configured_exe)
        if "pdflatex" in configured_lower:
            return _build_cmd("pdflatex", configured_exe)
        return _build_cmd("latexmk", configured_exe)

    # Auto-fallback when default 'latexmk' is not installed
    if configured_lower == "latexmk":
        for candidate in ("tectonic", "pdflatex"):
            if exe := _find_bin(candidate):
                return _build_cmd(candidate, exe)

    return None


def _compile_workdir(
    work_dir: Path,
    main_file: str,
    latexmk_bin: str,
    timeout_seconds: int,
    start: float,
) -> StatelessCompileResult:
    """Compile LaTeX inside an already-populated disposable temporary directory."""
    # Also make uploaded figures/<name> reachable by bare filename in the disposable
    # compile directory so pasted LaTeX using \includegraphics{name.png} works too.
    figures_dir = work_dir / "figures"
    if figures_dir.is_dir():
        for fig_file in figures_dir.iterdir():
            if fig_file.is_file():
                root_alias = work_dir / fig_file.name
                if not root_alias.exists():
                    shutil.copy2(fig_file, root_alias)

    main_path = work_dir / main_file
    if not main_path.is_file():
        duration_ms = int((time.monotonic() - start) * 1000)
        return StatelessCompileResult(
            success=False,
            status="error",
            summary=f"Main file '{main_file}' was not found in the project.",
            errors=[
                CompileErrorItem(
                    file=main_file,
                    line=None,
                    message=f"Main file '{main_file}' is missing.",
                )
            ],
            duration_ms=duration_ms,
        )

    # Apply modern 1-inch margins automatically during compilation when a standard
    # LaTeX class (article/report/book) does not already configure page geometry.
    try:
        original_tex = main_path.read_text(encoding="utf-8")
        updated_tex = apply_default_margins(original_tex)
        if updated_tex != original_tex:
            main_path.write_text(updated_tex, encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        pass

    resolved = resolve_compiler_command(latexmk_bin, main_file)
    if resolved is None:
        duration_ms = int((time.monotonic() - start) * 1000)
        return StatelessCompileResult(
            success=False,
            status="unavailable",
            summary=(
                f"No LaTeX compiler ('{latexmk_bin}', 'tectonic', or 'pdflatex') "
                "was found on this system."
            ),
            errors=[
                CompileErrorItem(
                    file=main_file,
                    line=None,
                    message=(
                        f"LaTeX compiler '{latexmk_bin}' (or 'tectonic' / 'pdflatex') "
                        "is not installed or not on PATH."
                    ),
                )
            ],
            duration_ms=duration_ms,
        )

    compiler_name, cmd = resolved

    try:
        proc = subprocess.run(
            cmd,
            cwd=work_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
    except FileNotFoundError:
        duration_ms = int((time.monotonic() - start) * 1000)
        return StatelessCompileResult(
            success=False,
            status="unavailable",
            summary=(
                f"Compiler '{compiler_name}' was not found on this system. "
                "Install Tectonic, TeX Live, or MiKTeX to enable PDF compilation."
            ),
            errors=[
                CompileErrorItem(
                    file=main_file,
                    line=None,
                    message=f"LaTeX compiler '{compiler_name}' is not installed or not on PATH.",
                )
            ],
            duration_ms=duration_ms,
        )
    except subprocess.TimeoutExpired:
        duration_ms = int((time.monotonic() - start) * 1000)
        return StatelessCompileResult(
            success=False,
            status="timeout",
            summary=f"Compilation timed out after {timeout_seconds}s.",
            errors=[
                CompileErrorItem(
                    file=main_file,
                    line=None,
                    message=(
                        f"Compile exceeded {timeout_seconds}s limit "
                        "(possible infinite loop or very large document)."
                    ),
                )
            ],
            duration_ms=duration_ms,
        )

    duration_ms = int((time.monotonic() - start) * 1000)
    stem = PurePosixPath(main_file).stem
    output_pdf = work_dir / f"{stem}.pdf"
    log_file = work_dir / f"{stem}.log"
    log_text = (
        log_file.read_text(encoding="utf-8", errors="replace")
        if log_file.is_file()
        else ""
    )

    if proc.returncode == 0 and output_pdf.is_file():
        synctex_file = work_dir / f"{stem}.synctex.gz"
        return StatelessCompileResult(
            success=True,
            status="success",
            summary=f"Compiled {main_file} successfully in {duration_ms} ms.",
            errors=[],
            duration_ms=duration_ms,
            pdf_bytes=output_pdf.read_bytes(),
            synctex_bytes=synctex_file.read_bytes() if synctex_file.is_file() else None,
            work_dir_hint=work_dir.name,
        )

    parsed_errors = parse_latex_errors(
        log_text=log_text,
        stderr_text=proc.stderr or "",
        default_file=main_file,
    )
    if not parsed_errors:
        parsed_errors = [
            CompileErrorItem(
                file=main_file,
                line=None,
                message="LaTeX compilation failed. Check syntax and missing packages.",
            )
        ]

    return StatelessCompileResult(
        success=False,
        status="error",
        summary=f"Compilation failed with {len(parsed_errors)} error(s).",
        errors=parsed_errors,
        duration_ms=duration_ms,
    )


def compile_in_memory(
    main_file: str,
    files: dict[str, bytes],
    latexmk_bin: str,
    timeout_seconds: int,
) -> StatelessCompileResult:
    """Compile an in-memory map of project files in a disposable directory with zero persistence."""
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="prism_compile_") as tmp_dir_str:
        work_dir = Path(tmp_dir_str).resolve()
        for rel_path, data in files.items():
            norm = LocalObjectStorage.normalize_relative_path(rel_path)
            target = (work_dir / norm).resolve()
            if not target.is_relative_to(work_dir):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        return _compile_workdir(
            work_dir=work_dir,
            main_file=main_file,
            latexmk_bin=latexmk_bin,
            timeout_seconds=timeout_seconds,
            start=start,
        )


def compile_project(
    project_id: str,
    main_file: str,
    project_file_paths: list[str],
    storage: LocalObjectStorage,
    latexmk_bin: str,
    timeout_seconds: int,
) -> CompileResponse:
    """Copy only the current project's files to a temp directory and compile to PDF."""
    start = time.monotonic()
    pdf_dest = storage.compiled_pdf_path(project_id)

    with tempfile.TemporaryDirectory(prefix="prism_compile_") as tmp_dir_str:
        work_dir = Path(tmp_dir_str)
        storage.copy_project_files_to_dir(project_id, work_dir, project_file_paths)
        result = _compile_workdir(
            work_dir=work_dir,
            main_file=main_file,
            latexmk_bin=latexmk_bin,
            timeout_seconds=timeout_seconds,
            start=start,
        )
        if result.success and result.pdf_bytes is not None:
            storage.save_compiled_pdf(project_id, result.pdf_bytes)
            if result.synctex_bytes is not None:
                storage.save_compiled_synctex(project_id, result.synctex_bytes)

        return CompileResponse(
            success=result.success,
            status=result.status,
            summary=result.summary,
            errors=result.errors,
            duration_ms=result.duration_ms,
            pdf_available=True if (result.success and result.pdf_bytes is not None) else pdf_dest.is_file(),
        )
