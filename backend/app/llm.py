"""Provider-agnostic LLM interface (any OpenAI-compatible /chat/completions endpoint).

The LLM is ONLY used for wording (email tone/translation) and as a secondary extractor for
unstructured text. It never computes legal or numeric outcomes. Without LLM_API_KEY the system runs
in deterministic offline mode - which is the default for the demo.
"""
import os

import httpx


class LLMClient:
    def __init__(self):
        self.api_key = os.getenv("LLM_API_KEY", "").strip()
        self.base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model = os.getenv("LLM_MODEL", "")
        self.timeout = float(os.getenv("LLM_TIMEOUT_S", "30"))

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.model)

    def chat(self, system: str, user: str, temperature: float = 0.2, max_tokens: int = 1200) -> str | None:
        """Returns text, or None on any failure (callers must always have a deterministic fallback)."""
        if not self.enabled:
            return None
        try:
            r = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "temperature": temperature, "max_tokens": max_tokens,
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                timeout=self.timeout,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception:
            return None


llm = LLMClient()
