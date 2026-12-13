"""Integration tests for project, file, image, and compile REST endpoints."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import CompileErrorItem, CompileResponse

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
JPG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
GIF_BYTES = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "test.db",
        storage_root=tmp_path / "storage",
        max_image_size_bytes=1024,
        compile_timeout_seconds=5,
        latexmk_bin="latexmk",
    )
    app = create_app(settings)
    return TestClient(app)


def test_create_project_with_default_template(client: TestClient) -> None:
    resp = client.post("/api/projects", json={"name": "Quantum Paper"})
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Quantum Paper"
    assert data["main_file"] == "main.tex"
    assert any(f["path"] == "main.tex" for f in data["files"])

    content_resp = client.get(
        f"/api/projects/{data['id']}/files/content", params={"path": "main.tex"}
    )
    assert content_resp.status_code == 200
    tex = content_resp.json()["content"]
    assert "\\documentclass[11pt]{article}" in tex
    assert "\\usepackage[margin=1in]{geometry}" in tex
    assert "\\title{Quantum Paper}" in tex
    assert "\\begin{thebibliography}" in tex
    assert "\\section{Introduction}" in tex


def test_path_traversal_blocked(client: TestClient) -> None:
    proj = client.post("/api/projects", json={"name": "Safe"}).json()
    pid = proj["id"]

    read_resp = client.get(
        f"/api/projects/{pid}/files/content", params={"path": "../secret.txt"}
    )
    assert read_resp.status_code == 400

    write_resp = client.put(
        f"/api/projects/{pid}/files/content",
        json={"path": "../../evil.tex", "content": "nope"},
    )
    assert write_resp.status_code == 400


def test_image_upload_sanitising_validation_and_deletion(client: TestClient) -> None:
    pid = client.post("/api/projects", json={"name": "Figures"}).json()["id"]

    # Valid PNG with spaces and special chars in name
    up_png = client.post(
        f"/api/projects/{pid}/images",
        files={"file": ("My Plot (v2)!.png", PNG_BYTES, "image/png")},
    )
    assert up_png.status_code == 201
    png_payload = up_png.json()
    assert png_payload["file"]["path"] == "figures/My_Plot_v2.png"
    assert "\\begin{figure}" in png_payload["figure_snippet"]
    assert "figures/My_Plot_v2.png" in png_payload["figure_snippet"]

    # Valid JPG and PDF
    assert (
        client.post(
            f"/api/projects/{pid}/images",
            files={"file": ("photo.jpg", JPG_BYTES, "image/jpeg")},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/projects/{pid}/images",
            files={"file": ("diagram.pdf", PDF_BYTES, "application/pdf")},
        ).status_code
        == 201
    )

    # Disguised text file with .png extension rejected by magic-byte check
    fake_png = client.post(
        f"/api/projects/{pid}/images",
        files={"file": ("fake.png", b"not actually a png", "image/png")},
    )
    assert fake_png.status_code == 400

    # Unsupported GIF rejected
    gif_resp = client.post(
        f"/api/projects/{pid}/images",
        files={"file": ("anim.gif", GIF_BYTES, "image/gif")},
    )
    assert gif_resp.status_code == 400

    # Oversized upload rejected (> 1024 bytes configured in fixture)
    oversized = client.post(
        f"/api/projects/{pid}/images",
        files={"file": ("big.png", PNG_BYTES + b"\x00" * 1100, "image/png")},
    )
    assert oversized.status_code == 400

    # List and raw thumbnail fetch
    imgs = client.get(f"/api/projects/{pid}/images").json()
    assert len(imgs) == 3
    raw_resp = client.get(
        f"/api/projects/{pid}/files/raw",
        params={"path": "figures/My_Plot_v2.png"},
    )
    assert raw_resp.status_code == 200
    assert raw_resp.content == PNG_BYTES

    # Rename image (with spaces/special chars -> sanitized, preserving .png)
    ren_resp = client.patch(
        f"/api/projects/{pid}/images",
        json={"path": "figures/My_Plot_v2.png", "new_name": "Chart Final (1)"},
    )
    assert ren_resp.status_code == 200
    assert ren_resp.json()["path"] == "figures/Chart_Final_1.png"

    # Old path is gone, new path serves the bytes
    assert (
        client.get(
            f"/api/projects/{pid}/files/raw",
            params={"path": "figures/My_Plot_v2.png"},
        ).status_code
        == 404
    )
    renamed_raw = client.get(
        f"/api/projects/{pid}/files/raw",
        params={"path": "figures/Chart_Final_1.png"},
    )
    assert renamed_raw.status_code == 200
    assert renamed_raw.content == PNG_BYTES

    # Upload a second PNG and verify renaming to an existing figure path fails with 409
    assert (
        client.post(
            f"/api/projects/{pid}/images",
            files={"file": ("second.png", PNG_BYTES, "image/png")},
        ).status_code
        == 201
    )
    conflict_resp = client.patch(
        f"/api/projects/{pid}/images",
        json={"path": "figures/second.png", "new_name": "Chart_Final_1"},
    )
    assert conflict_resp.status_code == 409

    # Delete image
    del_resp = client.delete(
        f"/api/projects/{pid}/images", params={"path": "figures/Chart_Final_1.png"}
    )
    assert del_resp.status_code == 204
    assert len(client.get(f"/api/projects/{pid}/images").json()) == 3


def test_compile_endpoint_and_pdf_serving(client: TestClient) -> None:
    pid = client.post("/api/projects", json={"name": "Compile Test"}).json()["id"]

    def fake_compile(
        project_id: str,
        main_file: str,
        project_file_paths: list[str],
        storage,
        latexmk_bin: str,
        timeout_seconds: int,
    ) -> CompileResponse:
        storage.save_compiled_pdf(project_id, PDF_BYTES)
        return CompileResponse(
            success=True,
            status="success",
            summary="Compiled main.tex successfully in 42 ms.",
            errors=[],
            duration_ms=42,
            pdf_available=True,
        )

    with patch("app.routers.projects.compile_project", side_effect=fake_compile):
        resp = client.post(f"/api/projects/{pid}/compile")

    assert resp.status_code == 200
    assert resp.json()["success"] is True
    pdf_resp = client.get(f"/api/projects/{pid}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content == PDF_BYTES


def test_compile_error_response_shape(client: TestClient) -> None:
    pid = client.post("/api/projects", json={"name": "Error Test"}).json()["id"]

    mock_err = CompileResponse(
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
        pdf_available=False,
    )
    with patch("app.routers.projects.compile_project", return_value=mock_err):
        resp = client.post(f"/api/projects/{pid}/compile")

    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is False
    assert body["errors"] == [
        {"file": "main.tex", "line": 18, "message": "Undefined control sequence."}
    ]


def test_synctex_lookup_endpoint(client: TestClient) -> None:
    import gzip

    pid = client.post("/api/projects", json={"name": "Sync Paper"}).json()["id"]

    # Before any SyncTeX file exists, endpoint returns found=False cleanly
    empty_resp = client.get(
        f"/api/projects/{pid}/synctex", params={"page": 1, "x": 150.0, "y": 200.0}
    )
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"found": False, "file": None, "line": None}

    # Save a SyncTeX archive (using real Tectonic-style coordinates)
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
    storage = client.app.state.storage
    storage.save_compiled_synctex(pid, gzip.compress(synctex_text.encode("utf-8")))

    # Click near y=400pt (26312704 / 65781.76 = 400.0 pt) -> line 24 of main.tex
    hit = client.get(
        f"/api/projects/{pid}/synctex", params={"page": 1, "x": 200.0, "y": 400.0}
    )
    assert hit.status_code == 200
    assert hit.json() == {"found": True, "file": "main.tex", "line": 24}

    # Click near y=184.5pt (12135301 / 65781.76 = 184.5 pt) -> line 16 of main.tex
    hit_top = client.get(
        f"/api/projects/{pid}/synctex", params={"page": 1, "x": 200.0, "y": 184.5}
    )
    assert hit_top.status_code == 200
    assert hit_top.json() == {"found": True, "file": "main.tex", "line": 16}
