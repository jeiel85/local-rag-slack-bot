"""Word(.docx) 로더.

문서를 문서 순서대로(단락+표) 훑어 마크다운 비슷한 텍스트로 정규화한다.
- '제목/Heading N' 스타일 단락 -> 마크다운 헤더(#)  → 청커가 섹션으로 인식
- 표 -> 행을 ' | ' 로 join
python-docx(import 이름 docx)는 호출 시점에 지연 import 한다.
"""


def extract_docx(path: str) -> str:
    from docx import Document
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(path)
    out: list[str] = []

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style = para.style.name if para.style is not None else ""
            if style.startswith("Heading"):
                digits = "".join(ch for ch in style if ch.isdigit())
                level = min(int(digits), 6) if digits else 2
                out.append("#" * level + " " + text)
            elif style == "Title":
                out.append("# " + text)
            else:
                out.append(text)
        elif isinstance(child, CT_Tbl):
            table = Table(child, doc)
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    out.append(" | ".join(cells))

    return "\n\n".join(out)
