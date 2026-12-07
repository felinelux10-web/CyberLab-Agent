"""
CyberLab LLM Gateway
P08 — Canonical Gateway Execution Boundary
"""

from dataclasses import replace
from time import monotonic

from lab_v4_dev.llm.provider_registry import (
    get_provider,
    is_provider_available,
)
from lab_v4_dev.config.provider_config import is_provider_enabled
from lab_v4_dev.dni.privacy_engine import PrivacyEngine
from lab_v4_dev.llm.model_router import route
from lab_v4_dev.config.provider_config import (
    get_active_provider,
    get_fallback_provider,
    get_timeout,
)
from lab_v4_dev.llm.contracts import (
    LLMRequest,
    LLMResponse,
    LLMError,
)
from lab_v4_dev.core.turn_control import current_turn_control

CHAIN = ["openrouter", "gemini", "groq", "local", "dummy"]

privacy = PrivacyEngine()



def _normalize_error(exc, provider, model=None):
    """
    Convert provider exceptions into the canonical LLMError contract.
    """

    if isinstance(exc, TimeoutError):
        return LLMError(
            code="TIMEOUT",
            message=str(exc) or "Provider timeout",
            provider=provider,
            retryable=True,
            timeout=True,
        )

    return LLMError(
        code="PROVIDER_EXCEPTION",
        message=str(exc) or "Provider execution failed",
        provider=provider,
        retryable=False,
        timeout=False,
    )


def _provider_chain(active, fallback):
    """Use only the selected provider and the explicitly configured fallback.

    Do not silently rotate through every configured online provider. A provider
    change must be an explicit configuration decision, not an implicit retry.
    """
    providers = []

    if active in CHAIN:
        providers.append(active)

    if fallback in CHAIN and fallback not in providers:
        providers.append(fallback)

    return providers


def _prepare_request(
    prompt,
    system=None,
    max_tokens=800,
    model=None,
    temperature=0.3,
    timeout_ms=None,
):
    inspection = privacy.inspect(prompt)
    system_inspection = privacy.inspect(system) if system else {
        "sanitized": system,
        "allow_external": True,
    }
    sanitized = privacy.sanitize(inspection.get("sanitized", prompt))
    sanitized_system = privacy.sanitize(system_inspection.get("sanitized", system))

    return LLMRequest(
        prompt=sanitized,
        system=sanitized_system,
        max_tokens=max_tokens,
        model=model,
        temperature=temperature,
        timeout_ms=timeout_ms,
    )


def _privacy_decision(prompt, system=None) -> dict:
    """Inspect every provider-bound text before routing or external I/O."""
    prompt_result = privacy.inspect(prompt)
    system_result = privacy.inspect(system) if system else {
        "allow_external": True,
        "privacy_level": "public",
        "reasons": [],
        "redactions": [],
    }
    allow_external = bool(
        prompt_result.get("allow_external", True)
        and system_result.get("allow_external", True)
    )
    levels = {prompt_result.get("privacy_level"), system_result.get("privacy_level")}
    return {
        "allow_external": allow_external,
        "privacy_level": "blocked" if not allow_external else (
            "sensitive" if "sensitive" in levels else "public"
        ),
        "prompt": prompt_result,
        "system": system_result,
    }


def _privacy_blocked_response(decision) -> dict:
    return {
        "status": "error",
        "text": "تم حجب الطلب محليًا لأن محتواه يتضمن سرًا تقنيًا لا يُسمح بإرساله إلى مزود خارجي.",
        "provider_used": "gateway",
        "provider": "gateway",
        "model": None,
        "tokens": 0,
        "fallback_used": False,
        "provider_chain": [],
        "error": {
            "code": "PRIVACY_EXTERNAL_BLOCKED",
            "message": "Privacy policy denied external provider routing",
        },
        "metadata": {"privacy": decision},
    }


def _response_to_dict(resp: LLMResponse) -> dict:
    """Normalize LLMResponse dataclass into a plain dict that callers expect.

    This adapter keeps the gateway's internal contract (LLMResponse) but
    exposes a stable dict interface to the rest of the codebase where many
    callers use dict-like access (result.get(...)).
    """
    metadata = dict(resp.metadata or {})
    out = {
        "status": resp.status,
        "text": resp.text or "",
        "provider_used": resp.provider,
        "provider": resp.provider,
        "model": resp.model,
        "tokens": int(resp.tokens or 0),
        "fallback_used": bool(getattr(resp, "fallback_used", False)),
        "metadata": metadata,
        "provider_chain": metadata.get("provider_chain", []),
        "error": None,
    }

    if getattr(resp, "error", None):
        err = resp.error
        out["error"] = {
            "code": getattr(err, "code", None),
            "message": getattr(err, "message", str(err)),
            "provider": getattr(err, "provider", None),
            "retryable": getattr(err, "retryable", False),
            "timeout": getattr(err, "timeout", False),
            "details": getattr(err, "details", None),
        }

    return out


