"""Isolated per-project LaTeX compilation and structured error extraction."""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
from pathlib import Path, PurePosixPath

from .schemas import CompileErrorItem, CompileResponse
from .storage import LocalObjectStorage

# Matches `-file-line-error` output like: ./main.tex:14: Undefined control sequence.
_FILE_LINE_ERR_RE = re.compile(
    r"^(?:\./)?([^\n:]+?\.(?:tex|bib|sty|cls)):(\d+):\s*(.+)$"
)
# Matches classic TeX `! Error message` and subsequent `l.14 ...`
_CLASSIC_BANG_RE = re.compile(r"^!\s+(.+)$")
_CLASSIC_LINE_RE = re.compile(r"^l\.(\d+)\b")

_MAX_PARSED_ERRORS = 25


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


def compile_project(
    project_id: str,
    main_file: str,
    project_file_paths: list[str],
    storage: LocalObjectStorage,
    latexmk_bin: str,
    timeout_seconds: int,
) -> CompileResponse:
    """Copy only the current project's files to a temp directory and run latexmk."""
    start = time.monotonic()
    pdf_dest = storage.compiled_pdf_path(project_id)

    with tempfile.TemporaryDirectory(prefix="prism_compile_") as tmp_dir_str:
        work_dir = Path(tmp_dir_str)
        storage.copy_project_files_to_dir(project_id, work_dir, project_file_paths)

        main_path = work_dir / main_file
        if not main_path.is_file():
            duration_ms = int((time.monotonic() - start) * 1000)
            return CompileResponse(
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
                pdf_available=pdf_dest.is_file(),
            )

        cmd = [
            latexmk_bin,
            "-pdf",
            "-interaction=nonstopmode",
            "-file-line-error",
            "-no-shell-escape",
            main_file,
        ]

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
            return CompileResponse(
                success=False,
                status="unavailable",
                summary=(
                    f"Compiler '{latexmk_bin}' was not found on this system. "
                    "Install TeX Live or MiKTeX (with latexmk) to enable PDF compilation."
                ),
                errors=[
                    CompileErrorItem(
                        file=main_file,
                        line=None,
                        message=f"LaTeX compiler '{latexmk_bin}' is not installed or not on PATH.",
                    )
                ],
                duration_ms=duration_ms,
                pdf_available=pdf_dest.is_file(),
            )
        except subprocess.TimeoutExpired:
            duration_ms = int((time.monotonic() - start) * 1000)
            return CompileResponse(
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
                pdf_available=pdf_dest.is_file(),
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
            storage.save_compiled_pdf(project_id, output_pdf.read_bytes())
            return CompileResponse(
                success=True,
                status="success",
                summary=f"Compiled {main_file} successfully in {duration_ms} ms.",
                errors=[],
                duration_ms=duration_ms,
                pdf_available=True,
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

        return CompileResponse(
            success=False,
            status="error",
            summary=f"Compilation failed with {len(parsed_errors)} error(s).",
            errors=parsed_errors,
            duration_ms=duration_ms,
            pdf_available=pdf_dest.is_file(),
        )
