"""Шифрование: Fernet-ключ в файле .key и шифрование паролей записей."""

from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

# Имя файла, в котором лежит ключ шифрования (создаётся автоматически).
KEY_FILENAME = ".key"


def get_key_path(base_dir: Path) -> Path:
    """Возвращает путь к файлу ключа .key в каталоге программы."""
    return base_dir / KEY_FILENAME


def load_or_create_key(key_path: Path) -> bytes:
    """Читает ключ из .key, а если файла нет — генерирует новый и сохраняет."""
    if key_path.exists():
        key = key_path.read_bytes().strip()
        # Проверяем, что файл действительно содержит валидный Fernet-ключ.
        Fernet(key)
        return key
    # Fernet.generate_key() создаёт 32 случайных байта в urlsafe-base64.
    key = Fernet.generate_key()
    key_path.write_bytes(key)
    return key


def encrypt_password(key: bytes, password: str) -> bytes:
    """Шифрует пароль ключом Fernet, возвращает зашифрованный токен."""
    fernet = Fernet(key)
    # Fernet сам добавляет метку времени, токен можно хранить как есть в BLOB.
    return fernet.encrypt(password.encode("utf-8"))


def decrypt_password(key: bytes, token: bytes) -> str:
    """Расшифровывает токен обратно в строку; при чужом ключе — InvalidToken."""
    fernet = Fernet(key)
    return fernet.decrypt(token).decode("utf-8")
