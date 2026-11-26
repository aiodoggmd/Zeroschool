"""Обработчик CLI: argparse-команды add, get, list, delete, new."""

import argparse
import secrets
import sqlite3
import string
import sys
from getpass import getpass
from pathlib import Path

import auth
import crypto
import db

# Алфавит для генерации случайных паролей: буквы без похожих глифов и цифры.
GENERATOR_ALPHABET = string.ascii_letters + string.digits + "!@#$%^&*"
# Длина генерируемого пароля по умолчанию.
DEFAULT_LENGTH = 16


def build_parser() -> argparse.ArgumentParser:
    """Создаёт аргументный парсер с подкомандами приложения."""
    parser = argparse.ArgumentParser(
        prog="password-manager",
        description="Хранение паролей в SQLite с шифрованием Fernet",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    add_parser = subparsers.add_parser("add", help="добавить запись")
    add_parser.add_argument("service", help="название сервиса")
    add_parser.add_argument("login", help="логин")

    get_parser = subparsers.add_parser("get", help="показать логин и пароль")
    get_parser.add_argument("service", help="название сервиса")

    subparsers.add_parser("list", help="показать список сервисов")

    delete_parser = subparsers.add_parser("delete", help="удалить запись")
    delete_parser.add_argument("service", help="название сервиса")

    new_parser = subparsers.add_parser("new", help="сгенерировать случайный пароль")
    new_parser.add_argument(
        "--length",
        type=int,
        default=DEFAULT_LENGTH,
        help=f"длина пароля (по умолчанию {DEFAULT_LENGTH})",
    )
    return parser


def generate_password(length: int) -> str:
    """Случайный пароль нужной длины из GENERATOR_ALPHABET."""
    if length < 4:
        raise ValueError("Длина пароля должна быть не меньше 4")
    return "".join(secrets.choice(GENERATOR_ALPHABET) for _ in range(length))


def authenticate(connection: sqlite3.Connection) -> None:
    """Первый запуск — задать мастер-пароль, остальные — проверить ввод."""
    master = db.get_master(connection)
    if master is None:
        _, salt, password_hash = auth.prompt_new_master()
        db.save_master(connection, salt, password_hash)
        print("Мастер-пароль сохранён.")
    else:
        salt, password_hash = master
        auth.prompt_existing_master(salt, password_hash)


def command_add(connection: sqlite3.Connection, key: bytes, args: argparse.Namespace) -> None:
    """Добавляет запись: service, login и зашифрованный пароль."""
    encrypted = crypto.encrypt_password(key, _prompt_record_password())
    try:
        db.add_record(connection, args.service, args.login, encrypted)
    except sqlite3.IntegrityError:
        print(f"Ошибка: сервис «{args.service}» уже существует.", file=sys.stderr)
        return
    print(f"Запись «{args.service}» сохранена.")


def _prompt_record_password() -> str:
    """Спрашивает пароль записи без эха."""
    password = getpass("Пароль для записи: ")
    if not password:
        raise ValueError("Пароль не может быть пустым")
    return password


def command_get(connection: sqlite3.Connection, key: bytes, args: argparse.Namespace) -> None:
    """Показывает логин и расшифрованный пароль сервиса."""
    record = db.get_record(connection, args.service)
    if record is None:
        print(f"Ошибка: сервис «{args.service}» не найден.", file=sys.stderr)
        return
    login, token = record
    try:
        plain = crypto.decrypt_password(key, token)
    except crypto.InvalidToken:
        print("Ошибка: не удалось расшифровать пароль (файл .key подменён?).", file=sys.stderr)
        return
    print(f"Сервис: {args.service}")
    print(f"Логин: {login}")
    print(f"Пароль: {plain}")


def command_list(connection: sqlite3.Connection, key: bytes, args: argparse.Namespace) -> None:
    """Показывает список всех сервисов."""
    services = db.list_services(connection)
    if not services:
        print("Записей пока нет.")
        return
    for service in services:
        print(service)


def command_delete(connection: sqlite3.Connection, key: bytes, args: argparse.Namespace) -> None:
    """Удаляет запись сервиса."""
    if db.delete_record(connection, args.service):
        print(f"Запись «{args.service}» удалена.")
    else:
        print(f"Ошибка: сервис «{args.service}» не найден.", file=sys.stderr)


def command_new(connection: sqlite3.Connection, key: bytes, args: argparse.Namespace) -> None:
    """Генерирует случайный пароль и показывает его."""
    # ValueError (например, длина < 4) поднимается в main и даёт exit 1.
    print(generate_password(args.length))


# Таблица: команда → функция-обработчик.
COMMANDS = {
    "add": command_add,
    "get": command_get,
    "list": command_list,
    "delete": command_delete,
    "new": command_new,
}


def main(argv: list[str] | None = None) -> int:
    """Точка входа: разбор аргументов, вход в система и запуск команды."""
    parser = build_parser()
    args = parser.parse_args(argv)
    base_dir = Path(__file__).resolve().parent
    try:
        connection = db.connect(db.get_db_path(base_dir))
        try:
            key = crypto.load_or_create_key(crypto.get_key_path(base_dir))
            authenticate(connection)
            handler = COMMANDS[args.command]
            handler(connection, key, args)
        finally:
            connection.close()
    except ValueError as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    except sqlite3.Error as error:
        print(f"Ошибка базы данных: {error}", file=sys.stderr)
        return 1
    return 0