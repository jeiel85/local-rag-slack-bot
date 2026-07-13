"""기반 데이터 멀티포맷 로더.

문서를 재귀 탐색하여 상대 경로, 본문, ACL 메타데이터를 보존한다.
기존 호출부 호환을 위해 load_documents()도 유지한다.
"""
from __future__ import annotations

from pathlib import Path

from config import config
from .acl import load_acl_policy, resolve_acl

SUPPORTED = {".md", ".markdown", ".txt", ".docx", ".xlsx", ".pptx"}


def _extract(path: Path, ext: str) -> str:
    if ext in (".md", ".markdown", ".txt"):
        return path.read_text(encoding="utf-8", errors="replace")
    if ext == ".docx":
        from .docx_loader import extract_docx
        return extract_docx(str(path))
    if ext == ".xlsx":
        from .xlsx_loader import extract_xlsx
        return extract_xlsx(str(path))
    if ext == ".pptx":
        from .pptx_loader import extract_pptx
        return extract_pptx(str(path))
    return ""


def load_document_records(directory: str) -> list[dict]:
    base = Path(directory)
    if not base.exists():
        raise FileNotFoundError(f"소스 경로를 찾을 수 없습니다: {directory}")

    root = base.parent if base.is_file() else base
    policy = load_acl_policy(root)
    paths = [base] if base.is_file() else sorted(base.rglob("*"))

    records: list[dict] = []
    for path in paths:
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        if ext not in SUPPORTED:
            continue
        if path.name.startswith("~$") or path.name == config.document_acl_file:
            continue
        relative = path.relative_to(root).as_posix()
        try:
            text = _extract(path, ext)
        except Exception as exc:  # noqa: BLE001 - 한 파일 실패가 전체를 멈추지 않게
            print(f"  ! 스킵: {relative} ({type(exc).__name__}: {exc})")
            continue
        if not text or not text.strip():
            print(f"  - 빈 문서 스킵: {relative}")
            continue
        metadata = {
            "source": relative,
            "source_path": relative,
            "file_type": ext.lstrip("."),
            **resolve_acl(policy, relative),
        }
        records.append({"source": relative, "text": text, "metadata": metadata})
    return records


def load_documents(directory: str) -> list[tuple[str, str]]:
    """이전 API 호환용. 새 코드에서는 load_document_records()를 사용한다."""
    return [(r["source"], r["text"]) for r in load_document_records(directory)]


def summarize_by_ext(directory: str) -> dict[str, int]:
    base = Path(directory)
    if not base.exists():
        return {}
    paths = [base] if base.is_file() else base.rglob("*")
    counts: dict[str, int] = {}
    for path in paths:
        if (
            path.is_file()
            and path.suffix.lower() in SUPPORTED
            and not path.name.startswith("~$")
            and path.name != config.document_acl_file
        ):
            counts[path.suffix.lower()] = counts.get(path.suffix.lower(), 0) + 1
    return counts
