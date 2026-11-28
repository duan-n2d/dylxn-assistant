from collections.abc import Iterator

from de_assistant import cloudflare


class CloudflareLLM:
    """Workers AI over the REST API (no streaming; yields the full answer once)."""

    def __init__(self, model: str, max_tokens: int = 512) -> None:
        self.model = model
        self.max_tokens = max_tokens

    def generate(self, prompt: str, system: str | None = None) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return cloudflare.chat(messages, model=self.model, max_tokens=self.max_tokens)

    def stream_generate(self, prompt: str, system: str | None = None) -> Iterator[str]:
        yield self.generate(prompt, system)
