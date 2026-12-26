"""Configurable Live Web Search adapter supporting Tavily and Serper with strict URL & secret safety."""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any
from urllib.parse import urlsplit

import requests
from flask import current_app

from app.utils.errors import ApiError

SUPPORTED_WEB_SEARCH_PROVIDERS = {"tavily", "serper"}
_TRANSIENT_STATUS_CODES = {429, 502, 503, 504}
_DEFAULT_TIMEOUT_SEC = 12
_DEFAULT_MAX_RESULTS = 3
_MAX_TITLE_LEN = 160
_MAX_SNIPPET_LEN = 300
_MAX_PUBLISHED_DATE_LEN = 64
_MAX_URL_LEN = 2048
_MAX_QUERY_LEN = 400


def is_web_search_configured(cfg: Mapping[str, Any] | None = None) -> bool:
    """Return True when a supported web search provider and API key are configured."""
    cfg_map = cfg or current_app.config
    provider = str(cfg_map.get("WEB_SEARCH_PROVIDER") or "").strip().lower()
    api_key = str(cfg_map.get("WEB_SEARCH_API_KEY") or "").strip()
    return bool(provider in SUPPORTED_WEB_SEARCH_PROVIDERS and api_key)


def _sanitize_http_url(raw_url: Any) -> str | None:
    """Allow strictly valid http:// or https:// URLs with a non-empty host and no embedded credentials."""
    if not isinstance(raw_url, str):
        return None
    candidate = raw_url.strip()
    if not candidate or len(candidate) > _MAX_URL_LEN:
        return None
    if any(ord(ch) < 32 or ch.isspace() for ch in candidate):
        return None
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    if not parsed.netloc or not parsed.hostname:
        return None
    if parsed.username or parsed.password:
        return None
    return candidate


def _clean_caption(raw_val: Any, *, max_len: int, fallback: str = "") -> str:
    collapsed = re.sub(r"\s+", " ", str(raw_val or "")).strip()
    if not collapsed:
        return fallback
    return collapsed[:max_len]


def _search_post_with_retry(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_payload: dict[str, Any],
    timeout: int = _DEFAULT_TIMEOUT_SEC,
    provider_label: str,
) -> dict[str, Any]:
    """Execute bounded web search POST with 1 transient retry and secret-safe errors."""
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = requests.post(url, headers=headers, json=json_payload, timeout=timeout)
            status_code = getattr(resp, "status_code", 200)
            if status_code in _TRANSIENT_STATUS_CODES and attempt == 0:
                continue
            if status_code == 429:
                raise ApiError(
                    "WEB_SEARCH_RATE_LIMITED",
                    f"{provider_label} rate limit exceeded. Please try again shortly.",
                    429,
                )
            resp.raise_for_status()
            if isinstance(status_code, int) and status_code >= 400:
                raise requests.HTTPError(response=resp)
            body = resp.json()
            if not isinstance(body, dict):
                raise ApiError(
                    "WEB_SEARCH_ERROR",
                    f"{provider_label} returned an unexpected response format.",
                    502,
                )
            return body
        except ApiError:
            raise
        except requests.Timeout as exc:
            last_exc = exc
            if attempt == 0:
                continue
            raise ApiError("WEB_SEARCH_ERROR", f"{provider_label} request timed out.", 502) from exc
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            if status_code in _TRANSIENT_STATUS_CODES and attempt == 0:
                last_exc = exc
                continue
            if status_code == 429:
                raise ApiError(
                    "WEB_SEARCH_RATE_LIMITED",
                    f"{provider_label} rate limit exceeded. Please try again shortly.",
                    429,
                ) from exc
            detail = f"HTTP {status_code}" if status_code else "upstream HTTP error"
            raise ApiError("WEB_SEARCH_ERROR", f"{provider_label} request failed ({detail}).", 502) from exc
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            if isinstance(exc, requests.ConnectionError) and attempt == 0:
                continue
            raise ApiError(
                "WEB_SEARCH_ERROR",
                f"{provider_label} request failed ({type(exc).__name__}).",
                502,
            ) from exc
    raise ApiError(
        "WEB_SEARCH_ERROR",
        f"{provider_label} request failed ({type(last_exc).__name__}).",
        502,
    )


def _normalize_results(
    raw_items: Any,
    *,
    url_field: str,
    snippet_field: str,
    max_results: int,
) -> list[dict[str, str]]:
    if not isinstance(raw_items, list):
        return []
    cleaned: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        safe_url = _sanitize_http_url(item.get(url_field))
        if not safe_url or safe_url in seen_urls:
            continue
        seen_urls.add(safe_url)
        entry: dict[str, str] = {
            "title": _clean_caption(item.get("title"), max_len=_MAX_TITLE_LEN, fallback="Web Result"),
            "url": safe_url,
            "snippet": _clean_caption(item.get(snippet_field), max_len=_MAX_SNIPPET_LEN),
        }
        pub_raw = item.get("published_date") or item.get("publishedDate") or item.get("date")
        clean_pub = _clean_caption(pub_raw, max_len=_MAX_PUBLISHED_DATE_LEN)
        if clean_pub:
            entry["publishedDate"] = clean_pub
        cleaned.append(entry)
        if len(cleaned) >= max_results:
            break
    return cleaned


def perform_web_search(query: str, *, max_results: int = _DEFAULT_MAX_RESULTS) -> list[dict[str, str]]:
    """Run live web search via Tavily or Serper, filtering URLs to http/https for citations."""
    provider = (current_app.config.get("WEB_SEARCH_PROVIDER") or "").strip().lower()
    api_key = (current_app.config.get("WEB_SEARCH_API_KEY") or "").strip()
    if provider not in SUPPORTED_WEB_SEARCH_PROVIDERS or not api_key:
        raise ApiError(
            "WEB_SEARCH_UNCONFIGURED",
            "Web search provider is not configured. Set WEB_SEARCH_PROVIDER (tavily/serper) and WEB_SEARCH_API_KEY in backend/.env.",
            503,
        )

    clean_query = re.sub(r"\s+", " ", query or "").strip()[:_MAX_QUERY_LEN]
    if not clean_query:
        return []

    limit = max(1, min(int(max_results), 5))
    if provider == "tavily":
        body = _search_post_with_retry(
            "https://api.tavily.com/search",
            json_payload={"api_key": api_key, "query": clean_query, "max_results": limit},
            timeout=_DEFAULT_TIMEOUT_SEC,
            provider_label="Tavily search",
        )
        return _normalize_results(
            body.get("results"),
            url_field="url",
            snippet_field="content",
            max_results=limit,
        )

    body = _search_post_with_retry(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json_payload={"q": clean_query, "num": limit},
        timeout=_DEFAULT_TIMEOUT_SEC,
        provider_label="Serper search",
    )
    return _normalize_results(
        body.get("organic"),
        url_field="link",
        snippet_field="snippet",
        max_results=limit,
    )
