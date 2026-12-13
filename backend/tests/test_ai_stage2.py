"""Stage 2 tests: stateless AI relay, SSRF validation, context trimming, and rate limits."""

from __future__ import annotations

import json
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
        data_dir=tmp_path / "unused_ai_data",
        db_path=tmp_path / "unused_ai_data" / "ai_test.db",
        storage_root=tmp_path / "unused_ai_data" / "storage",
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

    with patch(
        "app.ai.validation.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("127.0.0.1", 443))],
    ):
        with pytest.raises(TunnelURLValidationError):
            validate_tunnel_url("https://rebind.example.com", resolve_dns=True)

    with patch(
        "app.ai.validation.socket.getaddrinfo",
        return_value=[(2, 1, 6, "", ("93.184.216.34", 443))],
    ):
        assert validate_tunnel_url("https://llm.example.com/", resolve_dns=True) == "https://llm.example.com"


def test_stateless_explain_error_with_cloud_key_and_zero_persistence(
    ai_client: tuple[TestClient, Settings], tmp_path: Path
) -> None:
    client, _ = ai_client
    cloud_cfg = {
        "mode": "cloud",
        "cloud_provider": "openai",
        "cloud_model": "gpt-4o-mini",
        "cloud_api_key": "sk-test-123",
    }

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
            "/api/ai/explain-error",
            json={
                "file": "main.tex",
                "line": 12,
                "message": "Undefined control sequence.",
                "source_text": "\\documentclass{article}\n\\badcmd",
                "ai_config": cloud_cfg,
            },
        )

    assert res.status_code == 200
    data = res.json()
    assert data["provider"] == "openai"
    assert "\\textbf{valid}" in data["suggested_fix"]
    assert not (tmp_path / "unused_ai_data").exists()

    # Invalid key -> 401 with clear message
    mock_401 = MagicMock(status_code=401, text="Unauthorized")
    with patch("app.ai.providers.httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_401):
        res_401 = client.post(
            "/api/ai/explain-error",
            json={
                "file": "main.tex",
                "line": 12,
                "message": "Undefined control sequence.",
                "source_text": "\\badcmd",
                "ai_config": cloud_cfg,
            },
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
            "/api/ai/explain-error",
            json={
                "file": "main.tex",
                "line": 12,
                "message": "Undefined control sequence.",
                "source_text": "\\badcmd",
                "ai_config": cloud_cfg,
            },
        )
    assert res_timeout.status_code == 504
    assert "timed out" in res_timeout.json()["detail"].lower()


def test_local_model_health_check_explain_and_sleeping_laptop_failure(
    ai_client: tuple[TestClient, Settings],
) -> None:
    client, _ = ai_client

    mock_models_resp = MagicMock(
        status_code=200,
        json=lambda: {"data": [{"id": "llama3.1:8b"}, {"id": "qwen2.5:7b"}]},
    )

    with (
        patch("app.ai.validation.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
        patch("app.ai.providers.httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_models_resp),
    ):
        health_resp = client.post(
            "/api/ai/test-local",
            json={
                "local_url": "https://tunnel.example.com",
                "local_token": "secret-bearer",
            },
        )

    assert health_resp.status_code == 200
    assert health_resp.json()["ok"] is True
    assert "llama3.1:8b" in health_resp.json()["models"]

    long_body = "\n".join(f"Line {i}: sample LaTeX text for testing context trimming." for i in range(1, 250))
    local_cfg = {
        "mode": "local",
        "local_url": "https://tunnel.example.com",
        "local_model": "llama3.1:8b",
        "local_token": "secret-bearer",
        "local_context_tokens": 512,
    }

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
            "/api/ai/explain-error",
            json={
                "file": "main.tex",
                "line": 120,
                "message": "Missing } inserted.",
                "source_text": long_body,
                "ai_config": local_cfg,
            },
        )

    assert explain_resp.status_code == 200
    exp = explain_resp.json()
    assert exp["mode"] == "local"
    assert exp["context_limit_tokens"] == 512
    assert exp["was_trimmed"] is True
    assert exp["estimated_input_tokens"] + exp["reserved_output_tokens"] <= 512

    with (
        patch("app.ai.validation.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
        patch(
            "app.ai.providers.httpx.AsyncClient.post",
            new_callable=AsyncMock,
            side_effect=httpx.ConnectTimeout("timed out"),
        ),
    ):
        sleep_resp = client.post(
            "/api/ai/explain-error",
            json={
                "file": "main.tex",
                "line": 120,
                "message": "Missing } inserted.",
                "source_text": long_body,
                "ai_config": local_cfg,
            },
        )

    assert sleep_resp.status_code == 504
    assert sleep_resp.json()["detail"] == "Your local model isn't responding"


def test_per_client_rate_limit(tmp_path: Path) -> None:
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
    mock_ok = MagicMock(
        status_code=200,
        json=lambda: {"choices": [{"message": {"content": '{"explanation":"ok","suggested_fix":""}'}}]},
    )
    payload = {
        "file": "main.tex",
        "line": 1,
        "message": "err",
        "source_text": "hello",
        "ai_config": {
            "mode": "cloud",
            "cloud_provider": "openai",
            "cloud_model": "gpt-4o-mini",
            "cloud_api_key": "sk-alice",
        },
    }
    with patch("app.ai.providers.httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_ok):
        assert client.post("/api/ai/explain-error", json=payload).status_code == 200
        assert client.post("/api/ai/explain-error", json=payload).status_code == 200
        third = client.post("/api/ai/explain-error", json=payload)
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

    bad_call = client.post(
        "/api/ai/explain-error",
        json={
            "file": "main.tex",
            "line": 5,
            "message": "Undefined control sequence.",
            "source_text": "\\documentclass{article}",
            "ai_config": {
                "mode": "cloud",
                "cloud_provider": "tokenrouter",
                "cloud_model": "openai/gpt-5-mini",
                "cloud_base_url": "http://127.0.0.1:8080/v1",
                "cloud_api_key": "tr_test_123",
            },
        },
    )
    assert bad_call.status_code == 400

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
            "/api/ai/explain-error",
            json={
                "file": "main.tex",
                "line": 5,
                "message": "Undefined control sequence.",
                "source_text": "\\documentclass{article}",
                "ai_config": {
                    "mode": "cloud",
                    "cloud_provider": "tokenrouter",
                    "cloud_model": "openai/gpt-5-mini",
                    "cloud_base_url": "https://api.tokenrouter.com",
                    "cloud_api_key": "tr_test_123",
                },
            },
        )

    assert res.status_code == 200
    assert res.json()["provider"] == "tokenrouter"
    called_url = mock_post.call_args.args[0]
    assert called_url == "https://api.tokenrouter.com/v1/chat/completions"


def test_cloud_test_key_endpoint(ai_client: tuple[TestClient, Settings]) -> None:
    client, _ = ai_client

    # Blank key -> 400 (never falls back to any server-stored key)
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


def test_ai_chat_sends_system_prompt_once_and_returns_proposed_edits(
    ai_client: tuple[TestClient, Settings],
) -> None:
    client, _ = ai_client
    source_tex = "\\documentclass[11pt]{article}\n\\author{Author Name}\n\\begin{document}\nHi\n\\end{document}\n"
    cfg = {
        "mode": "cloud",
        "cloud_provider": "openai",
        "cloud_model": "gpt-4o-mini",
        "cloud_api_key": "sk-chat-123",
    }

    edit_resp = MagicMock(
        status_code=200,
        json=lambda: {
            "choices": [
                {
                    "message": {
                        "content": (
                            "<reply>\nReplaced the author placeholder; rest left unchanged.\n</reply>\n"
                            '<edit location="Title block (line 2)">\n'
                            "<target>\\author{Author Name}</target>\n"
                            "<replacement>\\author{Jane Doe}</replacement>\n"
                            "</edit>"
                        )
                    }
                }
            ]
        },
    )

    with patch(
        "app.ai.providers.httpx.AsyncClient.post",
        new_callable=AsyncMock,
        return_value=edit_resp,
    ) as mock_post:
        turn1 = client.post(
            "/api/ai/chat",
            json={
                "file": "main.tex",
                "source_text": source_tex,
                "project_paths": ["main.tex"],
                "instruction": "Set author to Jane Doe",
                "history": [],
                "ai_config": cfg,
            },
        )

    assert turn1.status_code == 200
    body1 = turn1.json()
    assert body1["system_prompt_sent"] is True
    assert len(body1["edits"]) == 1
    assert body1["edits"][0]["location"] == "Title block (line 2)"
    assert body1["edits"][0]["target"] == "\\author{Author Name}"
    assert body1["edits"][0]["replacement"] == "\\author{Jane Doe}"

    turn1_messages = mock_post.call_args.kwargs["json"]["messages"]
    assert turn1_messages[0]["role"] == "system"
    assert "You are a writing assistant inside a LaTeX editor." in turn1_messages[0]["content"]
    assert "\\documentclass[11pt]{article}" in turn1_messages[1]["content"]

    qa_resp = MagicMock(
        status_code=200,
        json=lambda: {
            "choices": [
                {
                    "message": {
                        "content": "<reply>It uses the article document class.</reply>"
                    }
                }
            ]
        },
    )
    with patch(
        "app.ai.providers.httpx.AsyncClient.post",
        new_callable=AsyncMock,
        return_value=qa_resp,
    ) as mock_post_2:
        turn2 = client.post(
            "/api/ai/chat",
            json={
                "file": "main.tex",
                "source_text": source_tex,
                "project_paths": ["main.tex"],
                "instruction": "What document class does this use?",
                "history": [{"role": "user", "content": "Set author to Jane Doe"}],
                "ai_config": cfg,
            },
        )
    assert turn2.status_code == 200
    assert turn2.json()["system_prompt_sent"] is False
    assert turn2.json()["edits"] == []
    turn2_messages = mock_post_2.call_args.kwargs["json"]["messages"]
    assert all(m["role"] != "system" for m in turn2_messages)


def test_parse_edit_output_xml_tags_and_broken_json() -> None:
    from app.ai.providers import _parse_edit_output

    xml_raw = (
        '<reply>\nAdded a paragraph with \\cite{uav2025}.\n</reply>\n'
        '<edit location="Introduction">\n'
        '<target>Old line.</target>\n'
        '<replacement>Old line.\n\nNew \\textbf{UAV} paragraph.</replacement>\n'
        '</edit>'
    )
    res1 = _parse_edit_output(xml_raw, "openai", "gpt-4o-mini")
    assert res1.reply == "Added a paragraph with \\cite{uav2025}."
    assert len(res1.edits) == 1
    assert res1.edits[0].location == "Introduction"
    assert "\\textbf{UAV}" in res1.edits[0].replacement

    truncated_json = (
        '```json\n{\n'
        '  "reply": "Added UAV paragraph.",\n'
        '  "edits": [\n'
        '    {"location": "Intro", "target": "A", "replacement": "A\\n\\nB"}\n'
        '  ]\n'
    )
    res2 = _parse_edit_output(truncated_json, "tokenrouter", "openai/gpt-5-mini")
    assert res2.reply == "Added UAV paragraph."
    assert len(res2.edits) == 1
    assert res2.edits[0].replacement == "A\n\nB"

    md_raw = "Here is a paragraph on solar panels:\n```latex\n\\section{Solar}\nSolar text.\n```"
    res3 = _parse_edit_output(md_raw, "local", "llama3.1:8b")
    assert len(res3.edits) == 1
    assert res3.edits[0].target == "__APPEND_BEFORE_END__"
    assert "\\section{Solar}" in res3.edits[0].replacement
