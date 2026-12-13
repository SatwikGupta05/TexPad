"""Context extraction, error log trimming, and per-model token budgeting."""

from __future__ import annotations

import re
from dataclasses import dataclass


# Conservative context window limits (total tokens) per cloud model
CLOUD_MODEL_LIMITS: dict[str, int] = {
    # OpenAI
    "gpt-4o-mini": 128_000,
    "gpt-4o": 128_000,
    "gpt-4.1-mini": 128_000,
    "gpt-4.1": 128_000,
    # Anthropic
    "claude-3-5-haiku-latest": 200_000,
    "claude-3-5-sonnet-latest": 200_000,
    "claude-sonnet-4-0": 200_000,
    # Gemini
    "gemini-2.5-flash": 128_000,
    "gemini-2.5-pro": 128_000,
    # TokenRouter routed models
    "openai/gpt-5-mini": 128_000,
    "openai/gpt-4o-mini": 128_000,
    "anthropic/claude-3-5-sonnet-latest": 200_000,
    "google/gemini-2.5-flash": 128_000,
}

DEFAULT_CLOUD_LIMIT = 32_000
_SECTION_RE = re.compile(
    r"^\s*\\(?:part|chapter|section|subsection|subsubsection|begin\{document\})"
)


@dataclass(frozen=True)
class TrimmedErrorContext:
    section_excerpt: str
    trimmed_error: str
    estimated_input_tokens: int
    context_limit_tokens: int
    reserved_output_tokens: int
    was_trimmed: bool


@dataclass(frozen=True)
class TrimmedEditContext:
    file_path: str
    file_content: str
    project_files_summary: str
    user_instruction: str
    chat_history_text: str
    include_system_prompt: bool
    estimated_input_tokens: int
    context_limit_tokens: int
    reserved_output_tokens: int
    was_trimmed: bool


