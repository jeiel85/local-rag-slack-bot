"""마크다운 문서 로더.

data/documents/ 안의 모든 .md 파일을 (파일명, 내용) 목록으로 읽는다.
직접 만든 분석자료와, 슬랙에서 추출해 md로 떨군 파일이 모두 여기에 들어간다.
"""
from pathlib import Path


def load_markdown_files(directory: str) -> list[tuple[str, str]]:
    docs: list[tuple[str, str]] = []
    for path in sorted(Path(directory).rglob("*.md")):
        docs.append((path.name, path.read_text(encoding="utf-8")))
    return docs
