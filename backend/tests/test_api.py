"""Integration tests for stateless compile, SyncTeX lookup, and zero-storage guarantees."""

from __future__ import annotations

import base64
import gzip
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.compiler import StatelessCompileResult
from app.config import Settings
from app.main import create_app
from app.schemas import CompileErrorItem

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
GIF_BYTES = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path / "unused_data",
        db_path=tmp_path / "unused_data" / "test.db",
        storage_root=tmp_path / "unused_data" / "storage",
        max_image_size_bytes=1024,
        compile_timeout_seconds=5,
        latexmk_bin="latexmk",
    )
    app = create_app(settings)
    return TestClient(app)


def test_stateless_compile_endpoint_and_zero_disk_persistence(
    client: TestClient, tmp_path: Path
) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    mock_result = StatelessCompileResult(
        success=True,
        status="success",
        summary="Compiled main.tex successfully in 42 ms.",
        errors=[],
        duration_ms=42,
        pdf_bytes=PDF_BYTES,
        synctex_bytes=b"sync-bytes",
        work_dir_hint="prism_compile_xyz",
    )

    with patch("app.routers.projects.compile_in_memory", return_value=mock_result):
        resp = client.post(
            "/api/compile",
            json={
                "main_file": "main.tex",
                "files": [
                    {"path": "main.tex", "content_base64": _b64(b"\\documentclass{article}\\begin{document}Hi\\end{document}")},
                    {"path": "figures/plot.png", "content_base64": _b64(PNG_BYTES)},
                ],
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["pdf_available"] is True
    assert base64.b64decode(body["pdf_base64"]) == PDF_BYTES
    assert base64.b64decode(body["synctex_base64"]) == b"sync-bytes"
    assert body["work_dir_hint"] == "prism_compile_xyz"
    # Zero DB or persistent storage files created on the server
    assert not (tmp_path / "unused_data").exists()


def test_stateless_compile_rejects_traversal_bad_images_and_oversize(
    client: TestClient,
) -> None:
    traversal = client.post(
        "/api/compile",
        json={
            "main_file": "main.tex",
            "files": [
                {"path": "../../evil.tex", "content_base64": _b64(b"nope")},
            ],
        },
    )
    assert traversal.status_code == 400

    disguised_png = client.post(
        "/api/compile",
        json={
            "main_file": "main.tex",
            "files": [
                {"path": "figures/fake.png", "content_base64": _b64(b"not a png")},
            ],
        },
    )
    assert disguised_png.status_code == 400

    disallowed_gif = client.post(
        "/api/compile",
        json={
            "main_file": "main.tex",
            "files": [
                {"path": "figures/anim.gif", "content_base64": _b64(GIF_BYTES)},
            ],
        },
    )
    assert disallowed_gif.status_code == 400

    oversized_png = client.post(
        "/api/compile",
        json={
            "main_file": "main.tex",
            "files": [
                {"path": "figures/big.png", "content_base64": _b64(PNG_BYTES + b"\x00" * 1100)},
            ],
        },
    )
    assert oversized_png.status_code == 400


def test_stateless_compile_error_response_shape(client: TestClient) -> None:
    mock_err = StatelessCompileResult(
        success=False,
        status="error",
        summary="Compilation failed with 1 error(s).",
        errors=[
            CompileErrorItem(
                file="main.tex",
                line=18,
                message="Undefined control sequence.",
            )
        ],
        duration_ms=15,
    )
    with patch("app.routers.projects.compile_in_memory", return_value=mock_err):
        resp = client.post(
            "/api/compile",
            json={
                "main_file": "main.tex",
                "files": [{"path": "main.tex", "content_base64": _b64(b"\\bad")}],
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is False
    assert body["pdf_available"] is False
    assert body["errors"] == [
        {"file": "main.tex", "line": 18, "message": "Undefined control sequence."}
    ]


def test_stateless_synctex_lookup_endpoint(client: TestClient) -> None:
    synctex_text = (
        "SyncTeX Version:1\n"
        "Input:1:C:\\temp\\work\\main.tex\n"
        "Output:pdf\n"
        "Magnification:1000\n"
        "Unit:1\n"
        "X Offset:0\n"
        "Y Offset:0\n"
        "Content:\n"
        "{1\n"
        "[1,36:4736287,45984661:27131904,41248374,0\n"
        "(1,16:8275231,12135301:23592960,773718,220265\n"
        "x1,16:13156352,12135301\n"
        ")\n"
        "(1,24:8275231,26312704:23592960,773718,220265\n"
        "x1,24:13156352,26312704\n"
        ")\n"
        "]\n"
        "}1\n"
    )
    synctex_b64 = _b64(gzip.compress(synctex_text.encode("utf-8")))

    hit = client.post(
        "/api/synctex",
        json={
            "synctex_base64": synctex_b64,
            "page": 1,
            "x": 200.0,
            "y": 400.0,
            "project_files": ["main.tex"],
            "main_file": "main.tex",
        },
    )
    assert hit.status_code == 200
    assert hit.json() == {"found": True, "file": "main.tex", "line": 24}

    hit_top = client.post(
        "/api/synctex",
        json={
            "synctex_base64": synctex_b64,
            "page": 1,
            "x": 200.0,
            "y": 184.5,
            "project_files": ["main.tex"],
            "main_file": "main.tex",
        },
    )
    assert hit_top.status_code == 200
    assert hit_top.json() == {"found": True, "file": "main.tex", "line": 16}
