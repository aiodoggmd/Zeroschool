"""Главное окно приложения «Напоминалка» на Tkinter."""

import logging
import queue
import sqlite3
import tkinter as tk
import winsound
from datetime import datetime, timedelta
from tkinter import messagebox, ttk

from database import (
    STATUS_CANCELLED,
    STATUS_DONE,
    STATUS_OVERDUE,
    STATUS_WAITING,
    ReminderDatabase,
    TIME_FORMAT,
)
from notifications import NotificationManager

logger = logging.getLogger("napominalka")

DATE_FORMAT = "%Y-%m-%d"
HOUR_FORMAT = "%H:%M"
FILTER_VALUES = ("Все", STATUS_WAITING, STATUS_DONE, STATUS_OVERDUE, STATUS_CANCELLED)
POPUP_LIFETIME_MS = 30000


class ReminderApp:
    """Главное окно: таблица напоминаний, кнопки и всплывающие окна."""

    def __init__(
        self,
        database: ReminderDatabase,
        notifications: NotificationManager,
        ui_queue: queue.Queue,
    ) -> None:
        """Связывает базу, менеджер уведомлений и очередь интерфейса."""
        self._database = database
        self._notifications = notifications
        self._ui_queue = ui_queue
        self._root = tk.Tk()
        self._root.title("Напоминалка")
        self._root.geometry("900x600")
        self._root.minsize(900, 600)
        self._root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self._add_dialog: tk.Toplevel | None = None
        self._popup_window: tk.Toplevel | None = None
        self.setup_ui()

    def setup_ui(self) -> None:
        """Создаёт таблицу, кнопки, фильтр и строку статуса."""
        main = ttk.Frame(self._root, padding=8)
        main.grid(row=0, column=0, sticky="nsew")
        self._root.rowconfigure(0, weight=1)
        self._root.columnconfigure(0, weight=1)
        main.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)

        columns = ("id", "title", "description", "remind_time", "status")
        self._tree = ttk.Treeview(main, columns=columns, show="headings", selectmode="browse")
        headings = {
            "id": ("ID", 50),
            "title": ("Заголовок", 200),
            "description": ("Описание", 250),
            "remind_time": ("Время напоминания", 160),
            "status": ("Статус", 110),
        }
        for column, (text, width) in headings.items():
            self._tree.heading(column, text=text)
            self._tree.column(column, width=width, anchor="w")
        scrollbar = ttk.Scrollbar(main, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        self._tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self._tree.bind("<Double-1>", self.on_double_click)

        button_row = ttk.Frame(main)
        button_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        labels_and_commands = (
            ("Добавить", self.add_reminder),
            ("Удалить", self.delete_reminder),
            ("Готово", self.mark_as_done),
            ("Отменить напоминание", self.mark_as_cancelled),
            ("Обновить", self.refresh_reminders),
            ("Тест уведомления", self.test_notification),
        )
        for text, command in labels_and_commands:
            ttk.Button(button_row, text=text, command=command).pack(side="left", padx=(0, 6))

        filter_row = ttk.Frame(main)
        filter_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self._filter = ttk.Combobox(
            filter_row, values=FILTER_VALUES, state="readonly", width=12
        )
        self._filter.set("Все")
        self._filter.pack(side="left")
        self._filter.bind("<<ComboboxSelected>>", self._on_filter_change)
        for minutes in (1, 5, 15):
            ttk.Button(
                filter_row,
                text=f"+{minutes} минута" if minutes == 1 else f"+{minutes} минут",
                command=lambda m=minutes: self.set_quick_time(m),
            ).pack(side="right", padx=(6, 0))

        self._status_bar = ttk.Label(main, text="Всего: 0 | Ожидает: 0 | Просрочено: 0")
        self._status_bar.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

        self.refresh_reminders()
        self._root.after(1000, self.poll_notifications)

    def _on_filter_change(self, event: object) -> None:
        """Обновляет таблицу при смене фильтра."""
        self.refresh_reminders()

    def update_status_bar(self) -> None:
        """Пересчитывает строку статуса «Всего / Ожидает / Просрочено»."""
        total = self._database.get_reminders_count()
        waiting = self._database.get_reminders_count(STATUS_WAITING)
        overdue = self._database.get_reminders_count(STATUS_OVERDUE)
        self._status_bar.config(text=f"Всего: {total} | Ожидает: {waiting} | Просрочено: {overdue}")

    def test_notification(self) -> None:
        """Просит менеджер отправить тестовое уведомление, базу не трогает."""
        self._notifications.test_notification()

    def set_quick_time(self, minutes: int) -> None:
        """Открывает диалог добавления со сдвигом или заполняет уже открытый."""
        moment = datetime.now() + timedelta(minutes=minutes)
        if self._add_dialog is not None and self._add_dialog.winfo_exists():
            self._fill_dialog(moment)
        else:
            self._open_add_dialog(moment)

    def add_reminder(self) -> None:
        """Открывает единственное диалоговое окно добавления."""
        if self._add_dialog is not None and self._add_dialog.winfo_exists():
            self._add_dialog.lift()
            self._add_dialog.focus_force()
            return
        self._open_add_dialog(datetime.now() + timedelta(minutes=1))

    def _open_add_dialog(self, moment: datetime) -> None:
        """Создаёт диалог добавления и заполняет поля временем moment."""
        dialog = tk.Toplevel(self._root)
        dialog.title("Добавить напоминание")
        dialog.transient(self._root)
        dialog.resizable(False, False)
        self._add_dialog = dialog
        dialog.protocol("WM_DELETE_WINDOW", self._close_add_dialog)

        frame = ttk.Frame(dialog, padding=12)
        frame.grid(row=0, column=0, sticky="nsew")
        ttk.Label(frame, text="Заголовок").grid(row=0, column=0, sticky="w")
        self._entry_title = ttk.Entry(frame, width=40)
        self._entry_title.grid(row=0, column=1, sticky="ew", pady=2)
        ttk.Label(frame, text="Описание").grid(row=1, column=0, sticky="w")
        self._entry_description = ttk.Entry(frame, width=40)
        self._entry_description.grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Label(frame, text="Дата").grid(row=2, column=0, sticky="w")
        self._entry_date = ttk.Entry(frame, width=20)
        self._entry_date.grid(row=2, column=1, sticky="w", pady=2)
        ttk.Label(frame, text="Время").grid(row=3, column=0, sticky="w")
        self._entry_time = ttk.Entry(frame, width=20)
        self._entry_time.grid(row=3, column=1, sticky="w", pady=2)

        dialog_buttons = ttk.Frame(frame)
        dialog_buttons.grid(row=4, column=0, columnspan=2, sticky="e", pady=(10, 0))
        for minutes in (1, 5, 15):
            text = f"+{minutes} минута" if minutes == 1 else f"+{minutes} минут"
            ttk.Button(
                dialog_buttons,
                text=text,
                command=lambda m=minutes: self.set_quick_time(m),
            ).pack(side="left", padx=(0, 6))
        ttk.Button(dialog_buttons, text="Сохранить", command=self._save_from_dialog).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(dialog_buttons, text="Закрыть", command=self._close_add_dialog).pack(
            side="left"
        )

        self._fill_dialog(moment)
        self._entry_title.focus_force()

    def _fill_dialog(self, moment: datetime) -> None:
        """Заполняет поля даты и времени диалога."""
        if self._add_dialog is None or not self._add_dialog.winfo_exists():
            return
        self._entry_date.delete(0, "end")
        self._entry_date.insert(0, moment.strftime(DATE_FORMAT))
        self._entry_time.delete(0, "end")
        self._entry_time.insert(0, moment.strftime(HOUR_FORMAT))

    def _close_add_dialog(self) -> None:
        """Закрывает диалог добавления, если он открыт."""
        if self._add_dialog is not None and self._add_dialog.winfo_exists():
            self._add_dialog.destroy()
        self._add_dialog = None

    def _save_from_dialog(self) -> None:
        """Проверяет поля диалога и сохраняет напоминание."""
        title = self._entry_title.get().strip()
        if not title:
            messagebox.showinfo("Напоминалка", "Введите заголовок", parent=self._add_dialog)
            return
        date_text = self._entry_date.get().strip()
        time_text = self._entry_time.get().strip()
        try:
            moment = datetime.strptime(f"{date_text} {time_text}", "%Y-%m-%d %H:%M")
        except ValueError:
            messagebox.showinfo(
                "Напоминалка",
                "Введите дату и время как YYYY-MM-DD и HH:MM",
                parent=self._add_dialog,
            )
            return
        remind_time = moment.strftime(TIME_FORMAT)
        try:
            self._database.add_reminder(title, self._entry_description.get(), remind_time)
        except sqlite3.Error as error:
            self._report_db_error(error)
            return
        except ValueError as error:
            messagebox.showinfo("Напоминалка", str(error), parent=self._add_dialog)
            return
        self._close_add_dialog()
        self.refresh_reminders()

    def refresh_reminders(self) -> None:
        """Перечитывает базу и рисует таблицу с учётом фильтра."""
        try:
            reminders = self._database.get_all_reminders()
        except sqlite3.Error as error:
            self._report_db_error(error)
            return
        selected = self._filter.get()
        if selected != "Все":
            reminders = [row for row in reminders if row[4] == selected]
        reminders = self._database.sort_by_due_time(reminders)
        self._tree.delete(*self._tree.get_children())
        for row in reminders:
            self._tree.insert("", "end", iid=str(row[0]), values=row)
        self.update_status_bar()

    def _selected_id(self) -> int | None:
        """Возвращает id выбранной строки или None, если выбора нет."""
        selection = self._tree.selection()
        if not selection:
            messagebox.showinfo("Напоминалка", "Выберите напоминание")
            return None
        return int(selection[0])

    def mark_as_done(self) -> None:
        """Переводит выбранное напоминание в статус «Готово»."""
        reminder_id = self._selected_id()
        if reminder_id is None:
            return
        try:
            self._database.update_status(reminder_id, STATUS_DONE)
        except (sqlite3.Error, ValueError) as error:
            self._report_db_error(error)
            return
        self.refresh_reminders()

    def mark_as_cancelled(self) -> None:
        """Переводит выбранное напоминание в статус «Отменено»."""
        reminder_id = self._selected_id()
        if reminder_id is None:
            return
        try:
            self._database.update_status(reminder_id, STATUS_CANCELLED)
        except (sqlite3.Error, ValueError) as error:
            self._report_db_error(error)
            return
        self.refresh_reminders()

    def delete_reminder(self) -> None:
        """Удаляет выбранное напоминание после подтверждения."""
        reminder_id = self._selected_id()
        if reminder_id is None:
            return
        if not messagebox.askyesno("Напоминалка", "Удалить выбранное напоминание?"):
            return
        try:
            self._database.delete_reminder(reminder_id)
        except sqlite3.Error as error:
            self._report_db_error(error)
            return
        self.refresh_reminders()

    def on_double_click(self, event: object) -> None:
        """Открывает окно просмотра выбранного напоминания."""
        selection = self._tree.selection()
        if not selection:
            return
        try:
            reminder = self._database.get_reminder_by_id(int(selection[0]))
        except sqlite3.Error as error:
            self._report_db_error(error)
            return
        if reminder is None:
            return
        view = tk.Toplevel(self._root)
        view.title("Напоминание")
        view.transient(self._root)
        frame = ttk.Frame(view, padding=12)
        frame.grid(row=0, column=0, sticky="nsew")
        fields = (
            ("ID", reminder[0]),
            ("Заголовок", reminder[1]),
            ("Описание", reminder[2]),
            ("Время напоминания", reminder[3]),
            ("Статус", reminder[4]),
            ("Создано", reminder[5]),
            ("Уведомлено", reminder[6] if reminder[6] else ""),
        )
        for index, (label, value) in enumerate(fields):
            ttk.Label(frame, text=f"{label}:").grid(
                row=index, column=0, sticky="ne", padx=(0, 8), pady=2
            )
            ttk.Label(frame, text=str(value)).grid(
                row=index, column=1, sticky="w", pady=2
            )
        ttk.Button(frame, text="Закрыть", command=view.destroy).grid(
            row=len(fields), column=0, columnspan=2, sticky="e", pady=(10, 0)
        )
        view.focus_force()

    def poll_notifications(self) -> None:
        """Раз в секунду обновляет таблицу и разбирает очередь команд."""
        self.refresh_reminders()
        while True:
            try:
                command = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            if command[0] == "popup":
                self._handle_popup_command(command[1])
        self._root.after(1000, self.poll_notifications)

    def _handle_popup_command(self, reminder_id: int) -> None:
        """Показывает popup, если окно не открыто и запись всё ещё ждёт."""
        if self._popup_window is not None and self._popup_window.winfo_exists():
            return
        try:
            reminder = self._database.get_reminder_by_id(reminder_id)
        except sqlite3.Error as error:
            self._report_db_error(error)
            return
        if reminder is None or reminder[4] != STATUS_WAITING or reminder[6]:
            return
        self._show_popup_window(reminder)
        try:
            self._database.mark_notified(reminder_id, datetime.now().strftime(TIME_FORMAT))
        except sqlite3.Error as error:
            self._report_db_error(error)
            return
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        logger.info("shown id=%s channel=popup", reminder_id)
        self.refresh_reminders()

    def _show_popup_window(self, reminder: tuple) -> None:
        """Рисует всплывающее окно поверх остальных с автозакрытием через 30 секунд."""
        title = reminder[1]
        description = reminder[2]
        popup = tk.Toplevel(self._root)
        self._popup_window = popup
        popup.title(str(title))
        popup.attributes("-topmost", True)
        frame = ttk.Frame(popup, padding=14)
        frame.grid(row=0, column=0, sticky="nsew")
        ttk.Label(frame, text=str(title), font=("TkDefaultFont", 11, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        if description:
            ttk.Label(frame, text=str(description), wraplength=360).grid(
                row=1, column=0, sticky="w", pady=(6, 0)
            )
        ttk.Button(frame, text="Закрыть", command=self._close_popup).grid(
            row=2, column=0, sticky="e", pady=(12, 0)
        )
        popup.protocol("WM_DELETE_WINDOW", self._close_popup)
        popup.after(POPUP_LIFETIME_MS, self._auto_close_popup)
        popup.lift()
        popup.focus_force()

    def _close_popup(self) -> None:
        """Закрывает всплывающее окно, если оно ещё существует."""
        if self._popup_window is not None and self._popup_window.winfo_exists():
            self._popup_window.destroy()
        self._popup_window = None

    def _auto_close_popup(self) -> None:
        """Закрывает всплывающее окно по таймеру, не мешая уже закрытому."""
        try:
            self._close_popup()
        except tk.TclError:
            self._popup_window = None

    def _report_db_error(self, error: Exception) -> None:
        """Пишет ошибку в журнал и показывает короткое сообщение."""
        logger.error("Ошибка базы данных: %s", error)
        messagebox.showinfo("Напоминалка", "Ошибка базы данных, подробности в журнале")

    def on_closing(self) -> None:
        """Спрашивает про выход и корректно останавливает программу."""
        if not messagebox.askyesno("Напоминалка", "Вы действительно хотите закрыть программу?"):
            return
        self._notifications.stop_monitoring()
        self._database.close()
        self._root.destroy()

    def run(self) -> None:
        """Запускает главный цикл Tkinter."""
        self._root.mainloop()