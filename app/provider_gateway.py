"""Provider-neutral BYOK gateway using only Python's standard library."""

from __future__ import annotations

import http.client
import json
import urllib.parse
import socket
import ssl
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from .security import SafeEndpoint, SecurityError, redact, redact_tree, validate_api_key, validate_base_url


MAX_PROVIDER_RESPONSE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class ProviderRequest:
    adapter: str
    base_url: str
    api_key: str
    model: str
    messages: List[Dict[str, Any]]
    max_tokens: int = 1600
    temperature: float = 0.15


class ProviderGatewayError(RuntimeError):
    def __init__(self, kind: str, message: str, status: int = 502, provider_message: str = "", secrets: Any = ()) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.provider_message = redact(provider_message, secrets)

    def as_dict(self) -> Dict[str, Any]:
        return {"type": self.kind, "message": str(self), "status": self.status, "providerMessage": self.provider_message}


def classify_status(status: int, body: str) -> str:
    lower = str(body or "").lower()
    if status in (401, 403):
        return "invalid_key"
    if status == 402:
        return "balance"
    if status == 404:
        return "model_unavailable"
    if status == 408:
        return "timeout"
    if status == 429:
        return "balance" if any(term in lower for term in ("quota", "billing", "balance", "credit")) else "rate_limit"
    if status == 400:
        return "model_unavailable" if "model" in lower and any(term in lower for term in ("invalid", "not found", "exist")) else "bad_request"
    if 500 <= status < 600:
        return "upstream_error"
    return "http_error"


def friendly(kind: str) -> str:
    return {
        "invalid_key": "The provider rejected the API key.",
        "balance": "The provider account has no available balance or quota.",
        "rate_limit": "The provider rate-limited this request. Wait and retry.",
        "model_unavailable": "The selected model is unavailable at this provider.",
        "timeout": "The provider did not answer before the timeout.",
        "network": "The local proxy could not reach the provider.",
        "bad_request": "The provider rejected the request format.",
        "bad_response": "The provider returned an unexpected response.",
        "upstream_error": "The provider reported a server error.",
        "security": "The custom provider URL did not pass the local safety check.",
    }.get(kind, "The provider request failed.")


def _system_and_messages(messages: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, str]]]:
    systems = []
    converted = []
    for message in messages:
        role = str(message.get("role") or "user")
        content = message.get("content", "")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        if role == "system":
            systems.append(content)
        elif role in {"user", "assistant"}:
            converted.append({"role": role, "content": content})
    return "\n\n".join(systems), converted


def _upstream(request: ProviderRequest) -> Tuple[str, Dict[str, str], Dict[str, Any], SafeEndpoint, str]:
    safe = validate_base_url(request.base_url)
    key = validate_api_key(request.api_key)
    model = request.model.strip()
    if not model:
        raise SecurityError("missing model")
    max_tokens = max(1, min(int(request.max_tokens), 8192))
    temperature = max(0.0, min(float(request.temperature), 1.0))
    if request.adapter == "anthropic":
        system, messages = _system_and_messages(request.messages)
        body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        if system:
            body["system"] = system
        return safe.base_url.rstrip("/") + "/messages", {
            "Content-Type": "application/json", "Accept": "application/json",
            "x-api-key": key, "anthropic-version": "2023-06-01",
        }, body, safe, key
    if request.adapter == "gemini":
        system, messages = _system_and_messages(request.messages)
        contents = [{"role": "model" if item["role"] == "assistant" else "user", "parts": [{"text": item["content"]}]} for item in messages]
        body = {"contents": contents, "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        encoded = urllib.parse.quote(model, safe="-._")
        return safe.base_url.rstrip("/") + "/models/%s:generateContent" % encoded, {
            "Content-Type": "application/json", "Accept": "application/json", "x-goog-api-key": key,
        }, body, safe, key
    return safe.base_url.rstrip("/") + "/chat/completions", {
        "Content-Type": "application/json", "Accept": "application/json", "Authorization": "Bearer " + key,
    }, {
        "model": model, "messages": request.messages, "max_tokens": max_tokens,
        "temperature": temperature, "stream": False,
    }, safe, key


def _normalize_anthropic(payload: Dict[str, Any], model: str) -> Dict[str, Any]:
    content = "".join(str(item.get("text") or "") for item in payload.get("content", []) if isinstance(item, dict) and item.get("type") == "text")
    usage = payload.get("usage") or {}
    prompt = int(usage.get("input_tokens") or 0)
    completion = int(usage.get("output_tokens") or 0)
    return {
        "id": payload.get("id", "anthropic-response"), "model": payload.get("model", model),
        "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": payload.get("stop_reason", "stop")}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion},
    }


