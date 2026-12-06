"""Text embeddings: unit-length vectors whose dot product measures how close two texts are in meaning.

The default encoder is a small static embedding model that runs inside this process (model2vec
`minishlab/potion-base-8M`, 256 dimensions, numpy only, no GPU, no API key). It loads on first use, once per process,
and adds about 140 MB of memory. EMBEDDINGS=off turns embeddings off: callers then fall back to what they did before
(TF-IDF similarity, whole-text prompts), so nothing depends on the model being present.

Tests replace the encoder with `use(fn, name)`; every vector is stored with `model_id()` so vectors from different
models are never compared."""

import os
import threading

MODEL = os.environ.get("EMBED_MODEL", "minishlab/potion-base-8M")
_model = None
_lock = threading.Lock()
_override = None  # (fn, name) set by use(): fn(list[str]) -> list[list[float]]


class Unavailable(RuntimeError):
    """Embeddings are turned off or the model couldn't be loaded; the caller uses its fallback."""


def enabled():
    return _override is not None or os.environ.get("EMBEDDINGS", "local").lower() != "off"


def model_id():
    return _override[1] if _override else f"local:{MODEL}"


def use(fn, name="fake"):
    """Use another encoder (tests); use(None) restores the default."""
    global _override
    _override = (fn, name) if fn else None


def _load():
    global _model
    with _lock:
        if _model is None:
            try:
                from model2vec import StaticModel
                _model = StaticModel.from_pretrained(MODEL)
            except Exception as e:  # noqa: BLE001 - missing package, no network on first download, bad weights
                raise Unavailable(f"Embedding model unavailable: {e!r}"[:300])
    return _model


def embed(texts):
    """One unit-length vector (list of floats) per text, in order."""
    import numpy as np
    if not enabled():
        raise Unavailable("Embeddings are turned off (EMBEDDINGS=off).")
    texts = [t or " " for t in texts]
    if not texts:
        return []
    raw = _override[0](texts) if _override else _load().encode(texts)
    v = np.asarray(raw, dtype="float32")
    v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    return v.tolist()


def similarity(a, b):
    """Cosine similarity of two vectors from embed() (they are unit length, so it's the dot product)."""
    return float(sum(x * y for x, y in zip(a, b)))
