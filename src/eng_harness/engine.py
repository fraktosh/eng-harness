"""One run end to end: route, compile, consult the cache, call the model."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass

from eng_harness.adapters import BaseLLMAdapter, LLMRequest, LLMResponse, create_adapter
from eng_harness.config import Config, ProviderName
from eng_harness.core.budget import TokenBudgeter, Usage
from eng_harness.core.cache import DiskCache
from eng_harness.core.compiler import CompiledPrompt, PromptCompiler
from eng_harness.core.context import chunk, dedupe, with_context
from eng_harness.core.router import Router
from eng_harness.core.tokens import TokenCounter
from eng_harness.registry import Registry

DIGEST_SYSTEM = (
    "Condense this technical excerpt to at most 20% of its length. Keep every equation, "
    "numeric value with units, condition, method name, and citation key verbatim. "
    "Bullets only. Add nothing that is not in the excerpt."
)


@dataclass(frozen=True)
class RunResult:
    response: LLMResponse
    prompt: CompiledPrompt
    #: Tokens billed by this run; zero when the answer came from the disk cache.
    usage: Usage
    calls: int
    from_cache: bool
    warnings: tuple[str, ...]


class Engine:
    def __init__(
        self,
        config: Config,
        registry: Registry,
        provider: ProviderName | None = None,
        model: str | None = None,
        adapter: BaseLLMAdapter | None = None,
    ) -> None:
        self._config = config
        self._provider: ProviderName = provider or config.provider
        self._settings = config.provider_config(self._provider)
        if model:
            self._settings = self._settings.model_copy(update={"model": model})
        self._adapter = adapter
        self._registry = registry
        self._router = Router(registry)
        self.counter = TokenCounter()
        cache = config.cache
        self._cache = DiskCache(cache.dir, cache.ttl_days, cache.enabled)

    def compile(
        self, prompt: str, domain: str | None = None, skills: Sequence[str] = ()
    ) -> tuple[CompiledPrompt, TokenBudgeter]:
        """Route and build the system prompt without calling a model."""
        budgeter = TokenBudgeter(self._config.budget.on_exceed)
        compiler = PromptCompiler(
            self._registry, self.counter, budgeter, self._config.budget.max_system_tokens
        )
        return compiler.compile(self._router.route(prompt, domain, skills)), budgeter

    def run(
        self,
        prompt: str,
        domain: str | None = None,
        skills: Sequence[str] = (),
        context: Sequence[str] = (),
        digest: bool = False,
        max_output_tokens: int | None = None,
        effort: str | None = None,
    ) -> RunResult:
        compiled, budgeter = self.compile(prompt, domain, skills)
        limit = (
            max_output_tokens or self._settings.max_output_tokens or self._config.max_output_tokens
        )
        effort = effort or self._config.effort

        documents = dedupe(context)
        if digest:
            documents = [self._digest(d, limit, budgeter) for d in documents]
        request = LLMRequest(compiled.text, with_context(prompt, documents), limit, effort)
        response, from_cache = self._complete("response", request, budgeter)
        return RunResult(
            response,
            compiled,
            budgeter.usage,
            budgeter.calls,
            from_cache,
            tuple(budgeter.warnings),
        )

    def _digest(self, document: str, limit: int, budgeter: TokenBudgeter) -> str:
        """Condense a document chunk by chunk; each chunk is paid for only once."""
        parts: list[str] = []
        for piece in chunk(document, self.counter):
            request = LLMRequest(DIGEST_SYSTEM, piece, limit)
            response, _ = self._complete("chunk", request, budgeter)
            # An incomplete digest would silently lose content, so keep the original.
            parts.append(response.text if response.finish_reason == "stop" else piece)
        return "\n".join(parts)

    def _complete(
        self, namespace: str, request: LLMRequest, budgeter: TokenBudgeter
    ) -> tuple[LLMResponse, bool]:
        settings = {"api_key_env": None, "base_url": None, "max_output_tokens": None}
        request_key = asdict(request)
        if not request.tools:
            request_key.pop("tools")
        key = DiskCache.key(
            provider=self._provider,
            settings=settings | self._settings.model_dump(exclude_none=True),
            request=request_key,
        )
        if hit := self._cache.get(namespace, key):
            return LLMResponse(**{**hit, "usage": Usage(**hit["usage"])}), True
        if self._adapter is None:
            self._adapter = create_adapter(self._provider, self._settings)
        response = self._adapter.complete(request)
        budgeter.record(response.usage)
        if response.finish_reason == "stop" and response.text and not response.tool_proposals:
            cached = asdict(response)
            cached.pop("tool_proposals")
            self._cache.put(namespace, key, cached)
        return response, False
