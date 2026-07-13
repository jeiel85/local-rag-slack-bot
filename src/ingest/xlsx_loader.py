"""Excel(.xlsx) 로더.

각 시트를 '## 시트명' 헤더로 두고, 행을 ' | ' 로 join 한 텍스트로 정규화한다.
시트명이 섹션이 되어 출처 추적/청킹에 쓰인다.
data_only=True 로 수식은 마지막 계산값을 읽고, read_only 로 메모리를 아낀다.
openpyxl 은 호출 시점에 지연 import 한다.
"""


def extract_xlsx(path: str) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    out: list[str] = []
    try:
        for ws in wb.worksheets:
            rows: list[str] = []
            for row in ws.iter_rows(values_only=True):
                cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                out.append("## " + (ws.title or "Sheet"))
                out.extend(rows)
    finally:
        wb.close()

    return "\n\n".join(out)
