"""PowerPoint(.pptx) 로더.

슬라이드별로 '## 슬라이드 N' 헤더를 두고, 텍스트 상자/표/발표자 노트를 모은다.
슬라이드 번호가 섹션이 되어 출처 추적/청킹에 쓰인다.
python-pptx(import 이름 pptx)는 호출 시점에 지연 import 한다.
"""


def extract_pptx(path: str) -> str:
    from pptx import Presentation

    prs = Presentation(path)
    out: list[str] = []

    for idx, slide in enumerate(prs.slides, start=1):
        body: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    body.append(text)
            if shape.has_table:
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells]
                    if any(cells):
                        body.append(" | ".join(cells))
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                body.append("[노트] " + notes)
        if body:
            out.append(f"## 슬라이드 {idx}")
            out.extend(body)

    return "\n\n".join(out)
