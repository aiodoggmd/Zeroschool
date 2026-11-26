"""Аутентификация: мастер-пароль, соль и хеш PBKDF2-HMAC-SHA256."""

import hashlib
import hmac
import secrets
from getpass import getpass

# Количество итераций PBKDF2 (чем больше — тем медленнее подбор пароля).
PBKDF2_ITERATIONS = 200_000
# Размер соль в байтах.
SALT_BYTES = 16


def generate_salt() -> bytes:
    """Генерирует новую случайную соль для мастер-пароля."""
    return secrets.token_bytes(SALT_BYTES)


def hash_master(password: str, salt: bytes) -> bytes:
    """Считает хеш мастер-пароля PBKDF2-HMAC-SHA256 с указанной солью."""
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )


def verify_master(password: str, salt: bytes, password_hash: bytes) -> bool:
    """Проверяет мастер-пароль сравнением хешей с защитой от тайминг-атак."""
    candidate = hash_master(password, salt)
    return hmac.compare_digest(candidate, password_hash)


def prompt_new_master() -> tuple[str, bytes, bytes]:
    """Спрашивает новый мастер-пароль дважды и возвращает (пароль, соль, хеш)."""
    password = getpass("Задайте мастер-пароль: ")
    confirmation = getpass("Повторите мастер-пароль: ")
    if password != confirmation:
        raise ValueError("Пароли не совпадают, попробуйте ещё раз")
    if not password:
        raise ValueError("Мастер-пароль не может быть пустым")
    salt = generate_salt()
    return password, salt, hash_master(password, salt)


def prompt_existing_master(salt: bytes, password_hash: bytes) -> None:
    """Спрашивает мастер-пароль и проверяет его; при ошибке — ValueError."""
    password = getpass("Введите мастер-пароль: ")
    if not verify_master(password, salt, password_hash):
        raise ValueError("Неверный мастер-пароль")