def estimate_tokens(text: str) -> int:
    """Rough conservative token estimate (~3.5 chars per token for LaTeX/code)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 3)


def get_cloud_model_limit(model: str) -> int:
    """Return configured context limit for a cloud model."""
    return CLOUD_MODEL_LIMITS.get(model, DEFAULT_CLOUD_LIMIT)


def extract_current_section(source: str, error_line: int | None) -> tuple[str, int]:
    """Extract the enclosing LaTeX section around error_line with line numbers."""
    lines = source.splitlines()
    if not lines:
        return "", 1

    total = len(lines)
    target_idx = (
        max(0, min(error_line - 1, total - 1)) if error_line is not None else 0
    )

    # Search backward for nearest section boundary
    start_idx = max(0, target_idx - 40)
    for idx in range(target_idx, -1, -1):
        if _SECTION_RE.match(lines[idx]):
            start_idx = idx
            break

    # Search forward for next section boundary (capped)
    end_idx = min(total, target_idx + 41)
    for idx in range(target_idx + 1, min(total, target_idx + 80)):
        if _SECTION_RE.match(lines[idx]):
            end_idx = idx
            break

    # Ensure target line is always inside [start_idx, end_idx)
    if target_idx < start_idx:
        start_idx = max(0, target_idx - 10)
    if target_idx >= end_idx:
        end_idx = min(total, target_idx + 15)

    numbered = [
        f"{i + 1}: {lines[i]}" for i in range(start_idx, end_idx)
    ]
    return "\n".join(numbered), start_idx + 1


def _truncate_to_token_budget(text: str, max_tokens: int) -> tuple[str, bool]:
    if max_tokens <= 0:
        return "", bool(text)
    max_chars = max_tokens * 3
    if len(text) <= max_chars:
        return text, False
    if max_chars <= 32:
        return text[:max_chars], True
    return text[: max_chars - 16].rstrip() + "\n... [trimmed]", True


def build_trimmed_error_context(
    source: str,
    file_name: str,
    error_line: int | None,
    error_message: str,
    context_limit_tokens: int,
) -> TrimmedErrorContext:
    """Build a prompt context fitted to context_limit_tokens with room reserved for output."""
    safe_limit = max(256, context_limit_tokens)
    # Reserve room for model response (at least 160 tokens, up to 1024 tokens)
    reserved_output = min(1024, max(160, safe_limit // 4))
    # Reserve ~140 tokens for system instructions + prompt scaffolding
    instruction_overhead = min(140, safe_limit // 5)
    available_for_payload = max(80, safe_limit - reserved_output - instruction_overhead)

    error_budget = max(40, min(220, available_for_payload // 3))
    section_budget = max(40, available_for_payload - error_budget)

    raw_error = f"File: {file_name}\nLine: {error_line if error_line is not None else 'unknown'}\nError: {error_message.strip()}"
    trimmed_error, err_was_trimmed = _truncate_to_token_budget(raw_error, error_budget)

    section_text, _ = extract_current_section(source, error_line)
    trimmed_section, sec_was_trimmed = _truncate_to_token_budget(
        section_text, section_budget
    )

    # If the context is tight and error_line is known, center tightly around error_line
    if sec_was_trimmed and error_line is not None:
        lines = source.splitlines()
        idx = max(0, min(error_line - 1, len(lines) - 1))
        lo = max(0, idx - 6)
        hi = min(len(lines), idx + 7)
        centered = "\n".join(f"{i + 1}: {lines[i]}" for i in range(lo, hi))
        trimmed_section, _ = _truncate_to_token_budget(centered, section_budget)

    est_tokens = (
        instruction_overhead
        + estimate_tokens(trimmed_error)
        + estimate_tokens(trimmed_section)
    )
    return TrimmedErrorContext(
        section_excerpt=trimmed_section,
        trimmed_error=trimmed_error,
        estimated_input_tokens=est_tokens,
        context_limit_tokens=safe_limit,
        reserved_output_tokens=reserved_output,
        was_trimmed=err_was_trimmed or sec_was_trimmed,
    )


def build_trimmed_edit_context(
    file_path: str,
    source: str,
    project_paths: list[str],
    user_instruction: str,
    history: list[tuple[str, str]],
    context_limit_tokens: int,
    include_system_prompt: bool | None = None,
) -> TrimmedEditContext:
    """Fit the current LaTeX file, project file list, and chat instruction within token budget."""
    safe_limit = max(512, context_limit_tokens)
    send_sys = (len(history) == 0) if include_system_prompt is None else include_system_prompt
    reserved_output = min(4096, max(256, safe_limit // 3))
    instruction_overhead = 260 if send_sys else 45
    available = max(120, safe_limit - reserved_output - instruction_overhead)

    instr_budget = max(40, min(300, available // 3))
    trimmed_instr, instr_trimmed = _truncate_to_token_budget(
        user_instruction.strip(), instr_budget
    )

    files_summary_raw = ", ".join(project_paths[:40]) if project_paths else file_path
    files_budget = min(120, max(25, available // 8))
    files_summary, files_trimmed = _truncate_to_token_budget(
        files_summary_raw, files_budget
    )

    # Keep the most recent turns that fit a small history budget
    history_budget = min(300, max(0, available // 6))
    history_lines: list[str] = []
    used_hist_tokens = 0
    for role, msg in reversed(history[-6:]):
        line = f"{role}: {msg.strip()}"
        t = estimate_tokens(line)
        if used_hist_tokens + t > history_budget:
            break
        history_lines.append(line)
        used_hist_tokens += t
    history_lines.reverse()
    chat_history_text = "\n".join(history_lines)

    code_budget = max(
        60,
        available
        - estimate_tokens(trimmed_instr)
        - estimate_tokens(files_summary)
        - used_hist_tokens,
    )
    trimmed_source, code_trimmed = _truncate_to_token_budget(source, code_budget)

    est_tokens = (
        instruction_overhead
        + estimate_tokens(trimmed_instr)
        + estimate_tokens(files_summary)
        + used_hist_tokens
        + estimate_tokens(trimmed_source)
    )
    return TrimmedEditContext(
        file_path=file_path,
        file_content=trimmed_source,
        project_files_summary=files_summary,
        user_instruction=trimmed_instr,
        chat_history_text=chat_history_text,
        include_system_prompt=send_sys,
        estimated_input_tokens=est_tokens,
        context_limit_tokens=safe_limit,
        reserved_output_tokens=reserved_output,
        was_trimmed=instr_trimmed or files_trimmed or code_trimmed,
    )
