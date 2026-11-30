"""PDF-чек-мейкер: данные из папки data + HTML-шаблон из templates -> PDF в output."""

import csv
import json
import logging
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

# WeasyPrint шумит предупреждениями о шрифтах — оставляем в консоли только ошибки.
logging.getLogger("weasyprint").setLevel(logging.ERROR)


@contextmanager
def quiet_stderr():
    """Временно отводит stderr в никуда.

    GLib при загрузке шрифтов печатает в консоль безобидные предупреждения
    про UWP-приложения Windows — они только пугают и на PDF не влияют.
    """
    sys.stderr.flush()
    saved_fd = os.dup(2)
    devnull_fd = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull_fd, 2)
        yield
    finally:
        sys.stderr.flush()
        os.dup2(saved_fd, 2)
        os.close(saved_fd)
        os.close(devnull_fd)


with quiet_stderr():
    from weasyprint import HTML

# WeasyPrint шумит предупреждениями о шрифтах — оставляем в консоли только ошибки.
logging.getLogger("weasyprint").setLevel(logging.ERROR)

# Папки проекта считаются от места лежания скрипта (работает и на Windows, и на macOS).
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
TEMPLATES_DIR = BASE_DIR / "templates"
OUTPUT_DIR = BASE_DIR / "output"

# Плейсхолдер вида {{ key }} (пробелы внутри скобок допускаются).
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


def init() -> None:
    """Создаёт папки data, templates и output, если их ещё нет."""
    for directory in (DATA_DIR, TEMPLATES_DIR, OUTPUT_DIR):
        directory.mkdir(exist_ok=True)


def list_files(directory: Path, suffixes: tuple[str, ...]) -> list[Path]:
    """Возвращает файлы нужных расширений в папке, отсортированные по имени."""
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in suffixes
    )


def choose(title: str, items: list[str]) -> int:
    """Печатает нумерованное меню и возвращает индекс выбора (с нуля)."""
    print(f"\n{title}")
    for number, item in enumerate(items, start=1):
        print(f"  {number}. {item}")
    while True:
        answer = input("Выберите номер: ").strip()
        if answer.isdigit() and 1 <= int(answer) <= len(items):
            return int(answer) - 1
        print(f"Ошибка: введите число от 1 до {len(items)}.")


def load_records(path: Path) -> list[dict[str, str]]:
    """Читает CSV (csv.DictReader) или JSON (json) в список словарей-записей."""
    if path.suffix.lower() == ".csv":
        # utf-8-sig одинаково читает и чистый UTF-8, и файл с BOM из Excel.
        with path.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    # JSON может быть либо списком записей, либо одной записью.
    return data if isinstance(data, list) else [data]


def fill_template(template: str, record: dict[str, str]) -> tuple[str, list[str]]:
    """Подставляет поля записи в плейсхолдеры; возвращает HTML и список незаполненных."""
    context = {key: str(value) for key, value in record.items()}
    # Итог считает сам скрипт: цена x количество (если поля можно превратить в числа).
    try:
        context["total"] = f"{float(record['price']) * int(record['qty']):.2f}"
    except (KeyError, TypeError, ValueError):
        pass

    leftovers: list[str] = []

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in context:
            return context[key]
        leftovers.append(key)
        return match.group(0)

    return PLACEHOLDER_RE.sub(replace, template), leftovers


def render_pdf(html_text: str, output_path: Path) -> None:
    """Рендерит HTML в PDF через WeasyPrint и сохраняет результат в output_path."""
    HTML(string=html_text, base_url=str(BASE_DIR)).write_pdf(output_path)


def open_pdf(path: Path) -> None:
    """Автоматически открывает готовый PDF системной программой просмотра."""
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.run(["open", path], check=False)
    else:
        subprocess.run(["xdg-open", path], check=False)


def main() -> int:
    """Точка входа: меню выбора данных, шаблона и записи -> PDF -> автозапуск просмотра."""
    init()

    data_files = list_files(DATA_DIR, (".csv", ".json"))
    if not data_files:
        print(f"Ошибка: в папке {DATA_DIR} нет файлов .csv или .json.", file=sys.stderr)
        return 1
    template_files = list_files(TEMPLATES_DIR, (".html",))
    if not template_files:
        print(f"Ошибка: в папке {TEMPLATES_DIR} нет HTML-шаблонов.", file=sys.stderr)
        return 1

    data_path = data_files[choose("Файлы с данными:", [path.name for path in data_files])]
    template_path = template_files[
        choose("HTML-шаблоны:", [path.name for path in template_files])
    ]

    try:
        records = load_records(data_path)
    except (OSError, ValueError, json.JSONDecodeError, csv.Error) as error:
        print(f"Ошибка: не удалось прочитать {data_path.name}: {error}", file=sys.stderr)
        return 1
    if not records:
        print(f"Ошибка: в файле {data_path.name} нет записей.", file=sys.stderr)
        return 1

    # Нумерованный список записей: «id — название».
    labels = [
        f"{record.get('invoice_id', index + 1)} - {record.get('product', 'без названия')}"
        for index, record in enumerate(records)
    ]
    record = records[choose("Записи для чека:", labels)]

    try:
        template_text = template_path.read_text(encoding="utf-8")
    except OSError as error:
        print(f"Ошибка: не удалось прочитать шаблон: {error}", file=sys.stderr)
        return 1

    html_text, leftovers = fill_template(template_text, record)
    if leftovers:
        unique = ", ".join(sorted(set(leftovers)))
        print(f"Предупреждение: нет данных для плейсхолдеров: {unique}")

    invoice_id = str(record.get("invoice_id", "1"))
    output_path = OUTPUT_DIR / f"check-{invoice_id}.pdf"
    try:
        with quiet_stderr():
            render_pdf(html_text, output_path)
    except Exception as error:  # WeasyPrint поднимает разные ошибки рендера
        print(f"Ошибка: не удалось создать PDF: {error}", file=sys.stderr)
        return 1

    print(f"PDF создан: {output_path}")
    open_pdf(output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
