"""Style-RAG: a small local FAISS index over tagged commentary-style snippets.

Embeddings are a deterministic hashed bag of words + bigrams (L2-normalised, inner-product search).
No model download or API call; enough to rank ~30 tone references. A semantic embedding model can
replace `embed()` later without changing callers.
"""

import hashlib
import json
import re
from pathlib import Path

import faiss
import numpy as np

SNIPPETS_PATH = Path(__file__).with_name("style_snippets.json")
EVENT_TYPES = ("goal", "big_chance", "card", "late_drama", "midfield_control")
DIM = 512
_WORD_RE = re.compile(r"[a-z']+")


def embed(texts: list[str]) -> np.ndarray:
    vecs = np.zeros((len(texts), DIM), dtype="float32")
    for i, text in enumerate(texts):
        words = _WORD_RE.findall(text.lower())
        for tok in words + [f"{a} {b}" for a, b in zip(words, words[1:])]:
            h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "little")
            vecs[i, h % DIM] += 1.0 if (h >> 63) & 1 else -1.0
    faiss.normalize_L2(vecs)
    return vecs


class StyleRAG:
    def __init__(self, path: Path = SNIPPETS_PATH) -> None:
        self.snippets: list[dict] = json.loads(path.read_text(encoding="utf-8"))["snippets"]
        unknown = {s["event_type"] for s in self.snippets} - set(EVENT_TYPES)
        if unknown:
            raise ValueError(f"unknown snippet event_type(s): {sorted(unknown)}")
        self.index = faiss.IndexFlatIP(DIM)
        self.index.add(embed([s["text"] for s in self.snippets]))

    def retrieve(self, query: str, event_types: list[str], k: int = 3) -> list[str]:
        """Top-k snippets for the given tags, round-robin across tags in priority order, by similarity."""
        _, ids = self.index.search(embed([query]), len(self.snippets))
        ranked = [self.snippets[i] for i in ids[0] if i >= 0]
        queues = [[s["text"] for s in ranked if s["event_type"] == tag] for tag in event_types]
        picked: list[str] = []
        while len(picked) < k and any(queues):
            for q in queues:
                if q and len(picked) < k:
                    picked.append(q.pop(0))
        return picked
