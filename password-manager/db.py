"""Работа с базой данных SQLite: таблицы master и records."""

import sqlite3
from pathlib import Path

# Имя файла базы данных рядом с программой.
DB_FILENAME = "passwords.db"


def get_db_path(base_dir: Path) -> Path:
    """Возвращает путь к файлу базы данных в каталоге программы."""
    return base_dir / DB_FILENAME


def connect(db_path: Path) -> sqlite3.Connection:
    """Открывает базу (создаёт файл, если нет) и создаёт таблицы."""
    connection = sqlite3.connect(db_path)
    init_tables(connection)
    return connection


def init_tables(connection: sqlite3.Connection) -> None:
    """Создаёт таблицы master и records, если их ещё нет."""
    # master — ровно одна строка (id=1): соль и хеш мастер-пароля.
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS master (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            salt BLOB NOT NULL,
            password_hash BLOB NOT NULL
        )
        """
    )
    # records — записи о сервисах; service уникальна (UNIQUE).
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service TEXT NOT NULL UNIQUE,
            login TEXT NOT NULL,
            password BLOB NOT NULL
        )
        """
    )
    connection.commit()


def save_master(connection: sqlite3.Connection, salt: bytes, password_hash: bytes) -> None:
    """Сохраняет соль и хеш мастер-пароля (только при первом запуске)."""
    connection.execute(
        "INSERT INTO master (id, salt, password_hash) VALUES (1, ?, ?)",
        (salt, password_hash),
    )
    connection.commit()


def get_master(connection: sqlite3.Connection) -> tuple[bytes, bytes] | None:
    """Возвращает (salt, password_hash) или None, если мастер-пароль ещё не задан."""
    cursor = connection.execute("SELECT salt, password_hash FROM master WHERE id = 1")
    row = cursor.fetchone()
    if row is None:
        return None
    return bytes(row[0]), bytes(row[1])


def add_record(
    connection: sqlite3.Connection, service: str, login: str, password: bytes
) -> None:
    """Добавляет запись; при повторе сервиса IntegrityError (service уникальна)."""
    connection.execute(
        "INSERT INTO records (service, login, password) VALUES (?, ?, ?)",
        (service, login, password),
    )
    connection.commit()


def get_record(connection: sqlite3.Connection, service: str) -> tuple[str, bytes] | None:
    """Возвращает (login, зашифрованный пароль) или None, если сервиса нет."""
    cursor = connection.execute(
        "SELECT login, password FROM records WHERE service = ?",
        (service,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return str(row[0]), bytes(row[1])


def list_services(connection: sqlite3.Connection) -> list[str]:
    """Возвращает отсортированный список названий сервисов."""
    cursor = connection.execute("SELECT service FROM records ORDER BY service")
    return [str(row[0]) for row in cursor.fetchall()]


def delete_record(connection: sqlite3.Connection, service: str) -> bool:
    """Удаляет запись; True — если что-то удалилось, False — сервиса не было."""
    cursor = connection.execute("DELETE FROM records WHERE service = ?", (service,))
    connection.commit()
    return cursor.rowcount > 0
