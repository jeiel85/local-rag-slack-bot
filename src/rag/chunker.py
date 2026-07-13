"""마크다운 청킹.

헤더/문단/문장 경계를 우선 사용하고, 인접 청크에 짧은 오버랩을 둔다.
각 청크는 문서 ACL을 포함한 메타데이터를 상속한다.
"""
from __future__ import annotations

import hashlib
import re

_HEADER = re.compile(r"^#{1,6}\s")
_SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+|\n")


def _tail(text: str, size: int) -> str:
    if size <= 0 or len(text) <= size:
        return text if size > 0 else ""
    candidate = text[-size:]
    # 단어/문장 중간보다 공백 이후에서 시작한다.
    cut = candidate.find(" ")
    return candidate[cut + 1:] if 0 <= cut < size // 2 else candidate


def _split_body(body: str, max_chars: int, overlap_chars: int) -> list[str]:
    units: list[str] = []
    for para in body.split("\n\n"):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            units.append(para)
            continue
        sentences = [x.strip() for x in _SENTENCE_END.split(para) if x.strip()]
        if len(sentences) <= 1:
            sentences = [para[i:i + max_chars] for i in range(0, len(para), max_chars)]
        units.extend(sentences)

    pieces: list[str] = []
    current = ""
    for unit in units:
        if len(unit) > max_chars:
            hard = [unit[i:i + max_chars] for i in range(0, len(unit), max_chars)]
        else:
            hard = [unit]
        for part in hard:
            candidate = f"{current}\n\n{part}".strip() if current else part
            if current and len(candidate) > max_chars:
                pieces.append(current.strip())
                prefix = _tail(current, overlap_chars)
                overlapped = f"{prefix}\n\n{part}".strip() if prefix else part
                # 오버랩 때문에 제한을 넘으면 오버랩만 포기하고 본문은 보존한다.
                current = overlapped if len(overlapped) <= max_chars else part
            else:
                current = candidate
    if current.strip():
        pieces.append(current.strip())
    return pieces


def chunk_markdown(
    text: str,
    source: str,
    max_chars: int = 1200,
    overlap_chars: int = 150,
    base_metadata: dict | None = None,
) -> list[dict]:
    chunks: list[dict] = []
    section = "(서문)"
    buf: list[str] = []
    inherited = dict(base_metadata or {})

    def flush() -> None:
        body = "\n".join(buf).strip()
        buf.clear()
        if not body:
            return
        for piece in _split_body(body, max_chars=max_chars, overlap_chars=overlap_chars):
            metadata = {**inherited, "source": source, "section": section}
            raw_id = f"{source}\n{section}\n{piece}".encode("utf-8")
            chunk_id = hashlib.sha256(raw_id).hexdigest()
            metadata["chunk_id"] = chunk_id
            chunks.append({"id": chunk_id, "text": piece, "metadata": metadata})

    for line in text.splitlines():
        if _HEADER.match(line):
            flush()
            section = line.lstrip("#").strip()
        else:
            buf.append(line)
    flush()
    return chunks
