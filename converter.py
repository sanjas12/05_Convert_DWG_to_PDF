"""Пакетная печать DWG без AutoCAD."""
import re
import sys
import ezdwg
import ezdxf
from ezdxf import xref
from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, pymupdf
from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parent


def choice(title, first, second):
    print(f"\n{title}\n  1. {first}\n  2. {second}")
    while True:
        value = input("Ваш выбор [1]: ").strip() or "1"
        if value in ("1", "2"):
            return int(value)
        print("Введите 1 или 2.")


class SheetEntities(ezdwg.Layout):
    """Export one paper-space block, without viewport frames."""

    def query(self, types=None, *, include_styles=True):
        for entity in super().query(types, include_styles=include_styles):
            if entity.handle in self.handles and entity.dxftype != "VIEWPORT":
                yield entity


def read_dxf(source, path, **options):
    result = ezdwg.to_dxf(source, str(path), **options)
    if result.skipped_entities:
        print(f"  Пропущены объекты: {result.skipped_by_type}")
    doc = ezdxf.readfile(path)
    # CAD shape fonts often lack Cyrillic glyphs on another operating system.
    for style in doc.styles:
        if style.dxf.font.lower().endswith(".shx") or style.dxf.font in ("", "txt"):
            style.dxf.font = "DejaVuSans.ttf" if sys.platform.startswith("linux") else "Arial.ttf"
    for text in doc.query("MTEXT"):
        family = "DejaVu Sans" if sys.platform.startswith("linux") else "Arial"
        text.text = re.sub(r"\\[fF][^|;]+", lambda _: "\\f" + family, text.text)
    return doc


def add_view(sheet, entity):
    data = entity.dxf
    viewport = sheet.add_viewport(
        data["center"], (data["width"], data["height"]),
        data.get("view_center", (0, 0)), data["view_height"],
    )
    viewport.dxf.view_target_point = data.get("view_target", (0, 0, 0))
    viewport.dxf.view_twist_angle = data.get("view_twist_angle", 0)


def drawing_pages(source, temp, model):
    dwg = ezdwg.read(str(source))
    sheets = []
    if not model:
        paper = list(dwg.paperspace().query())
        for name, info in dwg.layouts().items():
            if info["model"]:
                continue
            handles = info["viewport_handles"]
            selected = set()
            views = []
            for entity in paper:
                mode, owner = dwg.entity_placement(entity.handle) or (None, None)
                belongs = (mode == 1 and info["active"]) or (
                    owner is not None and owner == info["block_record_handle"]
                )
                if entity.dxftype == "VIEWPORT":
                    # The first viewport describes the sheet itself. Older DWG
                    # versions may only expose ownership and paper dimensions.
                    data = entity.dxf
                    full_page = (data["width"], data["height"]) == (
                        info["paper_width"], info["paper_height"]
                    )
                    if entity.handle in handles[1:] or (not handles and belongs and not full_page):
                        views.append(entity)
                elif belongs:
                    selected.add(entity.handle)
            if selected or views:
                sheets.append((name, selected, views))
            else:
                print(f"  {name}: нет доступных объектов листа.")
        if not sheets:
            raise ValueError("Нет читаемых листов. Выберите 2 — модель целиком.")

    drawing = read_dxf(dwg, temp / "model.dxf", modelspace_only=True)
    if model:
        yield "Model", drawing.modelspace()
        return
    for i, (name, selected, views) in enumerate(sheets):
        sheet = drawing.layouts.new(f"PDF_{i}")
        if selected:
            subset = SheetEntities(dwg, "PAPERSPACE")
            subset.handles = selected
            overlay = read_dxf(subset, temp / f"sheet{i}.dxf")
            loader = xref.Loader(overlay, drawing)
            loader.load_modelspace(sheet)
            loader.execute()
        for view in views:
            add_view(sheet, view)
        yield name, sheet


def render(space, path):
    backend = pymupdf.PyMuPdfBackend()
    settings = config.Configuration(background_policy=config.BackgroundPolicy.WHITE,
                                    color_policy=config.ColorPolicy.BLACK)
    Frontend(RenderContext(space.doc), backend, config=settings).draw_layout(space)
    if not backend.records:
        raise ValueError(f"{space.name}: нет геометрии для печати.")
    page = layout.Page(420, 297, margins=layout.Margins.all(8))
    path.write_bytes(backend.get_pdf_bytes(page))


def convert(source, out, model, separate):
    with TemporaryDirectory(dir=out) as folder:
        temp = Path(folder)
        pages = []
        for index, (name, space) in enumerate(drawing_pages(source, temp, model), 1):
            print(f"  {index}. {name}", flush=True)
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)
            path = temp / f"{index:03d}_{safe[:100]}.pdf"
            render(space, path)
            pages.append(path)
        if not pages:
            raise ValueError("Нет страниц для печати.")
        if separate:
            target = out / source.stem
            target.mkdir(exist_ok=True)
            for path in pages:
                path.replace(target / path.name)
        else:
            target = out / source.with_suffix(".pdf").name
            result = temp / "combined.pdf"
            writer = PdfWriter()
            for path in pages:
                writer.append(str(path))
            writer.write(str(result))
            writer.close()
            if len(PdfReader(str(result)).pages) != len(pages):
                raise ValueError("Не совпадает количество страниц PDF.")
            result.replace(target)
        print(f"  Сохранено в {target}")


def main():
    incoming, out = ROOT / "IN", ROOT / "OUT"
    for folder in (incoming, out):
        folder.mkdir(exist_ok=True)
    files = sorted(p for p in incoming.iterdir() if p.is_file() and p.suffix.lower() == ".dwg")
    print(f"DWG → PDF | Найдено чертежей: {len(files)}")
    if not files:
        print(f"Поместите DWG в {incoming}")
        return 0
    model = choice("Что печатать?", "Листы", "Модель целиком") == 2
    separate = not model and choice("Как сохранить листы?", "Один PDF на чертёж",
                                    "Отдельный PDF на каждый лист") == 2
    errors = 0
    for i, source in enumerate(files, 1):
        print(f"\n[{i}/{len(files)}] {source.name}")
        try:
            convert(source, out, model, separate)
        except Exception as exc:
            errors += 1
            print(f"  Ошибка: {exc}")
    print(f"\nУспешно: {len(files)-errors}. Ошибок: {errors}.")
    return int(bool(errors))


def cli():
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit("Запуск прерван.")
    except Exception as exc:
        sys.exit(f"Ошибка: {exc}")


if __name__ == "__main__":
    cli()
