"""Project, file, image, and compile REST endpoints."""

from __future__ import annotations

import uuid
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response

from ..compiler import compile_project
from ..config import Settings
from ..database import get_connection, utc_now_iso
from ..images import (
    ImageValidationError,
    build_figure_snippet,
    build_renamed_figure_path,
    validate_image_upload,
)
from ..schemas import (
    CompileResponse,
    FileContentResponse,
    FileWriteRequest,
    ImageRenameRequest,
    ImageUploadResponse,
    ProjectCreate,
    ProjectDetail,
    ProjectFileMeta,
    ProjectSummary,
    SyncTexResponse,
)
from ..storage import InvalidStoragePathError, LocalObjectStorage
from ..synctex import lookup_synctex_location
from ..templates import default_main_tex

router = APIRouter(prefix="/api/projects", tags=["projects"])

_BINARY_EXTENSIONS = {".png", ".jpg", ".jpeg", ".pdf", ".gif", ".webp", ".bmp"}


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_storage(request: Request) -> LocalObjectStorage:
    return request.app.state.storage


def _row_to_file_meta(row) -> ProjectFileMeta:
    return ProjectFileMeta(
        id=row["id"],
        project_id=row["project_id"],
        path=row["path"],
        kind=row["kind"],
        content_type=row["content_type"],
        size_bytes=row["size_bytes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_project_summary(row, storage: LocalObjectStorage) -> ProjectSummary:
    pdf_available = storage.compiled_pdf_path(row["id"]).is_file()
    return ProjectSummary(
        id=row["id"],
        name=row["name"],
        main_file=row["main_file"],
        last_compile_status=row["last_compile_status"],
        last_compile_at=row["last_compile_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        pdf_available=pdf_available,
    )


def _require_project(conn, project_id: str):
    row = conn.execute(
        "SELECT * FROM projects WHERE id = ?", (project_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return row


@router.get("", response_model=list[ProjectSummary])
def list_projects(
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> list[ProjectSummary]:
    with get_connection(settings.db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM projects ORDER BY updated_at DESC"
        ).fetchall()
    return [_row_to_project_summary(r, storage) for r in rows]


@router.post("", response_model=ProjectDetail, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> ProjectDetail:
    name = payload.name.strip()
    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Project name cannot be blank.",
        )

    project_id = uuid.uuid4().hex
    now = utc_now_iso()
    main_file = "main.tex"
    starter_tex = default_main_tex(name).encode("utf-8")
    size_bytes = storage.put_bytes(project_id, main_file, starter_tex)
    file_id = uuid.uuid4().hex

    with get_connection(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO projects (id, name, main_file, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (project_id, name, main_file, now, now),
        )
        conn.execute(
            """
            INSERT INTO project_files (
                id, project_id, path, kind, content_type, size_bytes, created_at, updated_at
            )
            VALUES (?, ?, ?, 'text', 'application/x-tex', ?, ?, ?)
            """,
            (file_id, project_id, main_file, size_bytes, now, now),
        )
        proj_row = conn.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        file_rows = conn.execute(
            "SELECT * FROM project_files WHERE project_id = ? ORDER BY path ASC",
            (project_id,),
        ).fetchall()

    summary = _row_to_project_summary(proj_row, storage)
    return ProjectDetail(
        **summary.model_dump(),
        files=[_row_to_file_meta(r) for r in file_rows],
    )


@router.get("/{project_id}", response_model=ProjectDetail)
def get_project(
    project_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> ProjectDetail:
    with get_connection(settings.db_path) as conn:
        proj_row = _require_project(conn, project_id)
        file_rows = conn.execute(
            "SELECT * FROM project_files WHERE project_id = ? ORDER BY path ASC",
            (project_id,),
        ).fetchall()

    summary = _row_to_project_summary(proj_row, storage)
    return ProjectDetail(
        **summary.model_dump(),
        files=[_row_to_file_meta(r) for r in file_rows],
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> None:
    with get_connection(settings.db_path) as conn:
        _require_project(conn, project_id)
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    storage.delete_project(project_id)


@router.get("/{project_id}/files/content", response_model=FileContentResponse)
def read_text_file(
    project_id: str,
    path: Annotated[str, Query(min_length=1)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> FileContentResponse:
    try:
        norm_path = storage.normalize_relative_path(path)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    with get_connection(settings.db_path) as conn:
        _require_project(conn, project_id)
        row = conn.execute(
            "SELECT * FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, norm_path),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="File not found."
            )
        if row["kind"] != "text":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot read binary file as text.",
            )

    try:
        raw = storage.get_bytes(project_id, norm_path)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File missing in storage."
        )

    return FileContentResponse(
        path=norm_path,
        content=raw.decode("utf-8", errors="replace"),
        updated_at=row["updated_at"],
    )


@router.put("/{project_id}/files/content", response_model=ProjectFileMeta)
def write_text_file(
    project_id: str,
    payload: FileWriteRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> ProjectFileMeta:
    try:
        norm_path = storage.normalize_relative_path(payload.path)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    ext = PurePosixPath(norm_path).suffix.lower()
    if ext in _BINARY_EXTENSIONS or norm_path.startswith("figures/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Use the image upload endpoint for figure files.",
        )

    data = payload.content.encode("utf-8")
    now = utc_now_iso()
    content_type = "application/x-tex" if ext == ".tex" else "text/plain"

    with get_connection(settings.db_path) as conn:
        _require_project(conn, project_id)
        existing = conn.execute(
            "SELECT * FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, norm_path),
        ).fetchone()

        size_bytes = storage.put_bytes(project_id, norm_path, data)
        if existing is None:
            file_id = uuid.uuid4().hex
            conn.execute(
                """
                INSERT INTO project_files (
                    id, project_id, path, kind, content_type, size_bytes, created_at, updated_at
                )
                VALUES (?, ?, ?, 'text', ?, ?, ?, ?)
                """,
                (file_id, project_id, norm_path, content_type, size_bytes, now, now),
            )
        else:
            conn.execute(
                """
                UPDATE project_files
                SET size_bytes = ?, updated_at = ?
                WHERE id = ?
                """,
                (size_bytes, now, existing["id"]),
            )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (now, project_id),
        )
        updated = conn.execute(
            "SELECT * FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, norm_path),
        ).fetchone()

    return _row_to_file_meta(updated)


@router.delete("/{project_id}/files", status_code=status.HTTP_204_NO_CONTENT)
def delete_project_file(
    project_id: str,
    path: Annotated[str, Query(min_length=1)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> None:
    try:
        norm_path = storage.normalize_relative_path(path)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    with get_connection(settings.db_path) as conn:
        proj = _require_project(conn, project_id)
        if norm_path == proj["main_file"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot delete the project's main .tex file.",
            )
        existing = conn.execute(
            "SELECT id FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, norm_path),
        ).fetchone()
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="File not found."
            )
        conn.execute("DELETE FROM project_files WHERE id = ?", (existing["id"],))
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (utc_now_iso(), project_id),
        )

    storage.delete_object(project_id, norm_path)


@router.get("/{project_id}/files/raw")
def get_raw_file(
    project_id: str,
    path: Annotated[str, Query(min_length=1)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> Response:
    try:
        norm_path = storage.normalize_relative_path(path)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    with get_connection(settings.db_path) as conn:
        _require_project(conn, project_id)
        row = conn.execute(
            "SELECT content_type FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, norm_path),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="File not found."
            )

    try:
        data = storage.get_bytes(project_id, norm_path)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="File missing in storage."
        )

    return Response(
        content=data,
        media_type=row["content_type"],
        headers={"Cache-Control": "no-store"},
    )


@router.get("/{project_id}/images", response_model=list[ProjectFileMeta])
def list_images(
    project_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[ProjectFileMeta]:
    with get_connection(settings.db_path) as conn:
        _require_project(conn, project_id)
        rows = conn.execute(
            """
            SELECT * FROM project_files
            WHERE project_id = ? AND path LIKE 'figures/%'
            ORDER BY path ASC
            """,
            (project_id,),
        ).fetchall()
    return [_row_to_file_meta(r) for r in rows]


@router.post(
    "/{project_id}/images",
    response_model=ImageUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_image(
    project_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
    file: UploadFile = File(...),
) -> ImageUploadResponse:
    raw_bytes = await file.read(settings.max_image_size_bytes + 1)
    with get_connection(settings.db_path) as conn:
        _require_project(conn, project_id)
        existing_rows = conn.execute(
            "SELECT path FROM project_files WHERE project_id = ?",
            (project_id,),
        ).fetchall()
        existing_paths = {r["path"] for r in existing_rows}

    try:
        validated = validate_image_upload(
            filename=file.filename or "figure",
            declared_content_type=file.content_type,
            data=raw_bytes,
            max_size_bytes=settings.max_image_size_bytes,
            existing_paths=existing_paths,
        )
    except ImageValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        )

    now = utc_now_iso()
    file_id = uuid.uuid4().hex
    size_bytes = storage.put_bytes(project_id, validated.relative_path, validated.data)

    with get_connection(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO project_files (
                id, project_id, path, kind, content_type, size_bytes, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                file_id,
                project_id,
                validated.relative_path,
                validated.kind,
                validated.content_type,
                size_bytes,
                now,
                now,
            ),
        )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (now, project_id),
        )
        inserted = conn.execute(
            "SELECT * FROM project_files WHERE id = ?", (file_id,)
        ).fetchone()

    return ImageUploadResponse(
        file=_row_to_file_meta(inserted),
        figure_snippet=build_figure_snippet(validated.relative_path),
    )


@router.patch("/{project_id}/images", response_model=ProjectFileMeta)
def rename_image(
    project_id: str,
    payload: ImageRenameRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> ProjectFileMeta:
    try:
        old_path = storage.normalize_relative_path(payload.path)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if not old_path.startswith("figures/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image path must be under figures/.",
        )

    try:
        new_path = build_renamed_figure_path(old_path, payload.new_name)
    except ImageValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    now = utc_now_iso()
    with get_connection(settings.db_path) as conn:
        _require_project(conn, project_id)
        existing = conn.execute(
            "SELECT * FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, old_path),
        ).fetchone()
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Image not found."
            )

        if new_path == old_path:
            return _row_to_file_meta(existing)

        conflict = conn.execute(
            "SELECT id FROM project_files WHERE project_id = ? AND path = ?",
            (project_id, new_path),
        ).fetchone()
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A figure named '{new_path}' already exists.",
            )

        try:
            storage.rename_object(project_id, old_path, new_path)
        except FileNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Image missing in storage.",
            )

        conn.execute(
            "UPDATE project_files SET path = ?, updated_at = ? WHERE id = ?",
            (new_path, now, existing["id"]),
        )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ?",
            (now, project_id),
        )
        updated = conn.execute(
            "SELECT * FROM project_files WHERE id = ?", (existing["id"],)
        ).fetchone()

    return _row_to_file_meta(updated)


@router.delete("/{project_id}/images", status_code=status.HTTP_204_NO_CONTENT)
def delete_image(
    project_id: str,
    path: Annotated[str, Query(min_length=1)],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> None:
    try:
        norm_path = storage.normalize_relative_path(path)
    except InvalidStoragePathError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if not norm_path.startswith("figures/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image path must be under figures/.",
        )

    delete_project_file(project_id=project_id, path=norm_path, settings=settings, storage=storage)


@router.post("/{project_id}/compile", response_model=CompileResponse)
def compile_project_endpoint(
    project_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> CompileResponse:
    with get_connection(settings.db_path) as conn:
        proj = _require_project(conn, project_id)
        file_rows = conn.execute(
            "SELECT path FROM project_files WHERE project_id = ? ORDER BY path ASC",
            (project_id,),
        ).fetchall()
        project_paths = [r["path"] for r in file_rows]
        main_file = proj["main_file"]

    result = compile_project(
        project_id=project_id,
        main_file=main_file,
        project_file_paths=project_paths,
        storage=storage,
        latexmk_bin=settings.latexmk_bin,
        timeout_seconds=settings.compile_timeout_seconds,
    )

    now = utc_now_iso()
    with get_connection(settings.db_path) as conn:
        conn.execute(
            """
            UPDATE projects
            SET last_compile_status = ?, last_compile_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (result.status, now, now, project_id),
        )

    return result


@router.get("/{project_id}/pdf")
def get_compiled_pdf(
    project_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
    download: bool = False,
) -> Response:
    with get_connection(settings.db_path) as conn:
        proj = _require_project(conn, project_id)

    pdf_path = storage.compiled_pdf_path(project_id)
    if not pdf_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No compiled PDF available yet. Click Compile first.",
        )

    safe_name = "".join(
        ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in proj["name"]
    ).strip("_") or "document"
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf_path.read_bytes(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{safe_name}.pdf"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{project_id}/synctex", response_model=SyncTexResponse)
def lookup_synctex(
    project_id: str,
    page: Annotated[int, Query(ge=1)],
    x: Annotated[float, Query()],
    y: Annotated[float, Query()],
    settings: Annotated[Settings, Depends(get_settings)],
    storage: Annotated[LocalObjectStorage, Depends(get_storage)],
) -> SyncTexResponse:
    with get_connection(settings.db_path) as conn:
        proj = _require_project(conn, project_id)
        rows = conn.execute(
            "SELECT path FROM project_files WHERE project_id = ? AND kind = 'text'",
            (project_id,),
        ).fetchall()
    text_paths = {r["path"] for r in rows}
    synctex_path = storage.compiled_synctex_path(project_id)
    loc = lookup_synctex_location(
        synctex_gz_path=synctex_path,
        page=page,
        x_pt=x,
        y_pt=y,
        project_files=text_paths,
        default_file=proj["main_file"],
    )
    if loc is None:
        return SyncTexResponse(found=False)
    return SyncTexResponse(found=True, file=loc.file, line=loc.line)
