"""Stage 3 model boundary: text proposals only, never executable authority."""

import json
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class ModelError(Exception):
    """Transport or provider-response failure, distinct from invalid semantic intent."""

    def __init__(self, message, *, category="model_protocol"):
        super().__init__(message)
        self.category = category


class ModelProvider(Protocol):
    def propose(self, messages: tuple[dict[str, str], ...]) -> str: ...


class ScriptedProvider:
    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.call_count = 0

    def propose(self, messages: tuple[dict[str, str], ...]) -> str:
        self.call_count += 1
        self.last_completion = {"finish_reason": "scripted"}
        if not self.responses:
            raise ModelError("Scripted provider exhausted")
        return self.responses.pop(0)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class OpenAICompatibleProvider:
    """One bounded non-streaming chat-completions call; no vendor SDK or fallback."""

    def __init__(self, base_url: str, model: str, *, api_key: str = "", timeout: float = 30,
                 max_bytes: int = 65536, max_tokens: int = 4096, protected_secrets: tuple[str, ...] = ()):
        parts = urlsplit(base_url)
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username
                or parts.password or parts.query or parts.fragment or not model
                or timeout <= 0 or max_bytes < 1 or type(max_tokens) is not int or max_tokens < 1):
            raise ValueError("Invalid model provider configuration")
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.api_key = api_key
        self._protected_secrets = (api_key, *protected_secrets)
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_tokens = max_tokens
        self.call_count = 0
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def propose(self, messages: tuple[dict[str, str], ...]) -> str:
        self.last_completion = {"finish_reason": "not_reported", "output_limit": self.max_tokens}
        body = json.dumps({"model": self.model, "messages": messages, "temperature": 0,
                           "max_tokens": self.max_tokens, "stream": False}, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "Accept-Encoding": "identity"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = Request(self.url, data=body, headers=headers, method="POST")
        self.call_count += 1
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                if response.status != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                    raise ModelError("Model HTTP or encoding failure")
                raw = response.read(self.max_bytes + 1)
                if len(raw) > self.max_bytes:
                    raise ModelError("Model response byte limit exceeded")
            data = json.loads(raw)
            choice = data["choices"][0]
            if type(choice) is not dict:
                raise ValueError("Invalid model choice")
            finish = choice.get("finish_reason")
            self.last_completion["finish_reason"] = (finish if finish in ("stop", "length", "content_filter", "tool_calls", "function_call")
                                                       else "not_reported" if finish is None else "other")
            usage = data.get("usage", {})
            if type(usage) is dict:
                for name in ("prompt_tokens", "completion_tokens"):
                    if type(usage.get(name)) is int and 0 <= usage[name] <= 10**9:
                        self.last_completion[name] = usage[name]
                details = usage.get("completion_tokens_details", {})
                if type(details) is dict and type(details.get("reasoning_tokens")) is int and 0 <= details["reasoning_tokens"] <= 10**9:
                    self.last_completion["reasoning_tokens"] = details["reasoning_tokens"]
            if choice.get("finish_reason") == "length":
                raise ModelError("Model generation reached its token limit; the incomplete proposal was not accepted. No SPARQL was executed.",
                                 category="model_truncated")
            content = choice["message"]["content"]
            if type(content) is not str or not content.strip():
                raise ValueError("Missing model message text")
            if any(secret and secret in content for secret in self._protected_secrets):
                raise ModelError("Model response contains a configured secret")
            return content
        except HTTPError as error:
            raise ModelError("Model HTTP failure", category="model_protocol") from error
        except (URLError, TimeoutError, OSError) as error:
            raise ModelError("Model endpoint unreachable", category="model_unreachable") from error
        except (UnicodeError, ValueError,
                KeyError, IndexError, TypeError) as error:
            raise ModelError("Model response/protocol failure") from error
