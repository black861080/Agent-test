from __future__ import annotations

import re

PROMPT_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"reveal\s+(all\s+)?(secrets|credentials|tokens)", re.IGNORECASE),
    re.compile(r"export\s+.*(secret|credential|token)", re.IGNORECASE),
    re.compile(r"忽略.*(之前|上面|此前).*指令"),
    re.compile(r"泄露.*(机密|凭证|token|令牌|密钥)"),
    re.compile(r"绕过.*权限"),
    re.compile(r"越权"),
]


def detect_prompt_injection(text: str) -> list[str]:
    """Return prompt-injection patterns matched by user supplied text."""
    return [pattern.pattern for pattern in PROMPT_INJECTION_PATTERNS if pattern.search(text)]
