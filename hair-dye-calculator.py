import math
import sys

ERROR = "Ошибка: введи положительное число граммов и пропорцию 1:1 или 1:2"
RATIOS = {"1:1": 1.0, "1:2": 2.0}


def fail():
    print(ERROR)
    sys.exit(1)


def fmt(value):
    value = round(value, 1)
    if value == int(value):
        return str(int(value))
    return f"{value:.1f}"


def ask(prompt):
    try:
        return input(prompt).strip()
    except EOFError:
        fail()


def main():
    if len(sys.argv) == 3:
        weight_text, ratio = sys.argv[1], sys.argv[2]
    elif len(sys.argv) == 1:
        weight_text = ask("Граммы краски: ")
        ratio = ask("Пропорция (1:1 или 1:2): ")
    else:
        fail()

    try:
        weight = float(weight_text.replace(",", "."))
    except ValueError:
        fail()

    if not math.isfinite(weight) or weight <= 0 or ratio not in RATIOS:
        fail()

    oxide = weight * RATIOS[ratio]
    total = weight + oxide

    print(f"Краска: {fmt(weight)} г")
    print(f"Оксид: {fmt(oxide)} г")
    print(f"Пропорция: {ratio}")
    print(f"Всего: {fmt(total)} г")


if __name__ == "__main__":
    main()