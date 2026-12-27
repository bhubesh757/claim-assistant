"""Embeddings via Ollama /api/embed (nomic-embed-text, 768-d, task prefixes required)."""
from __future__ import annotations

import httpx

from app.config import get_settings

DOC_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "
DIM = 768


class EmbedError(RuntimeError):
    pass


def embed_texts(texts: list[str], kind: str = "document", timeout: float = 30.0,
                batch: int = 16, transport: httpx.BaseTransport | None = None) -> list[list[float]]:
    """Embed texts; kind is 'document' or 'query'. Raises EmbedError on any failure."""
    s = get_settings()
    prefix = DOC_PREFIX if kind == "document" else QUERY_PREFIX
    out: list[list[float]] = []
    try:
        with httpx.Client(base_url=s.ollama_url, timeout=timeout, transport=transport) as client:
            for i in range(0, len(texts), batch):
                chunk = [prefix + t for t in texts[i:i + batch]]
                r = client.post("/api/embed", json={"model": s.embed_model, "input": chunk})
                r.raise_for_status()
                vecs = r.json()["embeddings"]
                if len(vecs) != len(chunk) or any(len(v) != DIM for v in vecs):
                    raise EmbedError(f"unexpected embedding shape from {s.embed_model}")
                out.extend(vecs)
    except EmbedError:
        raise
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
        raise EmbedError(f"{type(e).__name__}: {e}") from e
    return out


def to_pgvector(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"
