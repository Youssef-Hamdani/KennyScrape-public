"""OpenAI-compatible DeepSeek chat backend for agent workflows."""

import os
from pathlib import Path

from .llm import LLM

try:
    import requests
except ModuleNotFoundError:  # pragma: no cover - exercised only without requests installed
    requests = None


DEEPSEEK_API_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"


class DeepSeekLLM(LLM):
    """OpenAI-compatible DeepSeek chat client.

    AgentRunner calls Chat(messages) and immediately json.loads() the return
    value, so Chat must return a raw JSON string. We request the API's
    json_object response format and defensively strip code fences so the
    agent loop always receives parseable JSON.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        base_url: str = DEEPSEEK_API_BASE_URL,
        temperature: float = 0.0,
        timeout_seconds: float = 60.0,
        force_json: bool = True,
    ) -> None:
        resolved_api_key = (
            api_key
            or os.getenv("DEEPSEEK_API_KEY")
            or _load_env_value("DEEPSEEK_API_KEY")
        )
        if not resolved_api_key:
            raise ValueError(
                "Missing DeepSeek API key. Set DEEPSEEK_API_KEY or pass api_key explicitly."
            )
        if requests is None:
            raise RuntimeError(
                "DeepSeekLLM requires the optional 'requests' dependency. Install it with 'pip install requests'."
            )
        self.api_key = resolved_api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.temperature = temperature
        self.timeout_seconds = timeout_seconds
        self.force_json = force_json
        self.session = requests.Session()

    # Send chat messages and return JSON-ready assistant content.
    def Chat(self, messages) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if self.force_json:
            payload["response_format"] = {"type": "json_object"}

        response = self.session.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
        content = body["choices"][0]["message"]["content"]
        return _strip_code_fences(content)


# Remove markdown fences when a model wraps JSON despite JSON mode.
def _strip_code_fences(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        # Drop the opening fence (optionally ```json) and the trailing fence.
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


# Load a single key from the repository .env file as a local fallback.
def _load_env_value(key: str) -> str | None:
    # src/agent/llm/deepseek.py -> repo root is parents[3].
    env_path = Path(__file__).resolve().parents[3] / ".env"
    if not env_path.exists():
        return None
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        env_key, value = line.split("=", 1)
        if env_key.strip() != key:
            continue
        normalized_value = value.strip().strip("'").strip('"')
        if normalized_value:
            os.environ.setdefault(key, normalized_value)
            return normalized_value
    return None
