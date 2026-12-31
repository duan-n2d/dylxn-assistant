"""Thin REST client for the Cloudflare services behind the `hybrid` and `cloudflare` modes."""

import hashlib
import json
from typing import Any

import httpx

from de_assistant.config import settings

API = "https://api.cloudflare.com/client/v4"


def vector_id(chunk_id: str) -> str:
    """Vectorize ids are limited to 64 bytes; hash the (possibly long) chunk id."""
    return hashlib.sha256(chunk_id.encode("utf-8")).hexdigest()[:32]


class CloudflareError(RuntimeError):
    pass


def _require(*names: str) -> None:
    missing = [n for n in names if not getattr(settings, n.lower())]
    if missing:
        raise CloudflareError(f"Set {', '.join(n.upper() for n in missing)} in .env")


def _call(method: str, path: str, **kwargs: Any) -> Any:
    _require("cloudflare_account_id", "cloudflare_api_token")
    response = httpx.request(
        method,
        f"{API}/accounts/{settings.cloudflare_account_id}{path}",
        headers={"Authorization": f"Bearer {settings.cloudflare_api_token}"},
        timeout=kwargs.pop("timeout", 60.0),
        **kwargs,
    )
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code >= 400 or body.get("success") is False:
        raise CloudflareError(f"{method} {path}: HTTP {response.status_code} {response.text[:300]}")
    return body.get("result")


# ---- Workers AI ----------------------------------------------------------------------------


def embed(texts: list[str], model: str | None = None) -> list[list[float]]:
    result = _call(
        "POST",
        f"/ai/run/{model or settings.cloudflare_embedding_model}",
        json={"text": texts},
    )
    return result["data"]


def chat(messages: list[dict[str, str]], model: str | None = None, max_tokens: int = 512) -> str:
    result = _call(
        "POST",
        f"/ai/run/{model or settings.cloudflare_llm_model}",
        json={"messages": messages, "max_tokens": max_tokens},
        timeout=120.0,
    )
    choices = result.get("choices") or [{}]
    if result.get("finish_reason") in ("length", "max_tokens") or choices[0].get(
        "finish_reason"
    ) in ("length", "max_tokens"):
        raise RuntimeError("Incomplete generation")
    response = result.get("response")
    if isinstance(response, str):
        return response
    if response is not None:
        raise RuntimeError("Invalid generation")
    return choices[0].get("message", {}).get("content", "")


# ---- Vectorize -----------------------------------------------------------------------------


def _index_path(suffix: str) -> str:
    return f"/vectorize/v2/indexes/{settings.cloudflare_vectorize_index}/{suffix}"


def vectorize_query(vector: list[float], top_k: int) -> list[dict[str, Any]]:
    # returnMetadata "all" caps topK at 20.
    result = _call(
        "POST",
        _index_path("query"),
        json={"vector": vector, "topK": min(top_k, 20), "returnMetadata": "all"},
    )
    return result.get("matches", [])


def vectorize_upsert(items: list[dict[str, Any]]) -> None:
    ndjson = "\n".join(json.dumps(item, ensure_ascii=False) for item in items)
    _call(
        "POST",
        _index_path("upsert"),
        content=ndjson.encode("utf-8"),
        headers={"Content-Type": "application/x-ndjson"},
    )


def vectorize_delete(ids: list[str]) -> None:
    if ids:
        _call("POST", _index_path("delete_by_ids"), json={"ids": ids})


# ---- D1 ------------------------------------------------------------------------------------


def d1_query(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    _require("cloudflare_d1_database_id")
    result = _call(
        "POST",
        f"/d1/database/{settings.cloudflare_d1_database_id}/query",
        json={"sql": sql, "params": params or []},
    )
    return result[0].get("results", [])
