import unittest
from unittest.mock import Mock
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from pathlib import Path
from pypdf import PdfReader, PdfWriter
from converter import convert


class Conversion(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.app = Mock()
        self.app.Documents.Count = 0
        self.doc = self.app.Documents.Open.return_value
        self.doc.GetVariable.return_value = 2
        self.doc.Layouts = [
            SimpleNamespace(Name=name, ModelType=i == 0, TabOrder=i,
                            RefreshPlotDeviceInfo=Mock(),
                            GetPlotDeviceNames=lambda: ["DWG To PDF.pc3"])
            for i, name in [(2, "Б"), (0, "Model"), (1, "А")]
        ]
        self.doc.Plot.PlotToFile.side_effect = self.print_page

    def print_page(self, filename):
        writer = PdfWriter()
        writer.add_blank_page(100 + self.doc.ActiveLayout.TabOrder, 200)
        writer.write(filename)
        return True

    def run_mode(self, model=False, separate=False):
        convert(self.app, self.out / "demo.DWG", self.out, model, separate)

    def test_book(self):
        self.run_mode()
        pages = PdfReader(self.out / "demo.pdf").pages
        self.assertEqual([p.mediabox.width for p in pages], [101, 102])

    def test_separate(self):
        self.run_mode(separate=True)
        self.assertEqual(sorted(p.name for p in (self.out / "demo").iterdir()),
                         ["001_А.pdf", "002_Б.pdf"])

    def test_model(self):
        self.run_mode(model=True)
        self.assertEqual(self.doc.ActiveLayout.PlotType, 1)
        self.assertEqual(len(PdfReader(self.out / "demo.pdf").pages), 1)

    def test_failure(self):
        self.doc.Plot.PlotToFile.side_effect = OSError("test")
        with self.assertRaises(OSError):
            self.run_mode()
        self.doc.Close.assert_called_once_with(False)
        self.doc.SetVariable.assert_called_with("BACKGROUNDPLOT", 2)
        self.assertFalse(list(self.out.iterdir()))
