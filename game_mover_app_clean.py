import os
import sys
import time
import shutil
import ctypes
import subprocess
import threading
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def get_dir_size_and_count(path: str) -> tuple[int, int]:
    total_size = 0
    file_count = 0
    for root_dir, _, files in os.walk(path):
        for f in files:
            fp = os.path.join(root_dir, f)
            try:
                if not os.path.islink(fp):
                    total_size += os.path.getsize(fp)
                    file_count += 1
            except OSError:
                pass
    return total_size, file_count


def format_bytes(size: int) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if size < 1024:
            return f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} ПБ"


def is_junction_or_link(path: str) -> bool:
    try:
        st = os.lstat(path)
        return os.path.islink(path) or bool(getattr(st, "st_reparse_tag", 0))
    except OSError:
        return False


def is_subpath(child: str, parent: str) -> bool:
    child_abs = os.path.abspath(child)
    parent_abs = os.path.abspath(parent)
    try:
        return os.path.commonpath([child_abs, parent_abs]) == parent_abs
    except ValueError:
        return False


class GameMoverApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Утилита переноса и возврата папок игр и модов")
        self.root.geometry("680x560")
        self.root.minsize(640, 520)

        self.is_admin = is_admin()
        self.cancel_event = threading.Event()
        self.is_running = False

        self.setup_style()
        self.setup_ui()

    def setup_style(self):
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")

    def setup_ui(self):
        if not self.is_admin:
            warn_frame = tk.Frame(self.root, bg="#fff3cd", pady=6, padx=10)
            warn_frame.pack(fill="x")
            tk.Label(
                warn_frame,
                text="⚠ Запущено без прав администратора. Точки соединения (mklink /J) обычно работают, но лучше запустить от имени администратора.",
                bg="#fff3cd", fg="#856404", font=("Segoe UI", 8), anchor="w", wraplength=540, justify="left"
            ).pack(side="left", fill="x", expand=True)
            ttk.Button(warn_frame, text="Перезапустить от админа", command=self.restart_as_admin).pack(side="right")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="x", padx=10, pady=(10, 5))

        self.tab_move = ttk.Frame(self.notebook, padding=12)
        self.tab_revert = ttk.Frame(self.notebook, padding=12)

        self.notebook.add(self.tab_move, text="  Перенос на другой диск  ")
        self.notebook.add(self.tab_revert, text="  Вернуть всё на место  ")

        self.build_move_tab()
        self.build_revert_tab()

        prog_frame = ttk.LabelFrame(self.root, text="Прогресс операции", padding=8)
        prog_frame.pack(fill="x", padx=10, pady=5)

        self.status_var = tk.StringVar(value="Готово к работе")
        ttk.Label(prog_frame, textvariable=self.status_var, font=("Segoe UI", 9, "bold")).pack(anchor="w")

        self.progress = ttk.Progressbar(prog_frame, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(4, 2))

        self.detail_var = tk.StringVar(value="")
        ttk.Label(prog_frame, textvariable=self.detail_var, font=("Segoe UI", 8), foreground="#555555").pack(anchor="w")

        log_frame = ttk.LabelFrame(self.root, text="Журнал операций", padding=6)
        log_frame.pack(fill="both", expand=True, padx=10, pady=(5, 10))

        log_inner = ttk.Frame(log_frame)
        log_inner.pack(fill="both", expand=True)

        scrollbar = ttk.Scrollbar(log_inner)
        scrollbar.pack(side="right", fill="y")

        self.log_text = tk.Text(
            log_inner, height=9, state="disabled",
            font=("Consolas", 9), bg="#1e1e1e", fg="#d4d4d4",
            yscrollcommand=scrollbar.set, wrap="word"
        )
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=self.log_text.yview)

        btn_log_frame = ttk.Frame(log_frame)
        btn_log_frame.pack(fill="x", pady=(4, 0))
        ttk.Button(btn_log_frame, text="Очистить журнал", command=self.clear_log).pack(side="right")

    def build_move_tab(self):
        ttk.Label(self.tab_move, text="1. Исходная папка игры или модов (откуда переносим):").pack(anchor="w")
        frame_src = ttk.Frame(self.tab_move)
        frame_src.pack(fill="x", pady=(2, 8))

        self.src_var = tk.StringVar()
        ttk.Entry(frame_src, textvariable=self.src_var).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(frame_src, text="Обзор...", command=self.browse_source).pack(side="right")

        ttk.Label(self.tab_move, text="2. Папка на другом диске (куда перенести):").pack(anchor="w")
        frame_dst = ttk.Frame(self.tab_move)
        frame_dst.pack(fill="x", pady=(2, 10))

        self.dst_var = tk.StringVar()
        ttk.Entry(frame_dst, textvariable=self.dst_var).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(frame_dst, text="Обзор...", command=self.browse_dest).pack(side="right")

        opt_frame = ttk.Frame(self.tab_move)
        opt_frame.pack(fill="x", pady=(0, 10))

        self.verify_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            opt_frame,
            text="Проверять количество и размер файлов перед удалением оригинала",
            variable=self.verify_var
        ).pack(side="left")

        btn_frame = ttk.Frame(self.tab_move)
        btn_frame.pack(fill="x")

        self.btn_move = ttk.Button(btn_frame, text="Перенести и создать ссылку", command=self.start_move_thread)
        self.btn_move.pack(side="left", ipadx=12, ipady=4)

        self.btn_cancel_move = ttk.Button(btn_frame, text="Отмена", command=self.request_cancel, state="disabled")
        self.btn_cancel_move.pack(side="left", padx=(8, 0), ipadx=10, ipady=4)

    def build_revert_tab(self):
        ttk.Label(self.tab_revert, text="Выберите папку-ссылку (junction), которую нужно вернуть на исходное место:").pack(anchor="w")
        frame_rev = ttk.Frame(self.tab_revert)
        frame_rev.pack(fill="x", pady=(4, 8))

        self.rev_var = tk.StringVar()
        self.rev_var.trace_add("write", lambda *_: self.update_revert_info())
        ttk.Entry(frame_rev, textvariable=self.rev_var).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(frame_rev, text="Обзор...", command=self.browse_revert).pack(side="right")

        self.rev_target_var = tk.StringVar(value="Откуда вернутся файлы: —")
        ttk.Label(self.tab_revert, textvariable=self.rev_target_var, foreground="#333333", wraplength=620, justify="left").pack(anchor="w", pady=(0, 6))

        self.rev_stats_var = tk.StringVar(value="")
        ttk.Label(self.tab_revert, textvariable=self.rev_stats_var, foreground="#555555", font=("Segoe UI", 8)).pack(anchor="w", pady=(0, 10))

        btn_rev_frame = ttk.Frame(self.tab_revert)
        btn_rev_frame.pack(fill="x")

        self.btn_revert = ttk.Button(btn_rev_frame, text="Вернуть всё на место и удалить ссылку", command=self.start_revert_thread)
        self.btn_revert.pack(side="left", ipadx=12, ipady=4)

        self.btn_cancel_rev = ttk.Button(btn_rev_frame, text="Отмена", command=self.request_cancel, state="disabled")
        self.btn_cancel_rev.pack(side="left", padx=(8, 0), ipadx=10, ipady=4)

    def browse_source(self):
        path = filedialog.askdirectory(title="Выберите исходную папку игры/модов")
        if path:
            self.src_var.set(os.path.normpath(path))

    def browse_dest(self):
        path = filedialog.askdirectory(title="Выберите целевую папку на другом диске")
        if path:
            self.dst_var.set(os.path.normpath(path))

    def browse_revert(self):
        path = filedialog.askdirectory(title="Выберите папку-ссылку для возврата файлов")
        if path:
            self.rev_var.set(os.path.normpath(path))

    def update_revert_info(self):
        p = self.rev_var.get().strip()
        if p and os.path.exists(p) and is_junction_or_link(p):
            real = os.path.realpath(p)
            self.rev_target_var.set(f"Откуда вернутся файлы: {real}")
            if os.path.isdir(real):
                size_b, count_f = get_dir_size_and_count(real)
                self.rev_stats_var.set(f"Объём для возврата: {format_bytes(size_b)} ({count_f} файлов)")
            else:
                self.rev_stats_var.set("Внимание: целевая папка не найдена по пути ссылки")
        elif p:
            self.rev_target_var.set("Откуда вернутся файлы: указанная папка не является точкой соединения/ссылкой")
            self.rev_stats_var.set("")
        else:
            self.rev_target_var.set("Откуда вернутся файлы: —")
            self.rev_stats_var.set("")

    def restart_as_admin(self):
        try:
            if getattr(sys, "frozen", False):
                exe = sys.executable
                params = " ".join(f'"{arg}"' for arg in sys.argv[1:])
            else:
                exe = sys.executable
                params = " ".join(f'"{arg}"' for arg in sys.argv)
            ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
            if ret > 32:
                self.root.destroy()
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось перезапустить от имени администратора:\n{e}")

    def log(self, message: str):
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}\n"

        def _append():
            self.log_text.config(state="normal")
            self.log_text.insert("end", line)
            self.log_text.see("end")
            self.log_text.config(state="disabled")

        self.root.after(0, _append)

    def clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")

    def update_progress(self, value: float, status: str = None, detail: str = None):
        def _upd():
            self.progress["value"] = value
            if status is not None:
                self.status_var.set(status)
            if detail is not None:
                self.detail_var.set(detail)

        self.root.after(0, _upd)

    def set_busy(self, busy: bool):
        self.is_running = busy

        def _toggle():
            state = "disabled" if busy else "normal"
            cancel_state = "normal" if busy else "disabled"
            self.btn_move.config(state=state)
            self.btn_revert.config(state=state)
            self.btn_cancel_move.config(state=cancel_state)
            self.btn_cancel_rev.config(state=cancel_state)
            if not busy:
                self.progress["value"] = 0

        self.root.after(0, _toggle)

    def request_cancel(self):
        if self.is_running:
            self.cancel_event.set()
            self.log("⚠ Запрошена отмена операции. Ожидайте безопасной остановки...")
            self.status_var.set("Отмена операции...")

    def copy_tree_with_progress(self, src: str, dst: str, total_bytes: int, total_files: int):
        copied_bytes = 0
        copied_files = 0
        last_ui_update = 0.0

        os.makedirs(dst, exist_ok=True)
        try:
            shutil.copystat(src, dst)
        except OSError:
            pass

        for root_dir, dirs, files in os.walk(src):
            if self.cancel_event.is_set():
                raise InterruptedError("Операция отменена пользователем")

            rel_path = os.path.relpath(root_dir, src)
            target_dir = dst if rel_path == "." else os.path.join(dst, rel_path)
            os.makedirs(target_dir, exist_ok=True)

            for d in dirs:
                s_dir = os.path.join(root_dir, d)
                t_dir = os.path.join(target_dir, d)
                os.makedirs(t_dir, exist_ok=True)
                try:
                    shutil.copystat(s_dir, t_dir)
                except OSError:
                    pass

            for f in files:
                if self.cancel_event.is_set():
                    raise InterruptedError("Операция отменена пользователем")

                s_file = os.path.join(root_dir, f)
                t_file = os.path.join(target_dir, f)

                if os.path.islink(s_file):
                    linkto = os.readlink(s_file)
                    os.symlink(linkto, t_file)
                else:
                    shutil.copy2(s_file, t_file)
                    try:
                        copied_bytes += os.path.getsize(s_file)
                    except OSError:
                        pass

                copied_files += 1
                now = time.monotonic()
                if now - last_ui_update >= 0.08 or copied_files == total_files:
                    last_ui_update = now
                    pct = (copied_bytes / total_bytes * 100) if total_bytes > 0 else (copied_files / max(total_files, 1) * 100)
                    self.update_progress(
                        min(pct, 100.0),
                        f"Копирование: {pct:.1f}% ({copied_files}/{total_files} файлов)",
                        f"{format_bytes(copied_bytes)} / {format_bytes(total_bytes)} — {f}"
                    )

    def create_junction(self, link_path: str, target_path: str) -> tuple[bool, str]:
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        cmd = ["cmd.exe", "/c", "mklink", "/J", link_path, target_path]
        res = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="cp866", errors="replace", creationflags=creation_flags
        )
        if res.returncode == 0:
            return True, res.stdout.strip()
        return False, (res.stderr.strip() or res.stdout.strip())

    def remove_junction(self, link_path: str) -> tuple[bool, str]:
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        cmd = ["cmd.exe", "/c", "rmdir", link_path]
        res = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="cp866", errors="replace", creationflags=creation_flags
        )
        if res.returncode == 0:
            return True, res.stdout.strip()
        return False, (res.stderr.strip() or res.stdout.strip())

    def start_move_thread(self):
        src = os.path.normpath(self.src_var.get().strip()) if self.src_var.get().strip() else ""
        dst_parent = os.path.normpath(self.dst_var.get().strip()) if self.dst_var.get().strip() else ""

        if not src or not dst_parent:
            messagebox.showwarning("Внимание", "Укажите оба пути перед запуском.")
            return

        if not os.path.isdir(src):
            messagebox.showerror("Ошибка", f"Исходная папка не найдена:\n{src}")
            return

        if is_junction_or_link(src):
            messagebox.showerror("Ошибка", "Указанная исходная папка уже является символической ссылкой или точкой соединения!")
            return

        if os.path.dirname(src) == src:
            messagebox.showerror("Ошибка", "Нельзя переносить корневой каталог диска!")
            return

        folder_name = os.path.basename(src)
        target = os.path.join(dst_parent, folder_name)

        if os.path.abspath(src) == os.path.abspath(target):
            messagebox.showerror("Ошибка", "Исходный и целевой пути совпадают!")
            return

        if is_subpath(target, src):
            messagebox.showerror("Ошибка", "Нельзя перенести папку внутрь самой себя!")
            return

        if os.path.exists(target):
            messagebox.showerror("Ошибка", f"В месте назначения уже существует папка или файл:\n{target}\n\nУдалите её вручную перед переносом.")
            return

        confirm = messagebox.askyesno(
            "Подтверждение переноса",
            f"Перенести папку:\n{src}\n\nВ новое место:\n{target}\n\n"
            "Убедитесь, что игра, моды и лаунчер закрыты.\nПродолжить?"
        )
        if not confirm:
            return

        self.cancel_event.clear()
        threading.Thread(
            target=self.run_move,
            args=(src, dst_parent, target, self.verify_var.get()),
            daemon=True
        ).start()

    def run_move(self, src: str, dst_parent: str, target: str, verify: bool):
        self.set_busy(True)
        self.log(f"=== Начало переноса: {os.path.basename(src)} ===")
        backup_src = f"{src}._backup_move_{int(time.time())}"
        renamed_src = False

        try:
            self.update_progress(0, "Подсчёт размера файлов...", src)
            self.log("[1/4] Анализ исходной папки и проверка свободного места...")
            total_bytes, total_files = get_dir_size_and_count(src)
            self.log(f"Найдено файлов: {total_files}, общий размер: {format_bytes(total_bytes)}")

            os.makedirs(dst_parent, exist_ok=True)
            free_bytes = shutil.disk_usage(dst_parent).free
            if free_bytes < total_bytes + (50 * 1024 * 1024):
                raise RuntimeError(
                    f"Недостаточно места на целевом диске!\n"
                    f"Требуется: {format_bytes(total_bytes)}, доступно: {format_bytes(free_bytes)}"
                )

            self.log("[2/4] Копирование файлов на целевой диск...")
            self.copy_tree_with_progress(src, target, total_bytes, total_files)

            if verify:
                self.update_progress(100, "Проверка целостности копии...", "")
                self.log("[3/4] Проверка количества и объёма скопированных файлов...")
                dst_bytes, dst_files = get_dir_size_and_count(target)
                if dst_files != total_files or dst_bytes != total_bytes:
                    raise RuntimeError(
                        f"Ошибка проверки целостности! Исходник: {total_files} ф. ({format_bytes(total_bytes)}), "
                        f"копия: {dst_files} ф. ({format_bytes(dst_bytes)}). Исходная папка не тронута."
                    )
                self.log("✔ Целостность подтверждена.")
            else:
                self.log("[3/4] Проверка целостности пропущена пользователем.")

            self.update_progress(100, "Создание точки соединения (mklink /J)...", "")
            self.log("[4/4] Переключение папки на точку соединения...")

            os.rename(src, backup_src)
            renamed_src = True

            ok, out = self.create_junction(src, target)
            if not ok:
                os.rename(backup_src, src)
                renamed_src = False
                raise RuntimeError(f"Не удалось создать ссылку mklink /J:\n{out}")

            self.log(f"✔ Ссылка создана: {out}")
            self.update_progress(100, "Удаление временной резервной копии...", "")
            shutil.rmtree(backup_src)
            renamed_src = False

            self.update_progress(100, "Перенос успешно завершён!", "")
            self.log("✔ Операция успешно завершена!")
            self.root.after(0, lambda: messagebox.showinfo("Успех", "Папка успешно перенесена и привязана через точку соединения!"))

        except InterruptedError:
            self.log("✖ Перенос отменён пользователем. Очистка неполной копии...")
            if os.path.exists(target):
                shutil.rmtree(target, ignore_errors=True)
            self.update_progress(0, "Операция отменена", "")
            self.root.after(0, lambda: messagebox.showinfo("Отменено", "Перенос отменён. Исходные файлы остались на месте."))

        except PermissionError as e:
            self.log(f"✖ Ошибка доступа: {e}")
            if renamed_src and os.path.exists(backup_src) and not os.path.exists(src):
                try:
                    os.rename(backup_src, src)
                except OSError:
                    pass
            self.update_progress(0, "Ошибка доступа", "")
            self.root.after(0, lambda: messagebox.showerror(
                "Ошибка доступа",
                "Файлы заняты другой программой. Закройте игру, лаунчер и проводник, затем повторите."
            ))

        except Exception as e:
            self.log(f"✖ Ошибка: {e}")
            if renamed_src and os.path.exists(backup_src) and not os.path.exists(src):
                try:
                    os.rename(backup_src, src)
                except OSError:
                    pass
            self.update_progress(0, "Ошибка выполнения", "")
            err_msg = str(e)
            self.root.after(0, lambda: messagebox.showerror("Ошибка", err_msg))

        finally:
            self.set_busy(False)

    def start_revert_thread(self):
        link_path = os.path.normpath(self.rev_var.get().strip()) if self.rev_var.get().strip() else ""
        if not link_path or not os.path.exists(link_path):
            messagebox.showerror("Ошибка", "Укажите существующую папку-ссылку.")
            return

        if not is_junction_or_link(link_path):
            messagebox.showerror("Защита данных", "Выбранная папка НЕ является ссылкой или точкой соединения! Возврат отменён.")
            return

        target_path = os.path.realpath(link_path)
        if not os.path.isdir(target_path):
            messagebox.showerror("Ошибка", f"Целевая папка с реальными файлами не найдена:\n{target_path}")
            return

        confirm = messagebox.askyesno(
            "Подтверждение возврата файлов",
            f"Удалить ссылку:\n{link_path}\n\n"
            f"И вернуть все файлы обратно из:\n{target_path}\n\n"
            "Убедитесь, что игра и лаунчер закрыты.\nПродолжить?"
        )
        if not confirm:
            return

        self.cancel_event.clear()
        threading.Thread(target=self.run_revert, args=(link_path, target_path), daemon=True).start()

    def run_revert(self, link_path: str, target_path: str):
        self.set_busy(True)
        self.log(f"=== Начало возврата файлов: {link_path} ===")
        try:
            self.update_progress(0, "Проверка свободного места и подсчёт файлов...", target_path)
            self.log("[1/4] Анализ целевой папки и проверка свободного места...")
            total_bytes, total_files = get_dir_size_and_count(target_path)
            self.log(f"К возврату готово: {total_files} файлов ({format_bytes(total_bytes)}) из {target_path}")

            parent_dir = os.path.dirname(link_path)
            if os.path.splitdrive(link_path)[0].lower() != os.path.splitdrive(target_path)[0].lower():
                free_bytes = shutil.disk_usage(parent_dir).free
                if free_bytes < total_bytes + (50 * 1024 * 1024):
                    raise RuntimeError(
                        f"Недостаточно места на исходном диске!\n"
                        f"Требуется: {format_bytes(total_bytes)}, доступно: {format_bytes(free_bytes)}"
                    )

            self.log("[2/4] Удаление точки соединения...")
            ok, out = self.remove_junction(link_path)
            if not ok:
                raise RuntimeError(f"Не удалось удалить точку соединения:\n{out}")
            self.log("✔ Точка соединения удалена.")

            self.log("[3/4] Копирование файлов обратно на исходное место...")
            self.copy_tree_with_progress(target_path, link_path, total_bytes, total_files)

            self.update_progress(100, "Проверка целостности возвращённых файлов...", "")
            dst_bytes, dst_files = get_dir_size_and_count(link_path)
            if dst_files != total_files or dst_bytes != total_bytes:
                raise RuntimeError(
                    f"Ошибка проверки целостности при возврате! "
                    f"Ожидалось: {total_files} ф. ({format_bytes(total_bytes)}), "
                    f"вернулось: {dst_files} ф. ({format_bytes(dst_bytes)}). "
                    f"Копия в {target_path} сохранена."
                )
            self.log("✔ Целостность возвращённых файлов подтверждена.")

            self.log("[4/4] Удаление перенесённой копии со второго диска...")
            shutil.rmtree(target_path)
            self.log(f"✔ Папка {target_path} удалена.")

            self.update_progress(100, "Все файлы возвращены на место!", "")
            self.log("✔ Возврат успешно завершён!")
            self.root.after(0, lambda: messagebox.showinfo("Успех", "Ссылка удалена, все файлы возвращены на исходное место!"))

        except InterruptedError:
            self.log("✖ Возврат отменён пользователем. Восстановление исходного состояния...")
            if os.path.exists(link_path) and not is_junction_or_link(link_path):
                shutil.rmtree(link_path, ignore_errors=True)
            if not os.path.exists(link_path) and os.path.exists(target_path):
                ok, out = self.create_junction(link_path, target_path)
                if ok:
                    self.log("✔ Точка соединения восстановлена.")
                else:
                    self.log(f"⚠ Не удалось автоматически восстановить ссылку: {out}")
            self.update_progress(0, "Возврат отменён", "")
            self.root.after(0, lambda: messagebox.showinfo("Отменено", "Возврат отменён. Файлы остались на втором диске."))

        except Exception as e:
            self.log(f"✖ Ошибка при возврате: {e}")
            self.update_progress(0, "Ошибка при возврате", "")
            err_msg = str(e)
            self.root.after(0, lambda: messagebox.showerror("Ошибка", err_msg))

        finally:
            self.set_busy(False)


if __name__ == "__main__":
    root = tk.Tk()
    app = GameMoverApp(root)
    root.mainloop()
