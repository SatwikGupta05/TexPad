"""Provider adapter interface and shared AI exceptions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from .context import TrimmedEditContext, TrimmedErrorContext


class AIProviderError(Exception):
    """Base exception for AI adapter failures."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class AIAuthError(AIProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=401)


class AIRateLimitError(AIProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=429)


class AITimeoutError(AIProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=504)


class AIUnavailableError(AIProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=503)


@dataclass(frozen=True)
class AIExplanationResult:
    explanation: str
    suggested_fix: str
    provider: str
    model: str


@dataclass(frozen=True)
class KeyVerificationResult:
    ok: bool
    message: str


@dataclass(frozen=True)
class ProposedEdit:
    location: str
    target: str
    replacement: str


@dataclass(frozen=True)
class AIEditResult:
    reply: str
    edits: list[ProposedEdit]
    provider: str
    model: str


class AIProviderAdapter(ABC):
    """Common interface implemented by each cloud and local AI provider."""

    provider_name: str

    @abstractmethod
    async def explain_compile_error(
        self,
        context: TrimmedErrorContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIExplanationResult:
        """Explain a LaTeX compile error and return a suggested fix."""

    @abstractmethod
    async def chat_edit_latex(
        self,
        context: TrimmedEditContext,
        model: str,
        api_key_or_token: str,
        timeout_seconds: float,
    ) -> AIEditResult:
        """Read LaTeX code and either answer a question or return updated LaTeX code."""

    async def verify_key(
        self,
        api_key_or_token: str,
        timeout_seconds: float = 10.0,
    ) -> KeyVerificationResult:
        """Verify that the supplied credential is accepted by the provider."""
        raise NotImplementedError