def _resolve_timeout_ms(timeout_ms):
    """Resolve one positive, bounded timeout from the explicit request or config."""
    value = get_timeout() if timeout_ms is None else timeout_ms
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("provider timeout_ms must be a positive integer")
    return value


def _turn_control_response(status, providers=None):
    if status == "budget_exhausted":
        return {
            "status": "budget_exhausted",
            "text": "انتهت ميزانية زمن أو تكرار الطلب قبل اكتماله.",
            "provider_used": None,
            "provider_chain": list(providers or []),
            "error": {"code": "TURN_BUDGET_EXHAUSTED", "message": "Turn time or iteration budget exhausted"},
        }
    return {
        "status": "aborted",
        "text": "تم إلغاء الطلب أثناء انتظار المزود.",
        "provider_used": None,
        "provider_chain": list(providers or []),
        "error": {"code": "TURN_ABORTED", "message": "Turn cancellation requested"},
    }


def _resume_model_wait(control, providers=None):
    if control is None:
        return None
    if control.cancelled:
        return _turn_control_response("aborted", providers)
    if not control.resume():
        return _turn_control_response(
            "budget_exhausted" if control.budget_exhausted else "aborted",
            providers,
        )
    return None


def ask(
    prompt,
    system=None,
    max_tokens=800,
    model=None,
    temperature=0.3,
    routing_text=None,
    timeout_ms=None,
    provider_allowed: bool = False,
):
    """
    Canonical Gateway entry point.

    Responsibilities:
        1. Privacy preprocessing
        2. Provider selection
        3. Centralized fallback ordering
        4. Provider execution through LLMRequest
        5. Canonical LLMResponse return (adapted to dict for callers)

    Provider-specific implementation details must not escape here.
    """

    privacy_decision = _privacy_decision(prompt, system)
    if not privacy_decision["allow_external"]:
        return _privacy_blocked_response(privacy_decision)

    control = current_turn_control()
    if control is not None and control.cancelled:
        return {
            "status": "aborted",
            "text": "تم إلغاء الطلب قبل استدعاء المزود.",
            "provider_used": None,
            "provider_chain": [],
            "error": {"code": "TURN_ABORTED", "message": "Turn cancellation requested"},
        }

    if not provider_allowed:
        return {
            "status": "error",
            "text": "تم منع استدعاء المزود لأن RouteDecision لم يمنح الإذن.",
            "provider_used": None,
            "provider_chain": [],
            "error": {"code": "ROUTE_PROVIDER_DENIED", "message": "provider_allowed is false"},
        }

    try:
        timeout_ms = _resolve_timeout_ms(timeout_ms)
        if control is not None:
            remaining_ms = control.remaining_ms()
            if remaining_ms < 1:
                return _turn_control_response("budget_exhausted")
            timeout_ms = min(timeout_ms, remaining_ms)
    except (TypeError, ValueError) as exc:
        return {
            "status": "error",
            "text": "تعذر بدء الطلب لأن مهلة المزود غير صالحة.",
            "provider_used": "gateway",
            "provider_chain": [],
            "error": {
                "code": "INVALID_PROVIDER_TIMEOUT",
                "message": str(exc),
            },
        }

    request = _prepare_request(
        prompt=prompt,
        system=system,
        max_tokens=max_tokens,
        model=model,
        temperature=temperature,
        timeout_ms=timeout_ms,
    )

    decision = route(routing_text or request.prompt)

    active = decision.provider or get_active_provider()
    fallback = get_fallback_provider()

    providers = _provider_chain(active, fallback)
    if control is not None and not control.begin_wait("waiting_for_model"):
        return _turn_control_response(
            "budget_exhausted" if control.budget_exhausted else "aborted",
            providers,
        )
    deadline = monotonic() + (timeout_ms / 1000.0)

    last_error = None
    last_fallback = None
    provider_errors = []

    for name in providers:

        if not is_provider_available(name):
            continue

        if name != "dummy" and not is_provider_enabled(name):
            continue

        provider = get_provider(name)

        if provider is None:
            continue

        remaining_ms = int((deadline - monotonic()) * 1000)
        if remaining_ms < 1:
            if last_error is None:
                last_error = LLMResponse.failure(
                    LLMError(
                        code="TIMEOUT",
                        message="Gateway provider time budget exhausted",
                        provider="gateway",
                        retryable=True,
                        timeout=True,
                    ),
                    provider="gateway",
                    model=request.model,
                )
            break

        provider_request = replace(request, timeout_ms=remaining_ms)
        try:
            if control is not None and control.cancelled:
                return {
                    "status": "aborted",
                    "text": "تم إلغاء الطلب قبل استدعاء المزود.",
                    "provider_used": None,
                    "provider_chain": providers,
                    "error": {"code": "TURN_ABORTED", "message": "Turn cancellation requested"},
                }

            result = provider.execute(provider_request)
            if control is not None:
                if control.cancelled:
                    return _turn_control_response("aborted", providers)
                if control.remaining_ms() < 1:
                    return _turn_control_response("budget_exhausted", providers)

            if not isinstance(result, LLMResponse):
                last_error = LLMResponse.failure(
                    error={
                        "code": "INVALID_GATEWAY_RESPONSE",
                        "message": "Provider did not return LLMResponse",
                    }
                    if False else __import__(
                        "lab_v4_dev.llm.contracts",
                        fromlist=["LLMError"],
                    ).LLMError(
                        code="INVALID_GATEWAY_RESPONSE",
                        message="Provider did not return LLMResponse",
                        provider=name,
                    ),
                    provider=name,
                    model=request.model,
                )
                # continue to next provider
                continue

            result.metadata = dict(result.metadata or {})
            result.metadata["provider_chain"] = providers

            if not result.provider:
                result.provider = name

            if not result.model:
                result.model = request.model

            # An HTTP-success response without user-visible text is not a
            # usable completion; let the configured fallback chain try next.
            if result.ok and not (result.text or "").strip():
                result = LLMResponse.failure(
                    LLMError(
                        code="EMPTY_PROVIDER_RESPONSE",
                        message="Provider returned an empty completion",
                        provider=name,
                        retryable=True,
                    ),
                    provider=name,
                    model=request.model,
                    metadata=result.metadata,
                )

            # A fallback-only payload is diagnostic, not a completion.
            # Do not let the dummy provider overwrite the real provider error
            # that explains why no usable answer was produced.
            if not result.ok:
                if result.status == "fallback":
                    # Preserve the diagnostic fallback contract if no real
                    # provider succeeds. It remains status="fallback", never
                    # status="success", and cannot hide a later real completion.
                    last_fallback = result
                    provider_errors.append({
                        "provider": name,
                        "code": "FALLBACK_NOT_ACCEPTED",
                        "message": "Fallback-only payload is not a successful completion",
                        "retryable": False,
                        "timeout": False,
                    })
                    continue

                # P08-B7:
                # A provider failure must not terminate the centralized
                # fallback chain. Continue to the next provider.
                last_error = result
                if result.error is not None:
                    provider_errors.append({
                        "provider": name,
                        "code": result.error.code,
                        "message": result.error.message,
                        "retryable": result.error.retryable,
                        "timeout": result.error.timeout,
                    })
                continue

            # A successful provider after an earlier failure is a fallback.
            result.fallback_used = bool(provider_errors) or bool(
                getattr(result, "fallback_used", False)
            )

            terminal = _resume_model_wait(control, providers)
            if terminal is not None:
                return terminal
            return _response_to_dict(result)

        except (TimeoutError, Exception) as exc:
            error = _normalize_error(
                exc,
                provider=name,
                model=request.model,
            )
            provider_errors.append({
                "provider": name,
                "code": error.code,
                "message": error.message,
                "retryable": error.retryable,
                "timeout": error.timeout,
            })
            last_error = LLMResponse.failure(
                error,
                provider=name,
                model=request.model,
            )

    terminal = _resume_model_wait(control, providers)
    if terminal is not None:
        return terminal

    if last_fallback is not None and last_error is None:
        last_fallback.metadata = dict(last_fallback.metadata or {})
        last_fallback.metadata["provider_chain"] = providers
        last_fallback.metadata["provider_errors"] = provider_errors
        last_fallback.fallback_used = True
        return _response_to_dict(last_fallback)

    if last_error is not None:
        last_error.metadata = dict(last_error.metadata or {})
        last_error.metadata["provider_chain"] = providers
        last_error.metadata["provider_errors"] = provider_errors
        return _response_to_dict(last_error)

    return _response_to_dict(
        LLMResponse.failure(
            LLMError(
                code="NO_PROVIDER_AVAILABLE",
                message="No configured provider is available",
                provider="gateway",
                retryable=False,
            ),
            provider="gateway",
            model=request.model,
            metadata={
                "provider_chain": providers,
            },
        )
    )
