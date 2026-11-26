"""База данных напоминаний: таблица reminders и правила срабатывания."""

import logging
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger("napominalka")

STATUS_WAITING = "Ожидает"
STATUS_DONE = "Готово"
STATUS_OVERDUE = "Просрочено"
STATUS_CANCELLED = "Отменено"

VALID_STATUSES = (STATUS_WAITING, STATUS_DONE, STATUS_OVERDUE, STATUS_CANCELLED)

TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"


def classify_reminder(status: str, remind_time: str, notified_at: str | None, now: str) -> str:
    """Возвращает notify, overdue или none по правилу срабатывания."""
    if status != STATUS_WAITING:
        return "none"
    remind_moment = datetime.fromisoformat(remind_time)
    now_moment = datetime.fromisoformat(now)
    if now_moment >= remind_moment + timedelta(seconds=60):
        return "overdue"
    if not notified_at and now_moment >= remind_moment:
        return "notify"
    return "none"


def default_db_path() -> Path:
    """Возвращает путь к reminders.db в каталоге данных приложения."""
    if getattr(sys, "frozen", False):
        data_dir = Path(sys.executable).parent
    else:
        data_dir = Path(__file__).resolve().parent
    return data_dir / "reminders.db"


class ReminderDatabase:
    """Соединение с SQLite и операции над напоминаниями."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        """Открывает базу по пути или по правилу каталога данных."""
        self._db_path = Path(db_path) if db_path is not None else default_db_path()
        self._connection = sqlite3.connect(self._db_path, timeout=5)
        self._connection.execute("PRAGMA journal_mode=WAL")
        self.init_database()

    def init_database(self) -> None:
        """Создаёт таблицу reminders, если её ещё нет."""
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                remind_time TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                notified_at TEXT
            )
            """
        )
        self._connection.commit()

    def add_reminder(self, title: str, description: str, remind_time: str) -> int:
        """Добавляет напоминание в статусе «Ожидает» и возвращает его id."""
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Пустой заголовок")
        try:
            datetime.fromisoformat(remind_time)
        except ValueError as error:
            raise ValueError("Неразбираемое время") from error
        created_at = datetime.now().strftime(TIME_FORMAT)
        cursor = self._connection.execute(
            """
            INSERT INTO reminders (title, description, remind_time, status, created_at, notified_at)
            VALUES (?, ?, ?, ?, ?, NULL)
            """,
            (clean_title, description or "", remind_time, STATUS_WAITING, created_at),
        )
        self._connection.commit()
        return int(cursor.lastrowid)

    def get_all_reminders(self) -> list[tuple]:
        """Возвращает все напоминания по возрастанию времени и id."""
        cursor = self._connection.execute(
            """
            SELECT id, title, description, remind_time, status, created_at, notified_at
            FROM reminders
            ORDER BY remind_time, id
            """
        )
        return list(cursor.fetchall())

    def get_due_reminders(self, now: str) -> list[tuple]:
        """Возвращает напоминания, которые по правилу пора показать (notify)."""
        cursor = self._connection.execute(
            """
            SELECT id, title, description, remind_time, status, created_at, notified_at
            FROM reminders
            ORDER BY remind_time, id
            """
        )
        due = []
        for row in cursor.fetchall():
            try:
                decision = classify_reminder(row[4], row[3], row[6], now)
            except ValueError:
                logger.warning("Пропущена строка %s с неразбираемым временем: %s", row[0], row[3])
                continue
            if decision == "notify":
                due.append(row)
        return due

    def sort_by_due_time(self, reminders: list[tuple]) -> list[tuple]:
        """Сортирует напоминания по времени срабатывания, затем по id."""
        return sorted(reminders, key=lambda item: (item[3], item[0]))

    def update_status(self, reminder_id: int, status: str) -> None:
        """Меняет статус напоминания, notified_at не трогает."""
        if status not in VALID_STATUSES:
            raise ValueError(f"Неизвестный статус: {status}")
        self._connection.execute(
            "UPDATE reminders SET status = ? WHERE id = ?",
            (status, reminder_id),
        )
        self._connection.commit()

    def delete_reminder(self, reminder_id: int) -> None:
        """Удаляет напоминание по id."""
        self._connection.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
        self._connection.commit()

    def mark_overdue(self, now: str) -> int:
        """Переводит созревшие напоминания в «Просрочено» и возвращает число."""
        cursor = self._connection.execute(
            """
            SELECT id, title, description, remind_time, status, created_at, notified_at
            FROM reminders
            """
        )
        changed_ids = []
        for row in cursor.fetchall():
            try:
                decision = classify_reminder(row[4], row[3], row[6], now)
            except ValueError:
                logger.warning("Пропущена строка %s с неразбираемым временем: %s", row[0], row[3])
                continue
            if decision == "overdue":
                changed_ids.append(row[0])
        for reminder_id in changed_ids:
            self._connection.execute(
                "UPDATE reminders SET status = ? WHERE id = ?",
                (STATUS_OVERDUE, reminder_id),
            )
        self._connection.commit()
        return len(changed_ids)

    def mark_notified(self, reminder_id: int, notified_at: str) -> None:
        """Записывает время показа уведомления."""
        self._connection.execute(
            "UPDATE reminders SET notified_at = ? WHERE id = ?",
            (notified_at, reminder_id),
        )
        self._connection.commit()

    def get_reminder_by_id(self, reminder_id: int) -> tuple | None:
        """Возвращает напоминание по id или None."""
        cursor = self._connection.execute(
            """
            SELECT id, title, description, remind_time, status, created_at, notified_at
            FROM reminders
            WHERE id = ?
            """,
            (reminder_id,),
        )
        return cursor.fetchone()

    def get_reminders_count(self, status: str | None = None) -> int:
        """Считает все напоминания или только с указанным статусом."""
        if status is None:
            cursor = self._connection.execute("SELECT COUNT(*) FROM reminders")
        else:
            cursor = self._connection.execute(
                "SELECT COUNT(*) FROM reminders WHERE status = ?",
                (status,),
            )
        row = cursor.fetchone()
        return int(row[0])

    def close(self) -> None:
        """Закрывает соединение; повторный вызов безопасен."""
        if self._connection is not None:
            self._connection.close()
            self._connection = None  # type: ignore[assignment]