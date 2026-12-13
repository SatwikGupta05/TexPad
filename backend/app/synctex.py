"""Lightweight SyncTeX parser for mapping PDF page coordinates to LaTeX file & line."""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


# 1 PDF point = (72.27 / 72) TeX pt; 1 TeX pt = 65536 sp
_SP_PER_PDF_PT = 65536.0 * (72.27 / 72.0)

_INPUT_RE = re.compile(r"^Input:(\d+):(.*)$")
_MAG_RE = re.compile(r"^Magnification:(\d+)$")
_UNIT_RE = re.compile(r"^Unit:(\d+)$")
_OFFSET_X_RE = re.compile(r"^X Offset:(-?\d+)$")
_OFFSET_Y_RE = re.compile(r"^Y Offset:(-?\d+)$")
_PAGE_START_RE = re.compile(r"^\{(\d+)$")

# Matches leaf & box records:
# e.g. x1,16:20016136,12135301  or  (1,16:8275231,12135301:23592960,773718,220265
_NODE_RE = re.compile(
    r"^([(\[hvxkg$r])(\d+),(\d+):(-?\d+),(-?\d+)(?::(-?\d+),(-?\d+),(-?\d+))?"
)


@dataclass(frozen=True)
class SyncTexLocation:
    file: str
    line: int


def _normalize_input_path(raw_path: str, work_dir_name: str, default_file: str) -> str:
    cleaned = raw_path.replace("\\", "/").strip()
    if not cleaned:
        return ""
    if work_dir_name and f"/{work_dir_name}/" in cleaned:
        rel = cleaned.split(f"/{work_dir_name}/", 1)[1]
    elif "/" in cleaned:
        rel = cleaned.rsplit("/", 1)[-1]
    else:
        rel = cleaned
    rel = rel.lstrip("./")
    if rel.endswith((".tex", ".bib", ".cls", ".sty")):
        return rel
    return default_file if rel == PurePosixPath(default_file).name else rel


def lookup_synctex_location(
    synctex_gz_path: Path,
    page: int,
    x_pt: float,
    y_pt: float,
    project_files: set[str],
    default_file: str = "main.tex",
    work_dir_hint: str = "",
) -> SyncTexLocation | None:
    """Resolve a (page, x_pt, y_pt) click in top-down PDF points from a .synctex.gz file."""
    if not synctex_gz_path.is_file() or page < 1:
        return None
    try:
        raw_bytes = synctex_gz_path.read_bytes()
    except OSError:
        return None
    return lookup_synctex_location_bytes(
        raw_bytes=raw_bytes,
        page=page,
        x_pt=x_pt,
        y_pt=y_pt,
        project_files=project_files,
        default_file=default_file,
        work_dir_hint=work_dir_hint,
    )


def lookup_synctex_location_bytes(
    raw_bytes: bytes,
    page: int,
    x_pt: float,
    y_pt: float,
    project_files: set[str],
    default_file: str = "main.tex",
    work_dir_hint: str = "",
) -> SyncTexLocation | None:
    """Resolve a (page, x_pt, y_pt) click in top-down PDF points from raw .synctex.gz bytes."""
    if not raw_bytes or page < 1:
        return None

    try:
        text = gzip.decompress(raw_bytes).decode("utf-8", errors="replace")
    except Exception:
        return None

    inputs: dict[int, str] = {}
    mag = 1000.0
    unit = 1.0
    x_offset = 0.0
    y_offset = 0.0

    current_page: int | None = None
    in_target_page = False

    best_score: float | None = None
    best_loc: SyncTexLocation | None = None

    for raw_line in text.splitlines():
        if not in_target_page:
            if m := _INPUT_RE.match(raw_line):
                idx = int(m.group(1))
                norm = _normalize_input_path(m.group(2), work_dir_hint, default_file)
                if norm:
                    # Match against known project files if possible
                    if norm not in project_files:
                        # Check suffix match (e.g. sections/intro.tex)
                        for pf in project_files:
                            if norm.endswith(f"/{pf}") or pf == PurePosixPath(norm).name:
                                norm = pf
                                break
                    inputs[idx] = norm
                continue
            if m := _MAG_RE.match(raw_line):
                mag = max(1.0, float(m.group(1)))
                continue
            if m := _UNIT_RE.match(raw_line):
                unit = max(1.0, float(m.group(1)))
                continue
            if m := _OFFSET_X_RE.match(raw_line):
                x_offset = float(m.group(1))
                continue
            if m := _OFFSET_Y_RE.match(raw_line):
                y_offset = float(m.group(1))
                continue
            if m := _PAGE_START_RE.match(raw_line):
                current_page = int(m.group(1))
                if current_page == page:
                    in_target_page = True
                continue
        else:
            if raw_line == f"}}{page}" or raw_line.startswith("}") and raw_line[1:].strip() == str(page):
                break
            if raw_line.startswith("{"):
                # Entered next page unexpectedly
                break

            m = _NODE_RE.match(raw_line)
            if not m:
                continue

            kind, file_id_str, line_str, x_str, y_str, w_str, h_str, d_str = m.groups()
            file_id = int(file_id_str)
            line_no = int(line_str)
            if line_no <= 0 or file_id not in inputs:
                continue

            file_path = inputs[file_id]
            if project_files and file_path not in project_files:
                continue

            scale = (mag / 1000.0) * unit / _SP_PER_PDF_PT
            nx = (float(x_str) + x_offset) * scale
            ny = (float(y_str) + y_offset) * scale

            # Leaf nodes (x, g, $, k) represent exact text/math positions on lines;
            # hboxes '(' with reasonable line height also match lines well;
            # giant wrapper vboxes '[' cover the whole page so penalize them slightly.
            if w_str is not None and h_str is not None and d_str is not None:
                nw = max(0.0, float(w_str) * scale)
                nh = max(0.0, float(h_str) * scale)
                nd = max(0.0, float(d_str) * scale)
                # Horizontal distance to [nx, nx + nw]
                dx = 0.0 if nx <= x_pt <= nx + nw else min(abs(x_pt - nx), abs(x_pt - (nx + nw)))
                # Vertical distance to [ny - nh, ny + nd]
                top_y = ny - nh
                bot_y = ny + nd
                dy = 0.0 if top_y <= y_pt <= bot_y else min(abs(y_pt - top_y), abs(y_pt - bot_y))
                # Penalize huge container boxes (> 80pt tall) so inner line nodes win
                area_penalty = 50.0 if (nh + nd) > 80.0 else 0.0
                kind_penalty = 25.0 if kind == "[" else 2.0
                score = dy * 4.0 + dx + area_penalty + kind_penalty
            else:
                dx = abs(x_pt - nx)
                dy = abs(y_pt - ny)
                # Point node: prefer exact vertical proximity
                score = dy * 4.0 + dx

            if best_score is None or score < best_score:
                best_score = score
                best_loc = SyncTexLocation(file=file_path, line=line_no)

    return best_loc
