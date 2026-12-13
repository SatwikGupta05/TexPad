"""Stage 2 tests: cloud & local AI adapters, encryption, SSRF validation, context trimming, and rate limits."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.context import build_trimmed_error_context
from app.ai.validation import TunnelURLValidationError, validate_tunnel_url
from app.config import Settings
from app.main import create_app


@pytest.fixture()
def ai_client(tmp_path: Path) -> tuple[TestClient, Settings]:
    settings = Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "ai_test.db",
        storage_root=tmp_path / "storage",
        max_image_size_bytes=1024 * 1024,
        compile_timeout_seconds=10,
        latexmk_bin="latexmk",
        ai_cloud_timeout_seconds=5.0,
        ai_local_timeout_seconds=5.0,
        ai_rate_limit_requests=5,
        ai_rate_limit_window_seconds=60,
    )
    app = create_app(settings)
    return TestClient(app), settings


def test_byok_key_and_local_token_encrypted_and_never_returned(
    ai_client: tuple[TestClient, Settings],
) -> None:
    client, settings = ai_client
    secret_key = "sk-super-secret-cloud-key-12345"
    secret_token = "tok-local-tunnel-99999"

    with patch("app.ai.validation.socket.getaddrinfo") as mock_dns:
        mock_dns.return_value = [(2, 1, 6, "", ("93.184.216.34", 443))]
        with patch("app.routers.ai.LocalTunnelAdapter.check_health", new_callable=AsyncMock) as mock_hc:
            mock_hc.return_value = MagicMock(
                ok=True, message="Connected to /v1/models.", models=["llama3.1:8b"]
            )
            resp = client.put(
                "/api/ai/settings",
                json={
                    "mode": "local",
                    "cloud_provider": "openai",
                    "cloud_model": "gpt-4o-mini",
                    "cloud_api_key": secret_key,
                    "local_url": "https://llm.example.com",
                    "local_model": "llama3.1:8b",
                    "local_token": secret_token,
                    "local_context_tokens": 4096,
                },
            )

    assert resp.status_code == 200
    body_text = json.dumps(resp.json())
    assert secret_key not in body_text
    assert secret_token not in body_text
    assert resp.json()["has_cloud_key"] is True
    assert resp.json()["has_local_token"] is True

    get_resp = client.get("/api/ai/settings")
    assert get_resp.status_code == 200
    assert secret_key not in json.dumps(get_resp.json())
    assert secret_token not in json.dumps(get_resp.json())

    # Verify SQLite stores ciphertext, not plaintext
    with sqlite3.connect(settings.db_path) as conn:
        row = conn.execute(
            "SELECT encrypted_cloud_key, encrypted_local_token FROM ai_settings WHERE user_id = 'default'"
        ).fetchone()
    assert row is not None
    assert row[0] and row[0] != secret_key and secret_key not in row[0]
    assert row[1] and row[1] != secret_token and secret_token not in row[1]


def test_tunnel_url_validation_blocks_insecure_and_internal_addresses() -> None:
    blocked_urls = [
        "http://llm.example.com",
        "https://localhost:11434",
        "https://sub.localhost/v1",
        "https://mybox.local",
        "https://127.0.0.1:8080",
        "https://10.0.0.5",
        "https://172.16.4.2",
        "https://192.168.1.50",
        "https://169.254.169.254",
        "https://[::1]:8080",
    ]
    for bad in blocked_urls:
        with pytest.raises(TunnelURLValidationError):
            validate_tunnel_url(bad, resolve_dns=False)

    # DNS resolving to loopback/private IP is also rejected
    with patch(
        "app.ai.validation.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("127.0.0.1", 443))],
    ):
        with pytest.raises(TunnelURLValidationError):
            validate_tunnel_url("https://rebind.example.com", resolve_dns=True)

    # Public HTTPS URL passes
    with patch(
        "app.ai.validation.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
    ):
        assert validate_tunnel_url("https://llm.example.com/", resolve_dns=True) == "https://llm.example.com"


def test_explain_error_with_cloud_key_and_error_mappings(
    ai_client: tuple[TestClient, Settings],
) -> None:
    client, _ = ai_client
    proj = client.post("/api/projects", json={"name": "AI Paper"}).json()
    pid = proj["id"]

    client.put(
        "/api/ai/settings",
        json={
            "mode": "cloud",
            "cloud_provider": "openai",
            "cloud_model": "gpt-4o-mini",
            "cloud_api_key": "sk-test-123",
            "local_url": "",
            "local_model": "",
            "local_context_tokens": 4096,
        },
    )

    mock_ok_resp = MagicMock(
        status_code=200,
        json=lambda: {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "explanation": "You used \\badcmd which is not defined.",
                                "suggested_fix": "\\textbf{valid}",
                            }
                        )
                    }
                }
            ]
        },
    )
    with patch("app.ai.providers.httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_ok_resp):
        res = client.post(
            f"/api/projects/{pid}/ai/explain-error",
            json={"file": "main.tex", "line": 12, "message": "Undefined control sequence."},
        )

    assert res.status_code == 200
    data = res.json()
    assert data["provider"] == "openai"
    assert data["usage_count"] == 1
    assert "\\textbf{valid}" in data["suggested_fix"]

    # Invalid key -> 401 with clear message
    mock_401 = MagicMock(status_code=401, text="Unauthorized")
    with patch("app.ai.providers.httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_401):
        res_401 = client.post(
            f"/api/projects/{pid}/ai/explain-error",
            json={"file": "main.tex", "line": 12, "message": "Undefined control sequence."},
        )
    assert res_401.status_code == 401
    assert "invalid" in res_401.json()["detail"].lower()

    # Provider timeout -> 504 with clear message
    with patch(
        "app.ai.providers.httpx.AsyncClient.post",
        new_callable=AsyncMock,
        side_effect=httpx.ReadTimeout("timeout"),
    ):
        res_timeout = client.post(
            f"/api/projects/{pid}/ai/explain-error",
            json={"file": "main.tex", "line": 12, "message": "Undefined control sequence."},
        )
    assert res_timeout.status_code == 504
    assert "timed out" in res_timeout.json()["detail"].lower()


def test_local_model_health_check_explain_and_sleeping_laptop_failure(
    ai_client: tuple[TestClient, Settings],
) -> None:
    client, _ = ai_client
    pid = client.post("/api/projects", json={"name": "Local AI Paper"}).json()["id"]

    mock_models_resp = MagicMock(
        status_code=200,
        json=lambda: {"data": [{"id": "llama3.1:8b"}, {"id": "qwen2.5:7b"}]},
    )

    with (
        patch("app.ai.validation.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
        patch("app.ai.providers.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_models_resp),
    ):
        save_resp = client.put(
            "/api/ai/settings",
            json={
                "mode": "local",
                "local_url": "https://tunnel.example.com",
                "local_model": "llama3.1:8b",
                "local_token": "secret-bearer",
                "local_context_tokens": 512,
            },
        )

    assert save_resp.status_code == 200
    assert save_resp.json()["health_check"]["ok"] is True
    assert "llama3.1:8b" in save_resp.json()["health_check"]["models"]

    # Put a large file in main.tex to test small context trimming + dynamic context_limit read
    long_body = "\n".join(f"Line {i}: sample LaTeX text for testing context trimming." for i in range(1, 250))
    client.put(
        f"/api/projects/{pid}/files/content",
        json={"path": "main.tex", "content": long_body},
    )

    mock_chat_resp = MagicMock(
        status_code=200,
        json=lambda: {
            "choices": [
                {
                    "message": {
                        "content": '{"explanation": "Missing closing brace.", "suggested_fix": "}"}'
                    }
                }
            ]
        },
    )
    with (
        patch("app.ai.validation.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
        patch("app.ai.providers.httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_chat_resp),
    ):
        explain_resp = client.post(
            f"/api/projects/{pid}/ai/explain-error",
            json={"file": "main.tex", "line": 120, "message": "Missing } inserted."},
        )

    assert explain_resp.status_code == 200
    exp = explain_resp.json()
    assert exp["mode"] == "local"
    assert exp["context_limit_tokens"] == 512
    assert exp["was_trimmed"] is True
    assert exp["estimated_input_tokens"] + exp["reserved_output_tokens"] <= 512

    # Sleeping laptop -> ConnectTimeout produces "Your local model isn't responding"
    with (
        patch("app.ai.validation.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
        patch(
            "app.ai.providers.httpx.AsyncClient.post",
            new_callable=AsyncMock,
            side_effect=httpx.ConnectTimeout("timed out"),
        ),
    ):
        sleep_resp = client.post(
            f"/api/projects/{pid}/ai/explain-error",
            json={"file": "main.tex", "line": 120, "message": "Missing } inserted."},
        )

    assert sleep_resp.status_code == 504
    assert sleep_resp.json()["detail"] == "Your local model isn't responding"


def test_per_user_rate_limit(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "rl.db",
        storage_root=tmp_path / "storage",
        max_image_size_bytes=1024 * 1024,
        compile_timeout_seconds=10,
        latexmk_bin="latexmk",
        ai_rate_limit_requests=2,
        ai_rate_limit_window_seconds=60,
    )
    client = TestClient(create_app(settings))
    pid = client.post("/api/projects", json={"name": "RL"}).json()["id"]
    client.put(
        "/api/ai/settings",
        headers={"X-User-Id": "alice"},
        json={
            "mode": "cloud",
            "cloud_provider": "openai",
            "cloud_model": "gpt-4o-mini",
            "cloud_api_key": "sk-alice",
            "local_context_tokens": 4096,
        },
    )
    mock_ok = MagicMock(
        status_code=200,
        json=lambda: {"choices": [{"message": {"content": '{"explanation":"ok","suggested_fix":""}'}}]},
    )
    with patch("app.ai.providers.httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_ok):
        assert client.post(
            f"/api/projects/{pid}/ai/explain-error",
            headers={"X-User-Id": "alice"},
            json={"file": "main.tex", "line": 1, "message": "err"},
        ).status_code == 200
        assert client.post(
            f"/api/projects/{pid}/ai/explain-error",
            headers={"X-User-Id": "alice"},
            json={"file": "main.tex", "line": 1, "message": "err"},
        ).status_code == 200
        third = client.post(
            f"/api/projects/{pid}/ai/explain-error",
            headers={"X-User-Id": "alice"},
            json={"file": "main.tex", "line": 1, "message": "err"},
        )
    assert third.status_code == 429
    assert "rate limit" in third.json()["detail"].lower()


def test_context_trimming_preserves_error_neighborhood() -> None:
    source = "\n".join(f"Line {i}: \\section{{S{i}}}" if i % 40 == 0 else f"Line {i}: text" for i in range(1, 200))
    ctx = build_trimmed_error_context(
        source=source,
        file_name="main.tex",
        error_line=95,
        error_message="Undefined control sequence \\foo",
        context_limit_tokens=512,
    )
    assert ctx.was_trimmed is True
    assert "95:" in ctx.section_excerpt
    assert ctx.estimated_input_tokens + ctx.reserved_output_tokens <= 512


def test_tokenrouter_adapter_and_base_url_validation(
    ai_client: tuple[TestClient, Settings],
) -> None:
    client, _ = ai_client
    pid = client.post("/api/projects", json={"name": "TR Paper"}).json()["id"]

    # Private / http base URL rejected for TokenRouter
    bad_save = client.put(
        "/api/ai/settings",
        json={
            "mode": "cloud",
            "cloud_provider": "tokenrouter",
            "cloud_model": "openai/gpt-5-mini",
            "cloud_base_url": "http://127.0.0.1:8080/v1",
            "cloud_api_key": "tr_test_123",
            "local_context_tokens": 4096,
        },
    )
    assert bad_save.status_code == 400

    # Valid TokenRouter Base URL saves and routes to {base_url}/chat/completions
    with patch(
        "app.ai.validation.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
    ):
        ok_save = client.put(
            "/api/ai/settings",
            json={
                "mode": "cloud",
                "cloud_provider": "tokenrouter",
                "cloud_model": "openai/gpt-5-mini",
                "cloud_base_url": "https://api.tokenrouter.com",
                "cloud_api_key": "tr_test_123",
                "local_context_tokens": 4096,
            },
        )
    assert ok_save.status_code == 200
    assert ok_save.json()["cloud_base_url"] == "https://api.tokenrouter.com/v1"

    mock_resp = MagicMock(
        status_code=200,
        json=lambda: {
            "choices": [
                {
                    "message": {
                        "content": '{"explanation": "Missing package.", "suggested_fix": "\\\\usepackage{amsmath}"}'
                    }
                }
            ]
        },
    )
    with (
        patch(
            "app.ai.validation.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
        ),
        patch(
            "app.ai.providers.httpx.AsyncClient.post",
            new_callable=AsyncMock,
            return_value=mock_resp,
        ) as mock_post,
    ):
        res = client.post(
            f"/api/projects/{pid}/ai/explain-error",
            json={"file": "main.tex", "line": 5, "message": "Undefined control sequence."},
        )

    assert res.status_code == 200
    assert res.json()["provider"] == "tokenrouter"
    called_url = mock_post.call_args.args[0]
    assert called_url == "https://api.tokenrouter.com/v1/chat/completions"


def test_cloud_test_key_endpoint(ai_client: tuple[TestClient, Settings]) -> None:
    client, _ = ai_client

    # No key typed and none saved -> 400
    no_key = client.post(
        "/api/ai/test-key",
        json={"cloud_provider": "openai"},
    )
    assert no_key.status_code == 400

    # Valid typed key -> ok=True
    with patch(
        "app.ai.providers.httpx.AsyncClient.get",
        new_callable=AsyncMock,
        return_value=MagicMock(status_code=200, text="{}"),
    ):
        ok_resp = client.post(
            "/api/ai/test-key",
            json={"cloud_provider": "openai", "cloud_api_key": "sk-good"},
        )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["ok"] is True

    # Invalid typed key -> ok=False with clear message
    with patch(
        "app.ai.providers.httpx.AsyncClient.get",
        new_callable=AsyncMock,
        return_value=MagicMock(status_code=401, text="Unauthorized"),
    ):
        bad_resp = client.post(
            "/api/ai/test-key",
            json={"cloud_provider": "anthropic", "cloud_api_key": "sk-bad"},
        )
    assert bad_resp.status_code == 200
    assert bad_resp.json()["ok"] is False
    assert "invalid" in bad_resp.json()["message"].lower()

    # Saved encrypted key can also be tested without re-entering it
    with patch(
        "app.ai.validation.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
    ):
        client.put(
            "/api/ai/settings",
            json={
                "mode": "cloud",
                "cloud_provider": "tokenrouter",
                "cloud_model": "openai/gpt-5-mini",
                "cloud_base_url": "https://api.tokenrouter.io/v1",
                "cloud_api_key": "tr_saved_key",
                "local_context_tokens": 4096,
            },
        )
    with (
        patch(
            "app.ai.validation.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
        ),
        patch(
            "app.ai.providers.httpx.AsyncClient.get",
            new_callable=AsyncMock,
            return_value=MagicMock(status_code=200, text="{}"),
        ) as mock_get,
    ):
        saved_test = client.post(
            "/api/ai/test-key",
            json={"cloud_provider": "tokenrouter"},
        )
    assert saved_test.status_code == 200
    assert saved_test.json()["ok"] is True
    assert mock_get.call_args.args[0] == "https://api.tokenrouter.io/v1/models"
