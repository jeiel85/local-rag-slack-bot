from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pptx import Presentation

from src.ingest.document_loader import load_document_records


class DocumentLoaderSmokeTests(unittest.TestCase):
    def test_supported_office_and_text_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "guide.md").write_text("# 안내\n\n재시작 절차", encoding="utf-8")

            doc = Document()
            doc.add_heading("워드 제목", level=1)
            doc.add_paragraph("워드 본문")
            doc.save(root / "guide.docx")

            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "장애표"
            sheet.append(["증상", "조치"])
            sheet.append(["오류", "재시작"])
            workbook.save(root / "guide.xlsx")
            workbook.close()

            presentation = Presentation()
            slide = presentation.slides.add_slide(presentation.slide_layouts[1])
            slide.shapes.title.text = "PPT 제목"
            slide.placeholders[1].text = "PPT 본문"
            presentation.save(root / "guide.pptx")

            records = load_document_records(str(root))
            by_source = {record["source"]: record for record in records}

            self.assertEqual(set(by_source), {"guide.md", "guide.docx", "guide.xlsx", "guide.pptx"})
            self.assertIn("재시작 절차", by_source["guide.md"]["text"])
            self.assertIn("워드 본문", by_source["guide.docx"]["text"])
            self.assertIn("장애표", by_source["guide.xlsx"]["text"])
            self.assertIn("PPT 본문", by_source["guide.pptx"]["text"])
            self.assertTrue(all(record["metadata"]["acl_users"] == "*" for record in records))


if __name__ == "__main__":
    unittest.main()
