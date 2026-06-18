from __future__ import annotations

import math
import re
from collections import Counter

from app.config import settings


TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in TOKEN_RE.findall(text)]


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def chunk_text(text: str, max_chars: int | None = None, overlap: int | None = None) -> list[str]:
    max_chars = max_chars or settings.max_chunk_chars
    overlap = overlap if overlap is not None else settings.chunk_overlap_chars
    clean = re.sub(r"\r\n?", "\n", text)
    blocks = [block.strip() for block in re.split(r"\n\s*\n", clean) if block.strip()]
    chunks: list[str] = []
    current = ""
    for block in blocks:
        if len(current) + len(block) + 2 <= max_chars:
            current = f"{current}\n\n{block}".strip()
            continue
        if current:
            chunks.append(current)
        if len(block) <= max_chars:
            current = block
        else:
            current = ""
            start = 0
            while start < len(block):
                chunks.append(block[start : start + max_chars])
                start += max_chars - overlap
    if current:
        chunks.append(current)
    return chunks


def score_chunks(query: str, rows: list[dict]) -> list[dict]:
    query_tokens = tokenize(query)
    if not query_tokens:
        return []
    q_counts = Counter(query_tokens)
    docs = [Counter(row["token_text"].split()) for row in rows]
    n_docs = max(len(docs), 1)
    df: Counter[str] = Counter()
    for doc in docs:
        for token in doc:
            df[token] += 1
    scored = []
    avg_len = sum(sum(doc.values()) for doc in docs) / n_docs if docs else 1
    for row, doc in zip(rows, docs):
        doc_len = max(sum(doc.values()), 1)
        score = 0.0
        for token, q_tf in q_counts.items():
            if token not in doc:
                continue
            idf = math.log(1 + (n_docs - df[token] + 0.5) / (df[token] + 0.5))
            tf = doc[token]
            bm25 = idf * (tf * 2.2) / (tf + 1.2 * (1 - 0.75 + 0.75 * doc_len / max(avg_len, 1)))
            score += bm25 * q_tf
        if query.lower() in row["text"].lower():
            score += 2.0
        if score > 0:
            enriched = dict(row)
            enriched["score"] = round(score, 4)
            scored.append(enriched)
    return sorted(scored, key=lambda item: item["score"], reverse=True)
