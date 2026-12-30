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

    def test_plot_weights(self):
        drawing = ezdxf.new()
        model = drawing.modelspace()
        for y, weight in enumerate([5, 18, 25, 60]):
            model.add_line((0, y), (4, y), dxfattribs={"lineweight": weight})
        path = self.out / "pens.pdf"
        render(model, path, {})
        with pymupdf.open(path) as pdf:
            widths = [round(x["width"], 2) for x in pdf[0].get_drawings() if x["type"] == "s"]
            self.assertEqual(widths, [0.24, 0.48, 0.72, 1.68])

    def test_paired_arrows(self):
        drawing = ezdxf.new()
        model = drawing.modelspace()
        model.add_circle((0, 0), 3)
        model.add_mtext("↗↗", dxfattribs={"char_height": 2.5, "attachment_point": 5,
                                           "insert": (0, 0), "rotation": 90})
        path = self.out / "arrows.pdf"
        render(model, path, {})
        with pymupdf.open(path) as pdf:
            paths = pdf[0].get_drawings()
            circle = next(x["rect"] for x in paths if x["type"] == "s")
            arrows = [x["rect"] for x in paths if x["fill"] == (0, 0, 0)]
            self.assertEqual(len(arrows), 2)
            self.assertTrue(all(circle.contains(arrow) for arrow in arrows))
            self.assertGreater(abs(arrows[0].y0 - arrows[1].y0), circle.height / 2)
            self.assertAlmostEqual(arrows[0].width / circle.width, 0.40, delta=0.01)

    def test_condensed_arial_outline(self):
        drawing = ezdxf.new()
        drawing.styles.new("ARIAL", dxfattribs={"font": "Arial.ttf"})
        model = drawing.modelspace()
        for y, width in enumerate((1.0, 0.8)):
            model.add_text("IP:123", dxfattribs={"style": "ARIAL", "width": width,
                                               "insert": (0, 5 * y), "height": 2.5})
        path = self.out / "labels.pdf"
        render(model, path, {})
        with pymupdf.open(path) as pdf:
            paths = pdf[0].get_drawings()
            labels = [x for x in paths if x["fill"] == (0, 0, 0)]
            self.assertEqual(len(labels), 2)
            normal, condensed = sorted(labels, key=lambda x: -x["rect"].width)
            self.assertEqual(normal["type"], "f")
            strokes = [x for x in paths if "s" in x["type"]]
            self.assertEqual(len(strokes), 1)
            self.assertEqual(strokes[0]["rect"], condensed["rect"])
            self.assertAlmostEqual(strokes[0]["width"], 0.24, places=3)
        self.assertEqual([e.dxf.width for e in model], [1.0, 0.8])
