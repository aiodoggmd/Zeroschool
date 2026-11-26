"""Тесты приложения «Напоминалка»: правила срабатывания, база и уведомления."""

import logging
import queue
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from database import (
    STATUS_CANCELLED,
    STATUS_DONE,
    STATUS_OVERDUE,
    STATUS_WAITING,
    ReminderDatabase,
    classify_reminder,
)
from notifications import NotificationManager

logging.getLogger("napominalka").addHandler(logging.NullHandler())


def format_time(moment: datetime) -> str:
    """Возвращает местное время в формате YYYY-MM-DDTHH:MM:SS."""
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def drain_queue(ui_queue: queue.Queue) -> list:
    """Полностью опустошает очередь и возвращает её содержимое."""
    items = []
    while True:
        try:
            items.append(ui_queue.get_nowait())
        except queue.Empty:
            return items


class ClassifyReminderTest(unittest.TestCase):
    """Проверка правил срабатывания classify_reminder."""

    def test_exact_time_notifies(self) -> None:
        """В момент срабатывания — notify."""
        result = classify_reminder(STATUS_WAITING, "2026-11-26T14:05:00", None, "2026-11-26T14:05:00")
        self.assertEqual(result, "notify")

    def test_fifty_nine_seconds_notifies(self) -> None:
        """Через 59 секунд — всё ещё notify."""
        result = classify_reminder(STATUS_WAITING, "2026-11-26T14:05:00", None, "2026-11-26T14:05:59")
        self.assertEqual(result, "notify")

    def test_sixty_seconds_overdue_without_notification(self) -> None:
        """Через 60 секунд без уведомления — overdue."""
        result = classify_reminder(STATUS_WAITING, "2026-11-26T14:05:00", None, "2026-11-26T14:06:00")
        self.assertEqual(result, "overdue")

    def test_fifty_nine_seconds_with_notification_none(self) -> None:
        """Показанное уведомление на 59-й секунде повторно не выдаётся."""
        result = classify_reminder(
            STATUS_WAITING, "2026-11-26T14:05:00", "2026-11-26T14:05:00", "2026-11-26T14:05:59"
        )
        self.assertEqual(result, "none")

    def test_sixty_seconds_with_notification_overdue(self) -> None:
        """На 60-й секунде даже показанное уведомление становится overdue."""
        result = classify_reminder(
            STATUS_WAITING, "2026-11-26T14:05:00", "2026-11-26T14:05:00", "2026-11-26T14:06:00"
        )
        self.assertEqual(result, "overdue")

    def test_done_status_none(self) -> None:
        """Статус «Готово» не срабатывает."""
        result = classify_reminder(STATUS_DONE, "2026-11-26T14:05:00", None, "2026-11-26T15:00:00")
        self.assertEqual(result, "none")

    def test_cancelled_status_none(self) -> None:
        """Статус «Отменено» не срабатывает."""
        result = classify_reminder(STATUS_CANCELLED, "2026-11-26T14:05:00", None, "2026-11-26T15:00:00")
        self.assertEqual(result, "none")

    def test_overdue_status_none(self) -> None:
        """Статус «Просрочено» не срабатывает повторно."""
        result = classify_reminder(STATUS_OVERDUE, "2026-11-26T14:05:00", None, "2026-11-26T15:00:00")
        self.assertEqual(result, "none")


