"""Пакетная печать DWG без AutoCAD."""
import re
import sys
import ezdwg
import ezdxf
from ezdxf import xref
from ezdxf.math import BoundingBox2d, Vec3
from ezdxf.fonts import fonts
from ezdxf.addons.drawing.unified_text_renderer import UnifiedTextRenderer
from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, pymupdf
from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parent


def choice(title, *options):
    print(f"\n{title}")
    for index, option in enumerate(options, 1):
        print(f"  {index}. {option}")
    valid = {str(i) for i in range(1, len(options) + 1)}
    while True:
        value = input("Ваш выбор [1]: ").strip() or "1"
        if value in valid:
            return int(value)
        print(f"Введите номер от 1 до {len(options)}.")


class SheetEntities(ezdwg.Layout):
    """Export one paper-space block, without viewport frames."""

    def query(self, types=None, *, include_styles=True):
        for entity in super().query(types, include_styles=include_styles):
            if entity.handle in self.handles and entity.dxftype != "VIEWPORT":
                yield entity


# doPDF at 300 dpi rounds pen widths to whole device dots.
DOT_PT = 72 / 300


class PlotRenderer(pymupdf.PyMuPdfRenderBackend):
    def resolve_stroke_width(self, width):
        points = super().resolve_stroke_width(width)
        return max(1, round(points / DOT_PT)) * DOT_PT

    def finish_filling(self, shape, properties):
        if properties.handle not in self.outlined_text:
            return super().finish_filling(shape, properties)
        # Condensed TrueType lettering is plotted with a hairline contour.
        color = self.resolve_color(properties.color)
        shape.finish(width=DOT_PT, color=color, fill=color, lineJoin=1,
                     closePath=True, even_odd=True,
                     oc=self.get_optional_content_group(properties.layer))


class PlotBackend(pymupdf.PyMuPdfBackend):
    def __init__(self, space):
        super().__init__()
        self.outlined_text = {
            item.dxf.handle for item in space.query("TEXT")
            if item.dxf.width < 0.999 and item.dxf.style.upper() == "ARIAL"
        }

    def make_backend(self, page, settings):
        renderer = PlotRenderer(page, settings)
        renderer.outlined_text = self.outlined_text
        return renderer


class PlotFrontend(Frontend):
    def draw_text_entity_2d(self, entity, properties):
        face = self.get_font_face(properties)
        if entity.dxf.style.upper() == "ARIAL" and face.family == "Liberation Sans":
            # Match the Arial cap height and advance at the same CAD text size.
            entity = entity.copy()
            entity.dxf.height *= 0.99
            entity.dxf.width *= 0.956 if entity.dxf.width >= 1 else 0.976
        super().draw_text_entity_2d(entity, properties)

    def draw_mtext_entity(self, entity, properties):
        # Paired directional symbols in communication links must fit their
        # enclosing circle independently of installed symbol fonts.
        if (entity.dxf.attachment_point != 5 or entity.plain_text() != "↗↗"
                or not entity.dxf.extrusion.isclose((0, 0, 1))):
            return super().draw_mtext_entity(entity, properties)
        origin = entity.dxf.insert
        height = entity.dxf.char_height
        angle = entity.get_rotation()
        # Geometry in units of cap height. Use a filled contour so the stem
        # and arrowhead scale together even when the entire model fits on A3.
        arrow = [(-0.49, -0.37), (0.20, 0.32), (-0.31, 0.32), (-0.31, 0.48),
                 (0.48, 0.48), (0.48, -0.31), (0.32, -0.31), (0.32, 0.20),
                 (-0.37, -0.49)]
        for center in (-0.65, 0.65):
            points = [origin + Vec3((x + center) * height, y * height).rotate_deg(angle)
                      for x, y in arrow]
            self.pipeline.draw_filled_polygon(points, properties)


