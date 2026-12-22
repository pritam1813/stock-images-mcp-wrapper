import asyncio
import hmac
import os
from typing import Literal

import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

# Cloud Run terminates TLS and forwards *.run.app Host headers.
# Protect public endpoints with Cloud Run IAM or MCP_API_KEY.
mcp = FastMCP(
    "stock-images",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)

UNSPLASH_URL = "https://api.unsplash.com/search/photos"
PEXELS_URL = "https://api.pexels.com/v1/search"
TIMEOUT = 15.0


def _unsplash_orientation(orientation: str | None) -> str | None:
    if not orientation:
        return None
    return "squarish" if orientation == "square" else orientation


def _pexels_orientation(orientation: str | None) -> str | None:
    if not orientation:
        return None
    return "square" if orientation == "squarish" else orientation


def _normalize_unsplash(item: dict) -> dict:
    urls = item.get("urls") or {}
    user = item.get("user") or {}
    links = item.get("links") or {}
    return {
        "source": "unsplash",
        "id": item.get("id"),
        "width": item.get("width"),
        "height": item.get("height"),
        "alt": item.get("alt_description") or item.get("description") or "",
        "url": urls.get("regular") or urls.get("full"),
        "thumb_url": urls.get("small") or urls.get("thumb"),
        "download_url": links.get("download") or urls.get("full"),
        "photographer": user.get("name"),
        "photographer_url": (user.get("links") or {}).get("html"),
        "page_url": links.get("html"),
    }


def _normalize_pexels(item: dict) -> dict:
    src = item.get("src") or {}
    return {
        "source": "pexels",
        "id": item.get("id"),
        "width": item.get("width"),
        "height": item.get("height"),
        "alt": item.get("alt") or "",
        "url": src.get("large2x") or src.get("large") or src.get("original"),
        "thumb_url": src.get("medium") or src.get("small"),
        "download_url": src.get("original"),
        "photographer": item.get("photographer"),
        "photographer_url": item.get("photographer_url"),
        "page_url": item.get("url"),
    }


async def _fetch_unsplash(
    query: str, per_page: int, page: int, orientation: str | None
) -> dict:
    key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if not key:
        return {"source": "unsplash", "error": "UNSPLASH_ACCESS_KEY is not set"}
    params: dict[str, str | int] = {
        "query": query,
        "per_page": max(1, min(per_page, 30)),
        "page": max(1, page),
    }
    mapped = _unsplash_orientation(orientation)
    if mapped:
        params["orientation"] = mapped

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.get(
            UNSPLASH_URL,
            params=params,
            headers={"Authorization": f"Client-ID {key}", "Accept-Version": "v1"},
        )
    if resp.is_error:
        return {
            "source": "unsplash",
            "error": f"Unsplash API returned HTTP {resp.status_code}",
        }
    data = resp.json()
    return {
        "source": "unsplash",
        "total": data.get("total", 0),
        "results": [_normalize_unsplash(p) for p in data.get("results", [])],
    }


async def _fetch_pexels(
    query: str, per_page: int, page: int, orientation: str | None
) -> dict:
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not key:
        return {"source": "pexels", "error": "PEXELS_API_KEY is not set"}
    params: dict[str, str | int] = {
        "query": query,
        "per_page": max(1, min(per_page, 80)),
        "page": max(1, page),
    }
    mapped = _pexels_orientation(orientation)
    if mapped:
        params["orientation"] = mapped

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.get(
            PEXELS_URL,
            params=params,
            headers={"Authorization": key},
        )
    if resp.is_error:
        return {
            "source": "pexels",
            "error": f"Pexels API returned HTTP {resp.status_code}",
        }
    data = resp.json()
    return {
        "source": "pexels",
        "total": data.get("total_results", 0),
        "results": [_normalize_pexels(p) for p in data.get("photos", [])],
    }


@mcp.tool()
async def search_unsplash(
    query: str,
    per_page: int = 10,
    page: int = 1,
    orientation: Literal["landscape", "portrait", "squarish", "square"] | None = None,
) -> dict:
    """Search stock photos on Unsplash. Returns normalized photo metadata."""
    q = query.strip()
    if not q:
        return {"source": "unsplash", "error": "query must not be empty"}
    return await _fetch_unsplash(q, per_page, page, orientation)


@mcp.tool()
async def search_pexels(
    query: str,
    per_page: int = 10,
    page: int = 1,
    orientation: Literal["landscape", "portrait", "square", "squarish"] | None = None,
) -> dict:
    """Search stock photos on Pexels. Returns normalized photo metadata."""
    q = query.strip()
    if not q:
        return {"source": "pexels", "error": "query must not be empty"}
    return await _fetch_pexels(q, per_page, page, orientation)


@mcp.tool()
async def search_stock_images(
    query: str,
    per_page: int = 5,
    orientation: Literal["landscape", "portrait", "square", "squarish"] | None = None,
) -> dict:
    """Search both Unsplash and Pexels in parallel and return combined results."""
    q = query.strip()
    if not q:
        return {"error": "query must not be empty", "results": []}

    unsplash, pexels = await asyncio.gather(
        _fetch_unsplash(q, per_page, 1, orientation),
        _fetch_pexels(q, per_page, 1, orientation),
    )
    results = unsplash.get("results", []) + pexels.get("results", [])
    errors = {
        r["source"]: r["error"]
        for r in (unsplash, pexels)
        if "error" in r
    }
    return {"results": results, "errors": errors} if errors else {"results": results}


class _AppMiddleware:
    """Handles unauthenticated /health and optional Bearer MCP_API_KEY check."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        if scope["path"] == "/health" and scope["method"] == "GET":
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            return await send({"type": "http.response.body", "body": b'{"ok":true}'})

        token = os.environ.get("MCP_API_KEY", "").strip()
        if token:
            headers = dict(scope.get("headers") or [])
            auth = headers.get(b"authorization", b"").decode("latin-1")
            expected = f"Bearer {token}"
            if not hmac.compare_digest(auth, expected):
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                return await send(
                    {"type": "http.response.body", "body": b'{"error":"unauthorized"}'}
                )

        return await self.app(scope, receive, send)


app = _AppMiddleware(mcp.streamable_http_app())

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
