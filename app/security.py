"""Safety boundaries for custom BYOK provider URLs and credentials."""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass
from typing import Any, Iterable, List, Set, Tuple
from urllib.parse import urlsplit, urlunsplit


MAX_KEY_LENGTH = 8192
MAX_PROVIDER_MESSAGE = 600
_KEY_PATTERNS = (
    re.compile(r"\b(?:sk|nvapi|xai)-[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{8,}\b", re.IGNORECASE),
    re.compile(r"(?i)(api[_ -]?key\s*[=:]\s*)[^\s,;]+"),
)


class SecurityError(ValueError):
    pass


@dataclass(frozen=True)
class SafeEndpoint:
    base_url: str
    hostname: str
    is_loopback: bool
    addresses: Tuple[str, ...]


def redact(text: Any, secrets: Iterable[Any] = ()) -> str:
    return redact_text(text, secrets, patterns=True)[:MAX_PROVIDER_MESSAGE]


def _secret_values(secrets: Iterable[Any]) -> Tuple[str, ...]:
    if isinstance(secrets, (str, bytes)):
        secrets = (secrets,)
    values = []  # type: List[str]
    for secret in secrets:
        exact = str(secret or "")
        # ``mock`` is an explicit offline sentinel, not a credential.  Real
        # provider keys are required to be long enough for safe exact-value
        # replacement without destroying ordinary prose one character at a
        # time.
        if len(exact) >= 4 and exact.lower() != "mock" and exact not in values:
            values.append(exact)
    return tuple(values)


def redact_text(text: Any, secrets: Iterable[Any] = (), patterns: bool = False) -> str:
    """Redact exact credential values without truncating durable content."""

    value = str(text or "")
    for exact in _secret_values(secrets):
        value = value.replace(exact, "[REDACTED]")
    if patterns:
        for pattern in _KEY_PATTERNS:
            value = pattern.sub(lambda match: (match.group(1) if match.lastindex else "") + "[REDACTED]", value)
    return value


def redact_tree(value: Any, secrets: Iterable[Any] = (), patterns: bool = False) -> Any:
    """Recursively redact secrets in arbitrary JSON-like values."""

    exact = _secret_values(secrets)

    def scrub(item: Any) -> Any:
        if isinstance(item, dict):
            return {
                redact_text(key, exact, patterns): scrub(child)
                for key, child in item.items()
            }
        if isinstance(item, list):
            return [scrub(child) for child in item]
        if isinstance(item, tuple):
            return tuple(scrub(child) for child in item)
        if isinstance(item, str):
            return redact_text(item, exact, patterns)
        return item

    return scrub(value)


def validate_api_key(api_key: Any, allow_mock: bool = True) -> str:
    key = str(api_key or "").strip()
    if allow_mock and key.lower() == "mock":
        return key
    if not key:
        raise SecurityError("missing API key")
    if len(key) < 4:
        raise SecurityError("API key is unexpectedly short")
    if len(key) > MAX_KEY_LENGTH:
        raise SecurityError("API key is unexpectedly long")
    if any(ord(char) < 32 for char in key):
        raise SecurityError("API key contains control characters")
    return key


def _addresses(hostname: str) -> Set[Any]:
    try:
        return {
            ipaddress.ip_address(item[4][0].split("%", 1)[0])
            for item in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
        }
    except (socket.gaierror, ValueError) as exc:
        raise SecurityError("provider hostname could not be resolved") from exc


def _unsafe(address: Any) -> bool:
    return bool(
        address.is_private or address.is_link_local or address.is_multicast
        or address.is_reserved or address.is_unspecified
    )


def validate_base_url(base_url: Any) -> SafeEndpoint:
    raw = str(base_url or "").strip()
    if raw.lower().startswith("mock://"):
        return SafeEndpoint("mock://stabilitygrid", "mock", True, ())
    if not raw:
        raise SecurityError("missing provider base URL")
    parts = urlsplit(raw)
    if parts.username or parts.password:
        raise SecurityError("provider URL must not contain credentials")
    try:
        port = parts.port
    except ValueError as exc:
        raise SecurityError("provider URL has an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise SecurityError("provider URL has an invalid port")
    if parts.scheme not in {"https", "http"}:
        raise SecurityError("provider URL must use https (or loopback http)")
    if not parts.hostname:
        raise SecurityError("provider URL is missing a hostname")
    host = parts.hostname.rstrip(".").lower()
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    if parts.scheme == "http" and not loopback:
        raise SecurityError("remote custom providers must use https")
    if loopback:
        if host == "localhost":
            resolved = {ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1")}
        else:
            resolved = {ipaddress.ip_address(host)}
    else:
        resolved = _addresses(host)
        if not resolved or any(_unsafe(address) for address in resolved):
            raise SecurityError("provider URL resolves to a private or unsafe network")
    clean = urlunsplit((parts.scheme, parts.netloc, (parts.path or "").rstrip("/"), "", ""))
    addresses = tuple(str(item) for item in sorted(resolved, key=lambda item: (item.version, item.packed)))
    return SafeEndpoint(clean, host, loopback, addresses)