def _normalize_gemini(payload: Dict[str, Any], model: str) -> Dict[str, Any]:
    candidates = payload.get("candidates") or []
    candidate = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
    parts = ((candidate.get("content") or {}).get("parts") or [])
    content = "".join(str(item.get("text") or "") for item in parts if isinstance(item, dict))
    usage = payload.get("usageMetadata") or {}
    prompt = int(usage.get("promptTokenCount") or 0)
    completion = int(usage.get("candidatesTokenCount") or 0)
    return {
        "id": payload.get("responseId", "gemini-response"), "model": payload.get("modelVersion", model),
        "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": candidate.get("finishReason", "STOP")}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": int(usage.get("totalTokenCount") or prompt + completion)},
    }


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, hostname: str, address: str, port: int, timeout: float) -> None:
        super().__init__(hostname, port=port, timeout=timeout)
        self._pinned_address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_address, self.port), self.timeout, self.source_address)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname: str, address: str, port: int, timeout: float) -> None:
        super().__init__(hostname, port=port, timeout=timeout, context=ssl.create_default_context())
        self._pinned_address = address

    def connect(self) -> None:
        raw = socket.create_connection((self._pinned_address, self.port), self.timeout, self.source_address)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


def _pinned_post(
    url: str,
    safe: SafeEndpoint,
    headers: Dict[str, str],
    body: bytes,
    timeout: float,
    api_key: str,
) -> Tuple[int, str]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in {"http", "https"} or parts.hostname is None:
        raise ProviderGatewayError("security", friendly("security"), 400)
    hostname = parts.hostname.rstrip(".").lower()
    if hostname != safe.hostname or parts.scheme != urllib.parse.urlsplit(safe.base_url).scheme:
        raise ProviderGatewayError("security", "Provider endpoint escaped its validated origin.", 400)
    if not safe.addresses:
        raise ProviderGatewayError("security", "Provider endpoint has no pinned network address.", 400)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    default_port = 443 if parts.scheme == "https" else 80
    display_host = "[%s]" % hostname if ":" in hostname else hostname
    host_header = display_host if port == default_port else "%s:%d" % (display_host, port)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    outbound_headers = dict(headers)
    outbound_headers["Host"] = host_header
    last_error = None  # type: Optional[BaseException]
    for address in safe.addresses:
        connection = None
        try:
            connection_cls = _PinnedHTTPSConnection if parts.scheme == "https" else _PinnedHTTPConnection
            connection = connection_cls(hostname, address, port, timeout)
            connection.request("POST", path, body=body, headers=outbound_headers)
            response = connection.getresponse()
            status = int(response.status)
            raw_bytes = response.read(MAX_PROVIDER_RESPONSE_BYTES + 1)
            if len(raw_bytes) > MAX_PROVIDER_RESPONSE_BYTES:
                raise ProviderGatewayError("bad_response", "Provider response exceeded the 2 MiB safety limit.", 502)
            raw = raw_bytes.decode("utf-8", "replace")
            if 300 <= status < 400:
                location = response.getheader("Location", "")
                raise ProviderGatewayError(
                    "security",
                    "Provider redirects are blocked; configure the final API base URL directly.",
                    400,
                    location,
                    (api_key,),
                )
            return status, raw
        except ProviderGatewayError:
            raise
        except (socket.timeout, TimeoutError) as exc:
            last_error = exc
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            last_error = exc
        finally:
            if connection is not None:
                connection.close()
    detail = redact(getattr(last_error, "reason", last_error), (api_key,))
    if isinstance(last_error, (socket.timeout, TimeoutError)) or "timed out" in detail.lower():
        raise ProviderGatewayError("timeout", friendly("timeout"), 504, detail, (api_key,))
    raise ProviderGatewayError("network", friendly("network"), 502, detail, (api_key,))


def call_provider(request: ProviderRequest, timeout: float = 120.0) -> Dict[str, Any]:
    try:
        url, headers, body, safe, canonical_key = _upstream(request)
    except SecurityError as exc:
        raise ProviderGatewayError("security", str(exc), 400) from exc
    status, raw = _pinned_post(
        url, safe, headers, json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        timeout, canonical_key,
    )
    if status >= 400:
        kind = classify_status(status, raw)
        raise ProviderGatewayError(kind, friendly(kind), status, raw, (canonical_key,))
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise ProviderGatewayError("bad_response", friendly("bad_response"), status, raw, (canonical_key,)) from exc
    if not isinstance(payload, dict):
        raise ProviderGatewayError("bad_response", friendly("bad_response"), status)
    # Redact before adapter normalization as well: normalizers coerce token
    # counters and other fields, and their conversion errors must never embed
    # a reflected credential in an exception string.
    safe_payload = redact_tree(payload, (canonical_key,), patterns=True)
    try:
        if request.adapter == "anthropic":
            result = _normalize_anthropic(safe_payload, request.model)
        elif request.adapter == "gemini":
            result = _normalize_gemini(safe_payload, request.model)
        else:
            result = safe_payload
    except (TypeError, ValueError, OverflowError) as exc:
        raise ProviderGatewayError("bad_response", friendly("bad_response"), status) from exc
    # Successful responses are untrusted too: a provider can reflect the
    # Authorization value in model, content, metadata, or any nested field.
    # Scrub at the common gateway boundary before validation, UI exposure, or
    # task adoption; the task store repeats this check before persistence.
    return redact_tree(result, (canonical_key,), patterns=True)


def validate_provider(request: ProviderRequest, timeout: float = 30.0) -> Dict[str, Any]:
    probe = ProviderRequest(request.adapter, request.base_url, request.api_key, request.model, [{"role": "user", "content": "Reply with OK."}], 4, 0.0)
    result = call_provider(probe, timeout)
    return {"ok": True, "model": result.get("model", request.model), "usage": result.get("usage", {}), "message": "Provider and model validated."}
