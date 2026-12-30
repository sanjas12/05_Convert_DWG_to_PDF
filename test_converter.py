import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ezdwg
import ezdxf
import pymupdf

from converter import convert, render, print_frame


class Conversion(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.source = self.out / "demo.DWG"
        drawing = ezdwg.new()
        drawing.modelspace().add_line((0, 0), (10, 10))
        sheet = drawing.paperspace()
        sheet.add_line((1, 1), (50, 1))
        sheet.add_viewport((25, 25), 40, 40, view_center=(5, 5), view_height=12)
        drawing.save(self.source)

    def test_model(self):
        convert(self.source, self.out, True, False)
        with pymupdf.open(self.out / "demo.pdf") as pdf:
            self.assertEqual(len(pdf), 1)
            self.assertTrue(any(x["type"] == "s" for x in pdf[0].get_drawings()))

    def test_sheet_and_viewport(self):
        convert(self.source, self.out, False, True)
        with pymupdf.open(self.out / "demo" / "001_Layout1.pdf") as pdf:
            lines = [x["rect"] for x in pdf[0].get_drawings() if x["type"] == "s"]
            self.assertTrue(any(rect.height == 0 for rect in lines))
            self.assertTrue(any(rect.height > 100 for rect in lines))

    def test_book(self):
        doc = ezdxf.new()
        pages = []
        for name, end in [("Б", (5, 0)), ("А", (0, 5))]:
            sheet = doc.layouts.new(name)
            sheet.add_line((0, 0), end)
            pages.append((name, sheet, {}))
        with patch("converter.drawing_pages", return_value=pages):
            convert(self.source, self.out, False, False)
        with pymupdf.open(self.out / "demo.pdf") as pdf:
            self.assertEqual(len(pdf), 2)
            self.assertEqual(pdf[0].get_drawings()[-1]["rect"].height, 0)
            self.assertEqual(pdf[1].get_drawings()[-1]["rect"].width, 0)

    def test_failure_preserves_previous_pdf(self):
        target = self.out / "demo.pdf"
        target.write_bytes(b"previous")
        with patch("converter.render", side_effect=ValueError("test")):
            with self.assertRaises(ValueError):
                convert(self.source, self.out, True, False)
        self.assertEqual(target.read_bytes(), b"previous")
        self.assertEqual(set(self.out.iterdir()), {target, self.source})

    def test_rotated_model_frame(self):
        drawing = ezdxf.new()
        model = drawing.modelspace()
        corners = [(0, 0), (840, 0), (840, 594), (0, 594)]
        model.add_lwpolyline(corners, close=True, dxfattribs={"layer": "BORDER"})
        model.add_line((-500, -500), (-300, -300))
        model.add_line((0, 0), (100, 0))
        settings = dict(paper_units=1, paper_width=594, paper_height=841, plot_rotation=1)
        path = self.out / "frame.pdf"
        render(model, path, settings)
        with pymupdf.open(path) as pdf:
            self.assertEqual(pdf[0].rect, pymupdf.Rect(0, 0, 1684, 2384))
            frame, mark = [x["rect"] for x in pdf[0].get_drawings()
                           if x["type"] == "s" and x["rect"].x0 >= 0]
            for value, expected in zip(frame, (8.9, 14.2, 1674.2, 2369.6)):
                self.assertAlmostEqual(value, expected, delta=1)
            self.assertLess(mark.x1, 10)
            self.assertLess(mark.y1, 300)

        model.add_lwpolyline([(x + 900, y) for x, y in corners], close=True,
                             dxfattribs={"layer": "BORDER"})
        self.assertIsNone(print_frame(model, settings))
