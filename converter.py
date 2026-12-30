"""Пакетная печать DWG через AutoCAD ActiveX."""
import os
import re
import sys
import time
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


def connect():
    import pythoncom
    import win32com.client as com

    # Независимый от версии ProgID обслуживает зарегистрированная версия.
    try:
        app = com.GetActiveObject("AutoCAD.Application")
    except pythoncom.com_error:
        app = com.Dispatch("AutoCAD.Application")
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            if app.GetAcadState().IsQuiescent:
                app.Visible = True
                print(f"{app.Name}, версия {app.Version}")
                return app
        except pythoncom.com_error:
            pass
        time.sleep(1)
    raise RuntimeError("AutoCAD занят. Закройте диалоговые окна и повторите запуск.")


def plot(doc, layout, path):
    doc.ActiveLayout = layout
    layout.RefreshPlotDeviceInfo()
    devices = {s.lower(): s for s in layout.GetPlotDeviceNames()}
    for name in ("dwg to pdf.pc3", "autocad pdf (general documentation).pc3"):
        if name in devices:
            layout.ConfigName = devices[name]
            break
    else:
        raise RuntimeError("В AutoCAD не найден PDF-плоттер PC3.")
    layout.RefreshPlotDeviceInfo()
    if layout.ModelType:
        layout.PlotType = 1  # acExtents
        layout.UseStandardScale = True
        layout.StandardScale = 0  # acScaleToFit
        layout.CenterPlot = True
    doc.Regen(1)
    if not doc.Plot.PlotToFile(str(path)):
        raise RuntimeError(f"Ошибка печати вкладки {layout.Name}")
    with path.open("rb") as stream:
        if len(PdfReader(stream).pages) != 1:
            raise ValueError(f"Ожидалась одна страница для {layout.Name}")


def convert(app, source, out, model, separate):
    docs = app.Documents
    for i in range(docs.Count):
        opened = docs.Item(i).FullName
        if opened and Path(opened).resolve() == source.resolve():
            raise RuntimeError("Чертёж уже открыт. Закройте его и повторите запуск.")
    with TemporaryDirectory(dir=out) as folder:
        temp = Path(folder)
        pages = []
        doc = docs.Open(str(source), True)  # только чтение
        try:
            doc.Activate()
            previous = doc.GetVariable("BACKGROUNDPLOT")
            try:
                doc.SetVariable("BACKGROUNDPLOT", 0)
                layouts = sorted((x for x in doc.Layouts if bool(x.ModelType) == model),
                                 key=lambda x: x.TabOrder)
                if not layouts:
                    raise RuntimeError("Нет вкладок для выбранного режима.")
                for index, layout in enumerate(layouts, 1):
                    print(f"  {index}/{len(layouts)}  {layout.Name}")
                    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', layout.Name)
                    path = temp / f"{index:03d}_{name[:100]}.pdf"
                    plot(doc, layout, path)
                    pages.append(path)
            finally:
                doc.SetVariable("BACKGROUNDPLOT", previous)
        finally:
            doc.Close(False)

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
    if os.name != "nt":
        raise RuntimeError("Для печати требуется Windows с установленным AutoCAD.")
    app = connect()
    errors = 0
    for i, source in enumerate(files, 1):
        print(f"\n[{i}/{len(files)}] {source.name}")
        try:
            convert(app, source, out, model, separate)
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
