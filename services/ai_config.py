# Part of Hospital Management. See LICENSE file for full copyright and licensing details.
"""Configuration loader for the Hospital AI Assistant (Gemini + LangGraph).

Never hardcodes, prints, logs, or exposes API keys in exception messages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import load_dotenv


DEFAULT_GEMINI_MODEL = 'gemini-3.5-flash-lite'
DEFAULT_TIMEOUT_SECONDS = 30
MIN_TIMEOUT_SECONDS = 5
MAX_TIMEOUT_SECONDS = 120
DEFAULT_MAX_STEPS = 8
MIN_MAX_STEPS = 2
MAX_MAX_STEPS = 15

_PLACEHOLDER_KEYS = frozenset({
    '',
    'GEMINI_API_KEY',
    'YOUR_API_KEY',
    'YOUR_GEMINI_API_KEY',
    'REPLACE_ME',
})

_MODULE_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_ENV_PATH = _MODULE_ROOT / '.env'


class AIConfigurationError(RuntimeError):
    """Raised when AI assistant configuration is missing or invalid."""


@dataclass(frozen=True)
class AIConfig:
    """Validated runtime configuration for Gemini and LangGraph."""

    api_key: str = field(repr=False)
    model: str = DEFAULT_GEMINI_MODEL
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    max_steps: int = DEFAULT_MAX_STEPS

    def __repr__(self) -> str:
        return (
            f"AIConfig(api_key='***', model={self.model!r}, "
            f'timeout_seconds={self.timeout_seconds}, max_steps={self.max_steps})'
        )


def _parse_bounded_int(
    raw_value: str | None,
    default: int,
    minimum: int,
    maximum: int,
    var_name: str,
) -> int:
    if raw_value is None or not raw_value.strip():
        return default
    try:
        parsed = int(raw_value.strip())
    except ValueError as exc:
        raise AIConfigurationError(
            f'Environment variable {var_name} must be an integer.'
        ) from exc
    return max(minimum, min(parsed, maximum))


def load_ai_config(env_path: Path | None = None) -> AIConfig:
    """Load and validate Gemini settings from `.env` and process environment.

    Existing process environment variables take precedence (`override=False`).
    """
    dotenv_target = env_path if env_path is not None else _DEFAULT_ENV_PATH
    if dotenv_target.is_file():
        load_dotenv(dotenv_path=dotenv_target, override=False)

    api_key = (os.environ.get('GEMINI_API_KEY') or '').strip()
    if api_key in _PLACEHOLDER_KEYS:
        raise AIConfigurationError(
            'Gemini API key is not configured. Set GEMINI_API_KEY in the '
            'module .env file or server environment and restart Odoo.'
        )

    model = (os.environ.get('GEMINI_MODEL') or DEFAULT_GEMINI_MODEL).strip()
    if not model:
        model = DEFAULT_GEMINI_MODEL

    timeout_seconds = _parse_bounded_int(
        os.environ.get('GEMINI_TIMEOUT_SECONDS'),
        DEFAULT_TIMEOUT_SECONDS,
        MIN_TIMEOUT_SECONDS,
        MAX_TIMEOUT_SECONDS,
        'GEMINI_TIMEOUT_SECONDS',
    )
    max_steps = _parse_bounded_int(
        os.environ.get('AI_MAX_STEPS'),
        DEFAULT_MAX_STEPS,
        MIN_MAX_STEPS,
        MAX_MAX_STEPS,
        'AI_MAX_STEPS',
    )

    return AIConfig(
        api_key=api_key,
        model=model,
        timeout_seconds=timeout_seconds,
        max_steps=max_steps,
    )
