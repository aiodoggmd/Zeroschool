"""Точка входа приложения «Напоминалка»: база, уведомления и окно."""

import logging
import queue
from pathlib import Path

from database import ReminderDatabase, default_db_path
from gui import ReminderApp
from notifications import NotificationManager

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def configure_logging(data_dir: Path) -> None:
    """Настраивает логгер napominalka: файл reminders.log в каталоге данных."""
    logger = logging.getLogger("napominalka")
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(data_dir / "reminders.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logger.addHandler(handler)


def main() -> None:
    """Создаёт очередь, базу, менеджер уведомлений и окно, затем запускает их."""
    db_path = default_db_path()
    configure_logging(db_path.parent)
    logger = logging.getLogger("napominalka")
    logger.info("Программа запущена")

    ui_queue: queue.Queue = queue.Queue()
    database = ReminderDatabase(db_path)
    notifications = NotificationManager(db_path, ui_queue)
    app = ReminderApp(database, notifications, ui_queue)
    notifications.start_monitoring()
    try:
        app.run()
    finally:
        notifications.stop_monitoring()
        database.close()
        logger.info("Программа остановлена")


if __name__ == "__main__":
    main()
notifications.py
"""Фоновый мониторинг напоминаний и отправка уведомлений."""

import logging
import queue
import sqlite3
import threading
import winsound
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from database import ReminderDatabase, TIME_FORMAT

logger = logging.getLogger("napominalka")


class NotificationManager:
    """Следит за напоминаниями в фоновом потоке и шлёт уведомления."""

    def __init__(
        self,
        db_path: Path,
        ui_queue: queue.Queue,
        toast_sender: Callable[[str, str], None] | None = None,
    ) -> None:
        """Сохраняет путь к базе, очередь интерфейса и подменённого отправителя."""
        self._db_path = db_path
        self._ui_queue = ui_queue
        self._toast_sender = toast_sender
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._database: ReminderDatabase | None = None

    def start_monitoring(self) -> None:
        """Запускает daemon-поток мониторинга, повторный вызов безопасен."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="monitoring", daemon=True)
        self._thread.start()

    def stop_monitoring(self) -> None:
        """Останавливает поток, ждёт до 2 секунд и закрывает его соединение."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        if self._database is not None:
            self._database.close()
            self._database = None

    def _run(self) -> None:
        """Работа потока: своё соединение с базой и опрос раз в секунду."""
        self._database = ReminderDatabase(self._db_path)
        try:
            while not self._stop_event.wait(1.0):
                now = datetime.now().strftime(TIME_FORMAT)
                try:
                    self._check_reminders(now)
                except sqlite3.Error as error:
                    logger.error("Ошибка базы данных при мониторинге: %s", error)
        finally:
            if self._database is not None:
                self._database.close()
                self._database = None

    def _check_reminders(self, now: str) -> None:
        """Помечает просроченные и ставит в очередь уведомление по первой записи."""
        if self._database is None:
            self._database = ReminderDatabase(self._db_path)
        self._database.mark_overdue(now)
        if self._queue_has_popup():
            return
        due = self._database.get_due_reminders(now)
        if not due:
            return
        reminder = due[0]
        reminder_id, title, description = reminder[0], reminder[1], reminder[2]
        if self._show_notification(title, description):
            self._database.mark_notified(reminder_id, now)
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            self._ui_queue.put(("refresh",))
        else:
            self._show_popup(reminder_id)

    def _queue_has_popup(self) -> bool:
        """Проверяет, есть ли в очереди команда popup, не извлекая её."""
        with self._ui_queue.mutex:
            return any(
                isinstance(item, tuple) and item and item[0] == "popup"
                for item in self._ui_queue.queue
            )

    def _show_notification(self, title: str, description: str) -> bool:
        """Показывает системное уведомление, возвращает успех."""
        try:
            if self._toast_sender is not None:
                self._toast_sender(title, description)
            else:
                from winotify import Notification

                Notification(
                    app_id="Напоминалка",
                    title=title,
                    msg=description,
                    duration="short",
                ).show()
            return True
        except Exception as error:
            logger.error("Не удалось показать уведомление: %s", error)
            return False

    def _show_popup(self, reminder_id: int) -> None:
        """Кладёт команду popup в очередь интерфейса, ничего не рисуя."""
        self._ui_queue.put(("popup", reminder_id))

    def show_manual_notification(self, title: str, description: str) -> None:
        """Показывает уведомление без обращения к базе данных."""
        if self._show_notification(title, description):
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            self._ui_queue.put(("refresh",))

    def test_notification(self) -> None:
        """Шлёт тестовое уведомление «Тест» / «Проверка уведомления»."""
        self.show_manual_notification("Тест", "Проверка уведомления")