class PrintTextRenderer(UnifiedTextRenderer):
    """Match the explicit italic and bold flags from MTEXT runs."""

    def get_font(self, font_face):
        if not font_face.filename and font_face.family:
            style = "Bold" if font_face.is_bold else ""
            if font_face.is_italic:
                style += " Italic"
            face = fonts.find_best_match(family=font_face.family, style=style.strip() or "Regular")
            if face:
                font_face = face
        return super().get_font(font_face)


def read_dxf(source, path, **options):
    result = ezdwg.to_dxf(source, str(path), **options)
    if result.skipped_entities:
        print(f"  Пропущены объекты: {result.skipped_by_type}")
    doc = ezdxf.readfile(path)
    # Prefer a metric-compatible Arial substitute when Arial is unavailable.
    family = next((name for name in ("Arial", "Liberation Sans", "DejaVu Sans")
                   if fonts.find_best_match(family=name)), "Arial")
    for style in doc.styles:
        filename = style.dxf.font.lower()
        if filename.endswith(".shx") or filename in ("", "txt", "arial.ttf"):
            italic = style.dxf.name.upper() == "ARIAL" and not filename
            face = fonts.find_best_match(family=family, style="Italic" if italic else "Regular")
            if face:
                style.dxf.font = face.filename
    for text in doc.query("MTEXT"):
        # Many Arial substitutes have no diagonal arrows.
        symbol = any("\u2190" <= ch <= "\u21ff" for ch in text.text)
        replacement = "DejaVu Sans" if symbol and fonts.find_best_match(family="DejaVu Sans") else family
        if family == "Liberation Sans" and re.search(r"\\[fF]arial[|;]", text.text, re.I):
            text.dxf.char_height *= 0.96
        text.text = re.sub(r"\\[fF][^|;]+", lambda _: "\\f" + replacement, text.text)
    return doc


def add_view(sheet, entity):
    data = entity.dxf
    viewport = sheet.add_viewport(
        data["center"], (data["width"], data["height"]),
        data.get("view_center", (0, 0)), data["view_height"],
    )
    viewport.dxf.view_target_point = data.get("view_target", (0, 0, 0))
    viewport.dxf.view_twist_angle = data.get("view_twist_angle", 0)


def restore_text(dwg, drawing):
    # The intermediate DXF can lose justification and width factors.
    def key(value, point):
        return value, round(point[0], 6), round(point[1], 6)

    original = {}
    for item in dwg.modelspace().query("TEXT"):
        data = item.dxf
        original[key(data["text"], data["insert"])] = data
    for item in drawing.modelspace().query("TEXT"):
        data = original.get(key(item.dxf.text, item.dxf.insert))
        if not data:
            continue
        item.dxf.width = data.get("width") or 1
        if data.get("align_point") is not None:
            item.dxf.align_point = data["align_point"]
            item.dxf.halign = data.get("halign", 0)
            item.dxf.valign = data.get("valign", 0)


def restore_weights(dwg, drawing):
    """Match strokes by layer and geometry because DXF export reorders entities."""
    layers = {layer.handle: layer.name for layer in dwg.layers}
    for layer in dwg.layers:
        if layer.name in drawing.layers and layer.lineweight is not None:
            drawing.layers.get(layer.name).dxf.lineweight = layer.lineweight

    def key(kind, layer, points):
        return kind, layer, tuple((round(p[0], 7), round(p[1], 7)) for p in points)

    weights = {}
    for entity in dwg.modelspace().query(["LINE", "LWPOLYLINE", "CIRCLE"]):
        data = entity.dxf
        kind = entity.dxftype
        if kind == "LINE":
            points = [data["start"], data["end"]]
        elif kind == "CIRCLE":
            points = [data["center"], (data["radius"], 0)]
        else:
            points = data["points"]
        layer = layers.get(data.get("layer_handle"))
        weights[key(kind, layer, points)] = data.get("lineweight")

    for item in drawing.modelspace().query("LINE LWPOLYLINE CIRCLE"):
        kind = item.dxftype()
        if kind == "LINE":
            points = [item.dxf.start, item.dxf.end]
        elif kind == "CIRCLE":
            points = [item.dxf.center, (item.dxf.radius, 0)]
        else:
            points = item.vertices()
        weight = weights.get(key(kind, item.dxf.layer, points))
        if weight is not None:
            item.dxf.lineweight = weight


