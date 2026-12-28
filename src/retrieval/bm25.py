"""规则文本的 BM25 检索（中文按 bigram 切分）。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from math import log
from pathlib import Path

from ..config import RULES_PATH, RULES_TOP_K

_CN_RUN = re.compile(r"[一-鿿]+")
_ASCII_TOKEN = re.compile(r"[a-zA-Z0-9_]+")


def tokenize(text: str) -> list[str]:
    """中文按相邻两字（bigram）切分，英文/数字按下划线单词切分。"""
    lowered = text.lower()
    tokens: list[str] = []
    for run in _CN_RUN.findall(lowered):
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    tokens.extend(_ASCII_TOKEN.findall(lowered))
    return tokens


@dataclass
class Chunk:
    id: str
    title: str
    text: str


def load_rules(path: Path | str = RULES_PATH) -> list[Chunk]:
    """按 '## ' 标题把 rules.md 切成规则块，开头说明单独成块。"""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    chunks: list[Chunk] = []
    preamble: list[str] = []
    title: str | None = None
    body: list[str] = []

    def flush() -> None:
        nonlocal title, body
        if title is not None:
            # 规则从 R01 起编号，开头总则最后插入为 R00，避免重号
            chunks.append(Chunk(f"R{len(chunks) + 1:02d}", title, "\n".join(body).strip()))
        title = None
        body = []

    for line in lines:
        if line.startswith("## "):
            flush()
            title = line[3:].strip()
            body = []
        elif title is None:
            preamble.append(line)
        else:
            body.append(line)
    flush()

    preamble_text = "\n".join(preamble).strip()
    if preamble_text:
        chunks.insert(0, Chunk("R00", "总则与说明", preamble_text))
    return chunks


class RulesIndex:
    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1 = k1
        self.b = b
        self.doc_tokens = [tokenize(c.title + "\n" + c.text) for c in chunks]
        total = sum(len(t) for t in self.doc_tokens)
        self.avgdl = total / len(chunks) if chunks else 0.0
        self.tf: list[dict[str, int]] = []
        self.df: dict[str, int] = {}
        for tokens in self.doc_tokens:
            counts: dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            self.tf.append(counts)
            for token in counts:
                self.df[token] = self.df.get(token, 0) + 1

    @classmethod
    def from_file(cls, path: Path | str = RULES_PATH) -> "RulesIndex":
        return cls(load_rules(path))

    def search(self, query: str, top_k: int = RULES_TOP_K) -> list[dict]:
        q_tokens = set(tokenize(query))
        if not q_tokens or not self.chunks:
            return []
        n = len(self.chunks)
        scored: list[tuple[float, int]] = []
        for i, counts in enumerate(self.tf):
            dl = len(self.doc_tokens[i])
            score = 0.0
            for term in q_tokens:
                freq = counts.get(term)
                if not freq:
                    continue
                df = self.df.get(term, 0)
                idf = log((n - df + 0.5) / (df + 0.5) + 1)
                norm = 1 - self.b + self.b * (dl / self.avgdl if self.avgdl else 1)
                score += idf * (freq * (self.k1 + 1)) / (freq + self.k1 * norm)
            if score > 0:
                scored.append((score, i))
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        results = []
        for score, i in scored[:top_k]:
            chunk = self.chunks[i]
            results.append(
                {
                    "id": chunk.id,
                    "title": chunk.title,
                    "text": chunk.text,
                    "score": round(score, 4),
                }
            )
        return results
