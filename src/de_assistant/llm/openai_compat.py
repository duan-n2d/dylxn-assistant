import json
from collections.abc import Iterator

import httpx


class OpenAICompatLLM:
    """Chat-completions client for any OpenAI-compatible endpoint (Gemini, Groq, OpenRouter...)."""

    def __init__(
        self,
        model: str,
        base_url: str,
        api_key: str,
        timeout: float = 60.0,
        max_tokens: int = 512,
    ) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_tokens = max_tokens

    def _payload(self, prompt: str, system: str | None, stream: bool) -> dict:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return {
            "model": self.model,
            "messages": messages,
            "max_tokens": self.max_tokens,
            "stream": stream,
        }

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    def generate(self, prompt: str, system: str | None = None) -> str:
        response = httpx.post(
            f"{self.base_url}/chat/completions",
            json=self._payload(prompt, system, stream=False),
            headers=self._headers,
            timeout=self.timeout,
        )
        response.raise_for_status()
        choice = response.json()["choices"][0]
        if choice.get("finish_reason") not in (None, "stop"):
            raise RuntimeError("Incomplete generation")
        return choice["message"]["content"] or ""

    def stream_generate(self, prompt: str, system: str | None = None) -> Iterator[str]:
        with httpx.stream(
            "POST",
            f"{self.base_url}/chat/completions",
            json=self._payload(prompt, system, stream=True),
            headers=self._headers,
            timeout=self.timeout,
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    choices = json.loads(data).get("choices") or [{}]
                except json.JSONDecodeError:
                    continue
                chunk = choices[0].get("delta", {}).get("content")
                if chunk:
                    yield chunk
