"""Unit tests for LaTeX log parsing and isolated compile execution."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.compiler import apply_default_margins, compile_project, parse_latex_errors
from app.storage import LocalObjectStorage


def test_parse_file_line_errors_and_deduplicate() -> None:
    log = """
This is pdfTeX, Version 3.141592653
./main.tex:14: Undefined control sequence.
l.14 \\badcommand

./sections/intro.tex:7: LaTeX Error: Environment foo undefined.
./main.tex:14: Undefined control sequence.
"""
    errors = parse_latex_errors(log, "", default_file="main.tex")
    assert len(errors) == 2
    assert errors[0].file == "main.tex"
    assert errors[0].line == 14
    assert errors[0].message == "Undefined control sequence."
    assert errors[1].file == "sections/intro.tex"
    assert errors[1].line == 7
    assert errors[1].message == "Environment foo undefined."


def test_parse_classic_bang_errors() -> None:
    log = """
! Missing $ inserted.
<inserted text>
                $
l.22 x_1 + y_2
"""
    errors = parse_latex_errors(log, "", default_file="main.tex")
    assert len(errors) == 1
    assert errors[0].file == "main.tex"
    assert errors[0].line == 22
    assert errors[0].message == "Missing $ inserted."


def test_parse_tectonic_stderr_errors() -> None:
    stderr = "error: bad.tex:3: Undefined control sequence\n"
    errors = parse_latex_errors("", stderr, default_file="bad.tex")
    assert len(errors) == 1
    assert errors[0].file == "bad.tex"
    assert errors[0].line == 3
    assert errors[0].message == "Undefined control sequence"


def test_compile_copies_only_current_project_files(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path / "storage")
    storage.put_bytes("proj_a", "main.tex", b"\\documentclass{article}\\begin{document}A\\end{document}")
    storage.put_bytes("proj_a", "figures/plot.png", b"\x89PNG\r\n\x1a\n")
    storage.put_bytes("proj_b", "secret.tex", b"TOP_SECRET_OTHER_PROJECT")

    observed_files: list[str] = []

    def fake_run(cmd, cwd, capture_output, text, encoding, errors, timeout):
        work_dir = Path(cwd)
        observed_files.extend(
            sorted(
                p.relative_to(work_dir).as_posix()
                for p in work_dir.rglob("*")
                if p.is_file()
            )
        )
        (work_dir / "main.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        return MagicMock(returncode=0, stdout="", stderr="")

    with (
        patch("app.compiler.resolve_compiler_command", return_value=("latexmk", ["latexmk", "main.tex"])),
        patch("app.compiler.subprocess.run", side_effect=fake_run),
    ):
        result = compile_project(
            project_id="proj_a",
            main_file="main.tex",
            project_file_paths=["main.tex", "figures/plot.png"],
            storage=storage,
            latexmk_bin="latexmk",
            timeout_seconds=10,
        )

    assert result.success is True
    assert observed_files == ["figures/plot.png", "main.tex", "plot.png"]
    assert storage.compiled_pdf_path("proj_a").is_file()


def test_compile_timeout_returns_clean_status(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path / "storage")
    storage.put_bytes("proj_loop", "main.tex", b"\\def\\a{\\a}\\a")

    with (
        patch("app.compiler.resolve_compiler_command", return_value=("latexmk", ["latexmk", "main.tex"])),
        patch(
            "app.compiler.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="latexmk", timeout=5),
        ),
    ):
        result = compile_project(
            project_id="proj_loop",
            main_file="main.tex",
            project_file_paths=["main.tex"],
            storage=storage,
            latexmk_bin="latexmk",
            timeout_seconds=5,
        )

    assert result.success is False
    assert result.status == "timeout"
    assert "timed out" in result.summary.lower()


def test_compile_missing_binary_returns_unavailable(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path / "storage")
    storage.put_bytes("proj_missing", "main.tex", b"\\documentclass{article}")

    with patch("app.compiler.resolve_compiler_command", return_value=None):
        result = compile_project(
            project_id="proj_missing",
            main_file="main.tex",
            project_file_paths=["main.tex"],
            storage=storage,
            latexmk_bin="latexmk",
            timeout_seconds=5,
        )

    assert result.success is False
    assert result.status == "unavailable"


def test_apply_default_margins_for_standard_classes() -> None:
    src = "\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\nHi\n\\end{document}\n"
    out = apply_default_margins(src)
    assert out.startswith("\\documentclass{article}\\usepackage[margin=1in]{geometry}\n")
    assert len(out.splitlines()) == len(src.splitlines())

    # Commented-out geometry should still receive default margins
    commented = "\\documentclass[11pt]{report}\n% \\usepackage{geometry}\n\\begin{document}\n\\end{document}"
    out_commented = apply_default_margins(commented)
    assert "\\documentclass[11pt]{report}\\usepackage[margin=1in]{geometry}\n" in out_commented

    # Existing geometry or custom margin commands must be preserved untouched
    with_geom = "\\documentclass{article}\n\\usepackage[margin=0.5in]{geometry}\n\\begin{document}\n\\end{document}"
    assert apply_default_margins(with_geom) == with_geom

    with_textwidth = "\\documentclass{article}\n\\setlength{\\textwidth}{6.5in}\n\\begin{document}\n\\end{document}"
    assert apply_default_margins(with_textwidth) == with_textwidth

    # Non-standard classes such as IEEEtran must be preserved untouched
    ieee = "\\documentclass[conference]{IEEEtran}\n\\begin{document}\n\\end{document}"
    assert apply_default_margins(ieee) == ieee