class ReminderDatabaseTest(unittest.TestCase):
    """Проверка базы данных напоминаний."""

    def setUp(self) -> None:
        """Создаёт временную папку и базу данных."""
        self._temp_dir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._temp_dir.name) / "reminders.db"
        self._database = ReminderDatabase(self._db_path)

    def tearDown(self) -> None:
        """Закрывает базу и удаляет временную папку."""
        self._database.close()
        self._temp_dir.cleanup()

    def test_add_reminder_fields(self) -> None:
        """Новое напоминание: статус «Ожидает», notified_at пустой, описание пустое."""
        reminder_id = self._database.add_reminder("Позвонить врачу", "", "2026-11-26T14:05:00")
        row = self._database.get_reminder_by_id(reminder_id)
        self.assertIsNotNone(row)
        self.assertEqual(row[1], "Позвонить врачу")
        self.assertEqual(row[2], "")
        self.assertEqual(row[3], "2026-11-26T14:05:00")
        self.assertEqual(row[4], STATUS_WAITING)
        self.assertRegex(row[5], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
        self.assertIsNone(row[6])

    def test_title_keeps_quotes(self) -> None:
        """Кавычки в заголовке сохраняются буквально."""
        title = 'Цитата "в двойных кавычках"'
        reminder_id = self._database.add_reminder(title, "описание", "2026-11-26T14:05:00")
        row = self._database.get_reminder_by_id(reminder_id)
        self.assertEqual(row[1], title)

    def test_empty_title_rejected(self) -> None:
        """Пустой заголовок после обрезки пробелов отклоняется."""
        with self.assertRaises(ValueError):
            self._database.add_reminder("   ", "", "2026-11-26T14:05:00")

    def test_bad_time_rejected(self) -> None:
        """Неразбираемое время срабатывания отклоняется."""
        with self.assertRaises(ValueError):
            self._database.add_reminder("Заголовок", "", "вчера")

    def test_get_due_reminders_sorted(self) -> None:
        """Срабатываемые напоминания идут по времени, затем по id."""
        self._database.add_reminder("Позднее", "", "2026-11-26T14:10:00")
        self._database.add_reminder("Раннее", "", "2026-11-26T14:05:00")
        self._database.add_reminder("Тоже раннее", "", "2026-11-26T14:05:00")
        done_id = self._database.add_reminder("Готовое", "", "2026-11-26T14:00:00")
        self._database.update_status(done_id, STATUS_DONE)
        due = self._database.get_due_reminders("2026-11-26T14:05:59")
        self.assertEqual([row[1] for row in due], ["Раннее", "Тоже раннее"])
        self.assertEqual(due[0][0] < due[1][0], True)

    def test_no_reissue_after_mark_notified(self) -> None:
        """После mark_notified напоминание повторно не выдаётся."""
        reminder_id = self._database.add_reminder("Проверка", "", "2026-11-26T14:05:00")
        now = "2026-11-26T14:05:30"
        self.assertEqual(len(self._database.get_due_reminders(now)), 1)
        self._database.mark_notified(reminder_id, now)
        self.assertEqual(self._database.get_due_reminders(now), [])

    def test_mark_overdue_counts_and_updates(self) -> None:
        """mark_overdue переводит созревшие строки и возвращает их число."""
        self._database.add_reminder("Старое", "", "2026-11-26T14:00:00")
        self._database.add_reminder("Тоже старое", "", "2026-11-26T14:04:00")
        self._database.add_reminder("Будущее", "", "2026-11-26T15:00:00")
        changed = self._database.mark_overdue("2026-11-26T14:05:00")
        self.assertEqual(changed, 2)
        self.assertEqual(self._database.get_reminders_count(STATUS_OVERDUE), 2)
        self.assertEqual(self._database.get_reminders_count(STATUS_WAITING), 1)

    def test_done_status_untouched_by_mark_overdue(self) -> None:
        """Статус «Готово» не меняется при mark_overdue."""
        reminder_id = self._database.add_reminder("Готовое", "", "2026-11-26T14:00:00")
        self._database.update_status(reminder_id, STATUS_DONE)
        changed = self._database.mark_overdue("2026-11-26T15:00:00")
        self.assertEqual(changed, 0)
        row = self._database.get_reminder_by_id(reminder_id)
        self.assertEqual(row[4], STATUS_DONE)

    def test_sort_by_due_time(self) -> None:
        """Сортировка по времени срабатывания, затем по id."""
        first = (2, "Б", "", "2026-11-26T14:10:00", STATUS_WAITING, "", None)
        second = (1, "А", "", "2026-11-26T14:05:00", STATUS_WAITING, "", None)
        third = (3, "В", "", "2026-11-26T14:05:00", STATUS_WAITING, "", None)
        result = self._database.sort_by_due_time([first, third, second])
        self.assertEqual([item[0] for item in result], [1, 3, 2])

    def test_get_reminders_count_with_and_without_filter(self) -> None:
        """Счётчик считает всё и по конкретному статусу."""
        self._database.add_reminder("Одно", "", "2026-11-26T14:05:00")
        self._database.add_reminder("Два", "", "2026-11-26T14:10:00")
        done_id = self._database.add_reminder("Три", "", "2026-11-26T14:15:00")
        self._database.update_status(done_id, STATUS_DONE)
        self.assertEqual(self._database.get_reminders_count(), 3)
        self.assertEqual(self._database.get_reminders_count(STATUS_WAITING), 2)
        self.assertEqual(self._database.get_reminders_count(STATUS_DONE), 1)

    def test_delete_reminder(self) -> None:
        """Удалённое напоминание больше не находится."""
        reminder_id = self._database.add_reminder("Удалить", "", "2026-11-26T14:05:00")
        self._database.delete_reminder(reminder_id)
        self.assertIsNone(self._database.get_reminder_by_id(reminder_id))
        self.assertEqual(self._database.get_reminders_count(), 0)

    def test_unknown_status_rejected(self) -> None:
        """Неизвестный статус отклоняется через ValueError."""
        reminder_id = self._database.add_reminder("Проверка", "", "2026-11-26T14:05:00")
        with self.assertRaises(ValueError):
            self._database.update_status(reminder_id, "Неизвестно")


class NotificationManagerTest(unittest.TestCase):
    """Проверка менеджера уведомлений на подменённом отправителе."""

    def setUp(self) -> None:
        """Создаёт временную папку, базу и очередь команд."""
        self._temp_dir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._temp_dir.name) / "reminders.db"
        self._queue: queue.Queue = queue.Queue()
        self._managers: list[NotificationManager] = []

    def tearDown(self) -> None:
        """Останавливает менеджеры, закрывает базу и удаляет папку."""
        for manager in self._managers:
            manager.stop_monitoring()
        self._temp_dir.cleanup()

    def _make_manager(self, toast_sender) -> NotificationManager:
        """Создаёт менеджер с подменённым отправителем уведомлений."""
        manager = NotificationManager(self._db_path, self._queue, toast_sender=toast_sender)
        self._managers.append(manager)
        return manager

    def test_failing_sender_queues_popup(self) -> None:
        """Падающий отправитель кладёт popup и не пишет notified_at."""
        database = ReminderDatabase(self._db_path)
        reminder_id = database.add_reminder("Проверка", "", format_time(datetime.now()))
        now = format_time(datetime.now())

        def failing_sender(title: str, description: str) -> None:
            raise RuntimeError("нет тостов")

        manager = self._make_manager(failing_sender)
        manager._check_reminders(now)
        items = drain_queue(self._queue)
        self.assertIn(("popup", reminder_id), items)
        row = database.get_reminder_by_id(reminder_id)
        self.assertIsNone(row[6])
        database.close()

    def test_success_sender_writes_notified(self) -> None:
        """Успешный отправитель пишет notified_at и не кладёт popup."""
        database = ReminderDatabase(self._db_path)
        reminder_id = database.add_reminder("Проверка", "", format_time(datetime.now()))
        now = format_time(datetime.now())
        sent: list[tuple[str, str]] = []

        def success_sender(title: str, description: str) -> None:
            sent.append((title, description))

        manager = self._make_manager(success_sender)
        manager._check_reminders(now)
        items = drain_queue(self._queue)
        self.assertNotIn(("popup", reminder_id), items)
        self.assertEqual(len(sent), 1)
        row = database.get_reminder_by_id(reminder_id)
        self.assertIsNotNone(row[6])
        database.close()

    def test_sixty_second_old_record_overdue_without_popup(self) -> None:
        """Запись возрастом 60 секунд становится «Просрочено» без popup."""
        database = ReminderDatabase(self._db_path)
        now = datetime.now()
        reminder_id = database.add_reminder("Просроченное", "", format_time(now - timedelta(seconds=60)))
        called: list[tuple[str, str]] = []

        def success_sender(title: str, description: str) -> None:
            called.append((title, description))

        manager = self._make_manager(success_sender)
        manager._check_reminders(format_time(now))
        items = drain_queue(self._queue)
        self.assertEqual(items, [])
        self.assertEqual(called, [])
        row = database.get_reminder_by_id(reminder_id)
        self.assertEqual(row[4], STATUS_OVERDUE)
        database.close()


if __name__ == "__main__":
    unittest.main()