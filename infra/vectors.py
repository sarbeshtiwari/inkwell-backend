"""Vector store for retrieval: text chunks with their embeddings in the `chunks` collection.

Each row: uid, kind (what the text is, e.g. "company_page"), ref (which one, e.g. a company's site), model (the
embedding model, so vectors from different models are never compared), vector, text (sealed: encrypted at rest; the
vector itself can't be encrypted and still searched), meta (e.g. the page URL), created, expire_at (TTL).

search() uses MongoDB Atlas Vector Search ($vectorSearch on the `chunks_vector` index, filtered by uid, kind, model
and ref) when the database has that index ready. A plain mongod (local development, CI) has no vector search, so the
same query runs as an exact cosine scan over that user's rows in this process. Both return the same shape. Every query
is filtered by uid: one account never sees another's chunks."""

import re
import time

from core.crypto import seal, unseal
from core.db import M, ensure_index
from infra import embeddings

INDEX = "chunks_vector"
_atlas = {"ready": None, "checked": 0.0}


def ensure_indexes():
    ensure_index(M.chunks, [("uid", 1), ("kind", 1), ("ref", 1)])
    ensure_index(M.chunks, "expire_at", expireAfterSeconds=0)
    ensure_vector_index()


def ensure_vector_index(dims=256):
    """Create the Atlas Vector Search index once; a server without vector search just answers no (then scan)."""
    from pymongo.operations import SearchIndexModel
    try:
        if any(i.get("name") == INDEX for i in M.chunks.list_search_indexes()):
            return True
        M.chunks.create_search_index(SearchIndexModel(name=INDEX, type="vectorSearch", definition={"fields": [
            {"type": "vector", "path": "vector", "numDimensions": dims, "similarity": "dotProduct"},
            *({"type": "filter", "path": p} for p in ("uid", "kind", "model", "ref"))]}))
        return True
    except Exception:  # noqa: BLE001 - not Atlas (or no permission): the exact scan is used instead
        return False


def atlas_ready():
    """Whether $vectorSearch can be used now (checked at most once a minute)."""
    if time.time() - _atlas["checked"] > 60:
        try:
            _atlas["ready"] = any(i.get("name") == INDEX and i.get("queryable") for i in M.chunks.list_search_indexes())
        except Exception:  # noqa: BLE001
            _atlas["ready"] = False
        _atlas["checked"] = time.time()
    return _atlas["ready"]


def chunk(text, size=500, overlap=100):
    """Split text into pieces of about `size` characters on sentence or word boundaries, each overlapping the last."""
    text = re.sub(r"\s+", " ", text or "").strip()
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            cut = max(text.rfind(". ", start + size // 2, end), text.rfind(" ", start + size // 2, end))
            end = cut + 1 if cut > start else end
        out.append(text[start:end].strip())
        if end >= len(text):
            break
        nxt = max(end - overlap, start + 1)
        space = text.find(" ", nxt, end)
        start = space + 1 if space != -1 else nxt  # begin the overlap on a word, not mid-word
    return [c for c in out if c]


def replace(uid, kind, ref, pieces, ttl_days=30):
    """Store `pieces` ([(text, meta), …]) as the only chunks for (uid, kind, ref). Returns how many were stored."""
    from core.workspace import DELETED
    if DELETED.get(uid):
        return 0
    vectors = embeddings.embed([t for t, _ in pieces])
    now = time.time()
    M.chunks.delete_many({"uid": uid, "kind": kind, "ref": ref})
    if pieces:
        from datetime import datetime, timedelta, timezone
        expire = datetime.now(timezone.utc) + timedelta(days=ttl_days)
        M.chunks.insert_many([{"uid": uid, "kind": kind, "ref": ref, "model": embeddings.model_id(), "vector": v,
                               "text": seal(t), "meta": meta or {}, "created": now, "expire_at": expire}
                              for (t, meta), v in zip(pieces, vectors)])
    return len(pieces)


def search(uid, kind, query, k=5, ref=None):
    """The k chunks of this user's `kind` (and `ref`, if given) closest in meaning to `query`, best first:
    [{"text", "meta", "ref", "score"}]."""
    q = embeddings.embed([query])[0]
    filt = {"uid": uid, "kind": kind, "model": embeddings.model_id(), **({"ref": ref} if ref else {})}
    rows = None
    if atlas_ready():
        try:
            rows = list(M.chunks.aggregate([
                {"$vectorSearch": {"index": INDEX, "path": "vector", "queryVector": q, "numCandidates": max(50, k * 10),
                                   "limit": k, "filter": filt}},
                {"$project": {"text": 1, "meta": 1, "ref": 1, "score": {"$meta": "vectorSearchScore"}}}]))
            # Atlas maps dotProduct to (1 + cosine) / 2; return cosine, as the scan does
            for r in rows:
                r["score"] = 2 * r["score"] - 1
        except Exception:  # noqa: BLE001 - index dropped or not built yet: scan instead
            rows = None
    if rows is None:
        rows = []
        for r in M.chunks.find(filt, {"text": 1, "meta": 1, "ref": 1, "vector": 1}):
            r["score"] = embeddings.similarity(q, r.pop("vector"))
            rows.append(r)
        rows = sorted(rows, key=lambda r: -r["score"])[:k]
    return [{"text": unseal(r["text"], ""), "meta": r.get("meta") or {}, "ref": r.get("ref"), "score": round(r["score"], 4)}
            for r in rows]
