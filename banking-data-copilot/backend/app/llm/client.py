"""LLM provider abstraction with structured output, usage tracking, rate limits and a daily token budget.

No provider, key or model configured means demo mode: `available` is False and nothing is sent anywhere.
"""
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Any provider problem. Callers fall back to the deterministic path."""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


class Provider(Protocol):
    def parse(self, system: str, user: str, schema: type[T]) -> tuple[T, Usage]: ...


class AnthropicProvider:
    def __init__(self, s: Settings):
        import anthropic
        self.sdk, self.s = anthropic, s
        self.client = anthropic.Anthropic(api_key=s.anthropic_api_key, timeout=s.llm_timeout_seconds)

    def parse(self, system, user, schema):
        a = self.sdk
        try:
            r = self.client.messages.parse(
                model=self.s.llm_model, max_tokens=self.s.llm_max_tokens, output_format=schema,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}])
        except a.AuthenticationError as e:
            raise LLMError("The API key was rejected.") from e
        except a.NotFoundError as e:
            raise LLMError("The configured model was not found.") from e
        except a.RateLimitError as e:
            raise LLMError("The provider's rate limit was reached.") from e
        except a.APIStatusError as e:
            raise LLMError(f"The provider returned HTTP {e.status_code}.") from e
        except a.APIConnectionError as e:
            raise LLMError("The provider could not be reached.") from e
        except (ValidationError, ValueError) as e:
            raise LLMError("The model returned output that does not match the schema.") from e
        usage = Usage(r.usage.input_tokens + (r.usage.cache_creation_input_tokens or 0) + (r.usage.cache_read_input_tokens or 0), r.usage.output_tokens)
        if r.stop_reason != "end_turn" or r.parsed_output is None:
            raise LLMError(f"The model gave no usable output ({r.stop_reason}).")
        return r.parsed_output, usage


class OpenAIProvider:
    def __init__(self, s: Settings):
        import openai
        self.sdk, self.s = openai, s
        self.client = openai.OpenAI(api_key=s.openai_api_key, base_url=s.openai_base_url or None, timeout=s.llm_timeout_seconds)

    def parse(self, system, user, schema):
        o = self.sdk
        try:
            r = self.client.chat.completions.parse(
                model=self.s.llm_model, max_completion_tokens=self.s.llm_max_tokens, response_format=schema,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        except o.AuthenticationError as e:
            raise LLMError("The API key was rejected.") from e
        except o.RateLimitError as e:
            raise LLMError("The provider's rate limit was reached.") from e
        except o.APIStatusError as e:
            raise LLMError(f"The provider returned HTTP {e.status_code}.") from e
        except o.APIConnectionError as e:
            raise LLMError("The provider could not be reached.") from e
        except (o.LengthFinishReasonError, o.ContentFilterFinishReasonError, ValidationError, ValueError) as e:
            raise LLMError("The model gave no usable output.") from e
        msg = r.choices[0].message
        if msg.parsed is None:
            raise LLMError("The model declined to answer.")
        return msg.parsed, Usage(r.usage.prompt_tokens, r.usage.completion_tokens) if r.usage else Usage()


PROVIDERS = {"anthropic": (AnthropicProvider, "anthropic_api_key"), "openai": (OpenAIProvider, "openai_api_key")}


class LLM:
    """Front door used by the agents. Enforces limits and records every call."""

    def __init__(self, settings: Settings | None = None, provider: Provider | None = None, recorder=None):
        self.s = settings or get_settings()
        self.recorder = recorder
        self.provider, self.reason = provider, ""
        self._calls: deque[float] = deque()
        self._day, self._day_tokens = "", 0
        self._lock = threading.Lock()
        if provider is None:
            self._configure()

    def _configure(self):
        name = self.s.llm_provider.lower()
        if not name:
            self.reason = "No LLM provider is configured."
        elif name not in PROVIDERS:
            self.reason = f"Unknown LLM provider '{name}'."
        elif not getattr(self.s, PROVIDERS[name][1]):
            self.reason = f"{PROVIDERS[name][1].upper()} is not set."
        elif not self.s.llm_model:
            self.reason = "LLM_MODEL is not set."
        else:
            try:
                self.provider = PROVIDERS[name][0](self.s)
            except Exception as exc:
                log.exception("LLM provider failed to start")
                self.reason = f"The LLM provider failed to start: {type(exc).__name__}."

    @property
    def available(self) -> bool:
        return self.provider is not None

    def status(self) -> dict:
        return {"mode": "llm" if self.available else "demo", "provider": self.s.llm_provider if self.available else None,
                "model": self.s.llm_model if self.available else None, "strategy": self.s.llm_strategy if self.available else "rules", "reason": self.reason or None}

    def cost(self, u: Usage) -> float | None:
        i, o = self.s.llm_price_input_per_mtok, self.s.llm_price_output_per_mtok
        return None if i is None or o is None else round((u.input_tokens * i + u.output_tokens * o) / 1e6, 6)

    def _admit(self):
        with self._lock:
            now, day = time.time(), time.strftime("%Y-%m-%d", time.gmtime())
            if day != self._day:
                self._day, self._day_tokens = day, 0
            while self._calls and self._calls[0] < now - 60:
                self._calls.popleft()
            if len(self._calls) >= self.s.llm_calls_per_minute:
                raise LLMError("The local limit on LLM calls per minute was reached.")
            if self._day_tokens >= self.s.llm_daily_token_budget:
                raise LLMError("The daily LLM token budget is used up.")
            self._calls.append(now)

    def ask(self, purpose: str, system: str, user: str, schema: type[T], user_id: str = "") -> tuple[T, dict]:
        if not self.available:
            raise LLMError(self.reason)
        self._admit()
        usage, ok = Usage(), False
        try:
            out, usage = self.provider.parse(system, user, schema)
            ok = True
        except LLMError:
            raise
        except Exception as exc:
            log.exception("Unexpected LLM failure")
            raise LLMError(f"Unexpected {type(exc).__name__} from the LLM provider.") from exc
        finally:
            with self._lock:
                self._day_tokens += usage.input_tokens + usage.output_tokens
            if self.recorder:
                self.recorder(user_id=user_id, provider=self.s.llm_provider, model=self.s.llm_model, purpose=purpose,
                              input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, cost_usd=self.cost(usage), ok=ok)
        return out, {"purpose": purpose, "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens, "cost_usd": self.cost(usage)}