def print_frame(space, info):
    """Only crop a single named rectangular frame matching the DWG paper."""
    if info.get("paper_units") != 1:
        return None
    width, height = (round(info[k] or 0) for k in ("paper_width", "paper_height"))
    if min(width, height) <= 10:
        return None
    rotation = (360 - 90 * info.get("plot_rotation", 0)) % 360
    expected = (height, width) if rotation in (90, 270) else (width, height)
    frames = []
    for line in space.query("LWPOLYLINE"):
        if not (line.closed and len(line) == 4 and not line.has_arc):
            continue
        if not re.search(r"border|рамка|frame", line.dxf.layer, re.I):
            continue
        vertices = list(line.vertices())
        box = BoundingBox2d(vertices)
        if any(abs(a - b) > 2 for a, b in zip(box.size, expected)):
            continue
        if all(any(v.isclose(p, abs_tol=1e-5) for p in vertices) for v in box.rect_vertices()):
            frames.append(box)
    if len(frames) != 1:
        return None
    # The PDF backend truncates page sizes to whole points.
    def mm(size):
        return (round(size * 72 / 25.4) + 0.1) * 25.4 / 72
    # Printable area calibrated against the reference virtual printer.
    margins = layout.Margins(top=3.2, bottom=3.26, left=3.11, right=3.39)
    page = layout.Page(mm(width), mm(height), margins=margins)
    return page, layout.Settings(content_rotation=rotation), frames[0]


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
    restore_text(dwg, drawing)
    restore_weights(dwg, drawing)
    if model:
        info = next((v for v in dwg.layouts().values() if v["model"]), {})
        yield "Model", drawing.modelspace(), info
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
        yield name, sheet, {}


def render(space, path, info):
    backend = PlotBackend(space)
    settings = config.Configuration(background_policy=config.BackgroundPolicy.WHITE,
                                    color_policy=config.ColorPolicy.BLACK)
    frontend = PlotFrontend(RenderContext(space.doc), backend, config=settings)
    frontend.pipeline.text_engine = PrintTextRenderer()
    frontend.draw_layout(space)
    if not backend.records:
        raise ValueError(f"{space.name}: нет геометрии для печати.")
    frame = print_frame(space, info)
    if frame:
        page, placement, box = frame
        print(f"  Печать по рамке {page.width:.0f} × {page.height:.0f} мм")
        pdf = backend.get_pdf_bytes(page, settings=placement, render_box=box)
    else:
        page = layout.Page(420, 297, margins=layout.Margins.all(8))
        pdf = backend.get_pdf_bytes(page)
    path.write_bytes(pdf)


def convert(source, out, model, separate, *, full_model=False):
    with TemporaryDirectory(dir=out) as folder:
        temp = Path(folder)
        pages = []
        for index, (name, space, info) in enumerate(drawing_pages(source, temp, model), 1):
            print(f"  {index}. {name}", flush=True)
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)
            path = temp / f"{index:03d}_{safe[:100]}.pdf"
            render(space, path, {} if full_model else info)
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
    mode = choice("Что печатать?", "Листы", "Модель по рамке (автоматически)",
                  "Вся модель на A3")
    model = mode != 1
    separate = not model and choice("Как сохранить листы?", "Один PDF на чертёж",
                                    "Отдельный PDF на каждый лист") == 2
    errors = 0
    for i, source in enumerate(files, 1):
        print(f"\n[{i}/{len(files)}] {source.name}")
        try:
            convert(source, out, model, separate, full_model=mode == 3)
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
