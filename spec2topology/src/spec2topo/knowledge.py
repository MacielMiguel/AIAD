"""Stage A1 - Knowledge: retrieval over a local knowledge base + a memory of past failures.

Why this stage exists
---------------------
Small models do not reliably know tool quirks ("ngspice cannot reference one
.meas result inside another .meas outside .control"), house rules, or which
topology fits which specification.  Instead of hoping the model knows, we
*retrieve* the relevant notes and paste them into each prompt (RAG,
retrieval-augmented generation; Lewis et al., 2020).

Design choices
--------------
* Retrieval is BM25 (Robertson & Zaragoza, 2009) over Markdown sections,
  implemented here in pure Python.  No embedding API, no vector database, no
  quota: it works offline and is deterministic, which makes runs comparable.
  Swap in embeddings later if lexical matching is not enough.
* The knowledge base is plain Markdown in ``knowledge/``: engineers can review
  and extend it with a pull request, exactly like code.
* "Lessons" are appended to a JSON-lines file each time a repair loop fixes
  something, and are retrieved like any other note (a simple form of the
  Reflexion idea, Shinn et al., 2023): the next run starts from what the
  previous one learned.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_TOKEN = re.compile(r"[a-z0-9_]+")
_STOP = set("""a an and are as at be by for from has have in into is it its of on or that the this to
was were will with which when where who how can not no if then than these those their there""".split())


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if len(t) > 1 and t not in _STOP]


@dataclass
class Chunk:
    source: str        # relative path or "lessons"
    section: str       # heading the chunk belongs to
    text: str
    score: float = 0.0

    def cite(self) -> str:
        return f"{self.source}#{self.section}" if self.section else self.source


def _split_markdown(text: str, source: str, max_chars: int = 1400) -> list[Chunk]:
    """Split a Markdown file at headings, then cap each piece to ``max_chars``."""
    chunks, section, buf = [], "", []

    def flush():
        body = "\n".join(buf).strip()
        while body:
            piece, body = body[:max_chars], body[max_chars:]
            chunks.append(Chunk(source, section, piece))

    for line in text.splitlines():
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            flush()
            buf, section = [], m.group(2).strip()
        buf.append(line)
    flush()
    return chunks


class KnowledgeBase:
    def __init__(self, roots: list[str | Path], memory_path: str | Path | None = None,
                 k1: float = 1.5, b: float = 0.75):
        self.roots = [Path(r) for r in roots]
        self.memory_path = Path(memory_path) if memory_path else None
        self.k1, self.b = k1, b
        self.chunks: list[Chunk] = []
        for root in self.roots:
            files = sorted(root.rglob("*.md")) if root.is_dir() else [root] if root.exists() else []
            for f in files:
                rel = str(f.relative_to(root.parent)) if root.is_dir() else f.name
                self.chunks += _split_markdown(f.read_text(encoding="utf-8"), rel)
        self.chunks += self._load_lessons()
        self._index()

    # ------------------------------------------------------------ memory ---
    def _load_lessons(self) -> list[Chunk]:
        if not self.memory_path or not self.memory_path.exists():
            return []
        out = []
        for line in self.memory_path.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            out.append(Chunk("lessons", d.get("stage", ""),
                             f"Lesson ({d.get('stage')}): problem: {d.get('problem')} -> fix: {d.get('fix')}"))
        return out

    def add_lesson(self, stage: str, problem: str, fix: str) -> None:
        """Remember what a repair loop learned, for future runs."""
        if not self.memory_path:
            return
        self.memory_path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "stage": stage,
               "problem": problem[:400], "fix": fix[:400]}
        with self.memory_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        c = Chunk("lessons", stage, f"Lesson ({stage}): problem: {rec['problem']} -> fix: {rec['fix']}")
        self.chunks.append(c)
        self._index()

    # --------------------------------------------------------------- BM25 ---
    def _index(self) -> None:
        self._tf = [Counter(tokenize(c.section + " " + c.text)) for c in self.chunks]
        self._len = [sum(tf.values()) for tf in self._tf]
        self._avg = (sum(self._len) / len(self._len)) if self._len else 1.0
        df = Counter()
        for tf in self._tf:
            df.update(tf.keys())
        n = len(self.chunks)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def search(self, query: str, k: int = 4) -> list[Chunk]:
        q = tokenize(query)
        scored = []
        for i, tf in enumerate(self._tf):
            s = 0.0
            for t in q:
                f = tf.get(t, 0)
                if f:
                    s += self._idf[t] * f * (self.k1 + 1) / (
                        f + self.k1 * (1 - self.b + self.b * self._len[i] / self._avg))
            if s > 0:
                c = self.chunks[i]
                scored.append(Chunk(c.source, c.section, c.text, s))
        scored.sort(key=lambda c: -c.score)
        return scored[:k]

    def context(self, query: str, k: int = 4, max_chars: int = 3000) -> tuple[str, list[str]]:
        """Formatted notes for a prompt + the list of citations used."""
        parts, cites, used = [], [], 0
        for c in self.search(query, k):
            block = f"[{c.cite()}]\n{c.text.strip()}"
            if used + len(block) > max_chars:
                break
            parts.append(block)
            cites.append(c.cite())
            used += len(block)
        return ("\n\n".join(parts) if parts else "(no relevant notes)"), cites
