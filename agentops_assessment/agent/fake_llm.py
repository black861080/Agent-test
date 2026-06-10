from __future__ import annotations

import hashlib


class FakeLLM:
    """确定性的 LLM 替身。

    候选人不需要为本测评准备外部 API Key。凡是需要稳定模型响应或
    token 估算的地方，都可以使用这个类。
    """

    def __init__(self) -> None:
        self._last_prompt_tokens = 0
        self._last_completion_tokens = 0

    def complete(self, prompt: str) -> dict:
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]
        self._last_prompt_tokens = max(1, len(prompt.split()))
        self._last_completion_tokens = 24
        return {
            "text": f"fake-llm-response:{digest}",
            "prompt_tokens": self._last_prompt_tokens,
            "completion_tokens": self._last_completion_tokens,
        }

    @property
    def token_cost(self) -> int:
        return self._last_prompt_tokens + self._last_completion_tokens
