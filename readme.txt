DWG → PDF для Windows
Нужны Windows, настольный AutoCAD с ActiveX и uv.
Установка uv в PowerShell:
  winget install --id astral-sh.uv -e
Откройте новое окно PowerShell в папке проекта и выполните:
  uv sync --locked

Поместите DWG в IN, закройте эти чертежи и запустите:
  uv run --locked main.py

Запуск в виртуальной машине (Bash)
Если проект находится в общей папке, можно хранить окружение в домашнем каталоге виртуальной машины. Выполните из корня проекта без предварительного uv sync:

UV_PROJECT_ENVIRONMENT="$HOME/.local/share/veik/05_Convert_DWG_to_PDF" uv run --locked main.py
UV_PROJECT_ENVIRONMENT="$HOME/.local/share/veik/05_Convert_DWG_to_PDF" uv run --locked python -m unittest -v test_converter

Первая команда запускает меню, вторая — тесты. В Linux доступны меню и тесты. Для печати нужен запуск в Windows с установленным AutoCAD.

Enter выбирает первый пункт. Используется запущенный AutoCAD или версия,
зарегистрированная в Windows для AutoCAD.Application. Версия выводится в консоли.
Во время печати не переключайте документы. AutoCAD остаётся открытым.

Листы печатаются по порядку вкладок с заменой плоттера на PDF.
Проверьте формат бумаги после смены плоттера.
1 + 1 — OUT\Имя.pdf, все листы без модели.
1 + 2 — OUT\Имя\001_Лист.pdf и т. д.
2 — OUT\Имя.pdf, вся модель на одной странице с подбором масштаба.
Одноимённые PDF заменяются. Старые файлы с другими именами сохраняются.
Подпапки IN не обрабатываются. Ошибки выводятся в консоль.
