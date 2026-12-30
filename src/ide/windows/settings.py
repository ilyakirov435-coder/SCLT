from __future__ import annotations

import importlib
from pathlib import Path
import re
import shutil
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
import zipfile

import core
from .editor import SlimScrollbar
from ..mine_ide import (
    APP_THEMES,
    BorderlessPopup,
    FONTS,
    MinimalButton,
    apply_window_icon,
    apply_windows_titlebar,
    center_over_parent,
    clean_pkg_name,
    derive_lang_alias,
    discover_installed_packages,
    ensure_runtime_sys_path,
    get_pkg_file_ext,
    load_compilers_config,
    save_compilers_config,
)


def install_gen_from_zip(zip_path: Path, parent_win: tk.Misc, ui_lang: str = "eng") -> tuple[str, str]:
    """Распаковывает и регистрирует языковой пакет генератора из .zip в langs/."""
    ensure_runtime_sys_path()
    if not zipfile.is_zipfile(zip_path):
        raise ValueError(
            "Выбранный файл не является корректным ZIP-архивом."
            if ui_lang == "ru"
            else "Selected file is not a valid ZIP archive."
        )

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = [info for info in zf.infolist() if not info.filename.startswith("__MACOSX/")]
        file_entries = [info for info in infos if not info.is_dir()]
        if not file_entries:
            raise ValueError("ZIP-архив пуст." if ui_lang == "ru" else "ZIP archive is empty.")

        top_segments: set[str] = set()
        has_root_files = False
        for info in file_entries:
            pure = Path(info.filename)
            if pure.is_absolute() or ".." in pure.parts:
                raise ValueError(
                    f"Небезопасный путь внутри архива: {info.filename}"
                    if ui_lang == "ru"
                    else f"Unsafe path inside archive: {info.filename}"
                )
            if len(pure.parts) == 1:
                has_root_files = True
            else:
                top_segments.add(pure.parts[0])

        strip_top_dir = False
        if not has_root_files and len(top_segments) == 1:
            raw_pkg = next(iter(top_segments))
            strip_top_dir = True
        else:
            raw_pkg = zip_path.stem

        pkg_name = re.sub(r"[^A-Za-z0-9_]+", "_", raw_pkg).strip("_")
        if not pkg_name or pkg_name[0].isdigit():
            pkg_name = f"gen_{pkg_name}" if pkg_name else "genCustom"

        py_files: list[str] = []
        for info in file_entries:
            parts = Path(info.filename).parts
            rel_parts = parts[1:] if strip_top_dir else parts
            if rel_parts and rel_parts[-1].endswith(".py"):
                py_files.append("/".join(rel_parts))

        if not py_files:
            raise ValueError(
                "В архиве не найдены Python-модули генератора (.py)."
                if ui_lang == "ru"
                else "No generator Python modules (.py) found in the archive."
            )

        langs_root = core.get_app_dir() / "langs"
        target_pkg_dir = langs_root / pkg_name

        if target_pkg_dir.exists():
            ask_msg = (
                f"Генератор '{pkg_name}' уже установлен. Перезаписать?"
                if ui_lang == "ru"
                else f"Generator '{pkg_name}' is already installed. Overwrite?"
            )
            if not messagebox.askyesno("SCLT", ask_msg, parent=parent_win):
                raise RuntimeError(
                    "Импорт отменён пользователем."
                    if ui_lang == "ru"
                    else "Import cancelled by user."
                )
            shutil.rmtree(target_pkg_dir, ignore_errors=True)

        langs_root.mkdir(parents=True, exist_ok=True)
        langs_init = langs_root / "__init__.py"
        if not langs_init.exists():
            langs_init.write_text("", encoding="utf-8")

        target_pkg_dir.mkdir(parents=True, exist_ok=True)

        for info in file_entries:
            parts = Path(info.filename).parts
            rel_parts = parts[1:] if strip_top_dir else parts
            if not rel_parts:
                continue
            dest_file = target_pkg_dir.joinpath(*rel_parts)
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, open(dest_file, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)

        pkg_init = target_pkg_dir / "__init__.py"
        if not pkg_init.exists():
            pkg_init.write_text("", encoding="utf-8")
        lang_sub = target_pkg_dir / "lang"
        if lang_sub.is_dir() and not (lang_sub / "__init__.py").exists():
            (lang_sub / "__init__.py").write_text("", encoding="utf-8")

    meta_name, _ = core.get_lang_meta(pkg_name)
    alias = meta_name if meta_name != pkg_name else derive_lang_alias(pkg_name)

    existing_for_pkg = next((k for k, v in core.LANG_PACKAGES.items() if clean_pkg_name(v) == pkg_name), None)
    if existing_for_pkg:
        alias = existing_for_pkg
    else:
        core.save_config_option(alias, pkg_name)
        core.reload_app_config()

    importlib.invalidate_caches()
    return alias, pkg_name


class SettingsWindow(tk.Toplevel):
    """Окно настроек по центру главного окна без белых рамок: язык, пакеты, компиляторы."""

    def __init__(
        self,
        master: tk.Tk,
        app,
        theme: str = "light",
        ui_lang: str = "eng",
    ) -> None:
        super().__init__(master)
        self._app = app
        self._theme = theme
        self._ui_lang = ui_lang
        self._active_popup: BorderlessPopup | None = None
        self._pkg_buttons: list[MinimalButton] = []

        self.title("SCLT — Settings" if ui_lang != "ru" else "SCLT — Настройки")
        self.resizable(False, False)
        self.transient(master)
        apply_window_icon(self)
        center_over_parent(self, master, 520, 410)

        ui_font = FONTS["ui"]
        bold_font = FONTS["ui_bold"]

        self.container = tk.Frame(self, bd=0, highlightthickness=0)
        self.container.pack(fill="both", expand=True, padx=20, pady=16)

        # Язык интерфейса
        self.row_lang = tk.Frame(self.container, bd=0, highlightthickness=0)
        self.row_lang.pack(fill="x", pady=(2, 10))

        self.lbl_lang = tk.Label(self.row_lang, font=ui_font, anchor="w")
        self.lbl_lang.pack(side="left")

        self.lang_box = tk.Frame(self.row_lang, bd=0, highlightthickness=0)
        self.lang_box.pack(side="right")

        self.lang_select_btn = MinimalButton(
            self.lang_box,
            text=self._format_lang_label(self._ui_lang),
            command=self._open_lang_popup,
            font=bold_font,
            padx=12,
            pady=4,
        )
        self.lang_select_btn.pack(padx=1, pady=1)

        # Загрузка нового пакета из .zip
        self.row_gen = tk.Frame(self.container, bd=0, highlightthickness=0)
        self.row_gen.pack(fill="x", pady=(0, 12))

        self.lbl_gen = tk.Label(self.row_gen, font=ui_font, anchor="w")
        self.lbl_gen.pack(side="left")

        self.gen_box = tk.Frame(self.row_gen, bd=0, highlightthickness=0)
        self.gen_box.pack(side="right")

        self.load_zip_btn = MinimalButton(
            self.gen_box,
            text="Load .zip",
            command=self._on_import_zip,
            font=bold_font,
            padx=12,
            pady=4,
        )
        self.load_zip_btn.pack(padx=1, pady=1)

        self.sep = tk.Frame(self.container, height=1, bd=0, highlightthickness=0)
        self.sep.pack(fill="x", pady=(0, 10))

        # Установленные пакеты и подключение сторонних компиляторов
        self.lbl_pkgs = tk.Label(self.container, font=bold_font, anchor="w")
        self.lbl_pkgs.pack(fill="x", pady=(0, 6))

        self.pkgs_outer = tk.Frame(self.container, bd=0, highlightthickness=0)
        self.pkgs_outer.pack(fill="both", expand=True, pady=(0, 10))

        self.pkgs_canvas = tk.Canvas(self.pkgs_outer, bd=0, highlightthickness=0)
        self.pkgs_scroll = SlimScrollbar(
            self.pkgs_outer, orient="vertical", command=self.pkgs_canvas.yview, thickness=6
        )
        self.pkgs_canvas.configure(yscrollcommand=self.pkgs_scroll.set)
        self.pkgs_canvas.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        self.pkgs_scroll.pack(side="right", fill="y", padx=(0, 1), pady=1)

        self.pkgs_inner = tk.Frame(self.pkgs_canvas, bd=0, highlightthickness=0)
        self._pkgs_win_id = self.pkgs_canvas.create_window((0, 0), window=self.pkgs_inner, anchor="nw")

        self.pkgs_inner.bind(
            "<Configure>",
            lambda _e: self.pkgs_canvas.configure(scrollregion=self.pkgs_canvas.bbox("all")),
        )
        self.pkgs_canvas.bind(
            "<Configure>",
            lambda e: self.pkgs_canvas.itemconfigure(self._pkgs_win_id, width=e.width),
        )

        # Статус внизу
        self.status_lbl = tk.Label(self.container, text="", font=FONTS["ui_small"], anchor="w")
        self.status_lbl.pack(fill="x", side="bottom")

        self._refresh_texts()
        self._rebuild_packages_list()
        self.apply_theme(theme)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(20, lambda: apply_windows_titlebar(self, self._theme))

    def _format_lang_label(self, code: str) -> str:
        return "ru (Русский)  ▾" if code == "ru" else "eng (English)  ▾"

    def _refresh_texts(self) -> None:
        is_ru = self._ui_lang == "ru"
        self.title("SCLT — Настройки" if is_ru else "SCLT — Settings")
        self.lbl_lang.configure(text="Язык (config.txt):" if is_ru else "Language (config.txt):")
        self.lbl_gen.configure(text="Добавить пакет (.zip):" if is_ru else "Add package (.zip):")
        self.lbl_pkgs.configure(
            text="Пакеты и сторонние компиляторы:" if is_ru else "Packages & external compilers:"
        )
        self.lang_select_btn.configure(text=self._format_lang_label(self._ui_lang))
        self.load_zip_btn.configure(text="Загрузить .zip" if is_ru else "Load .zip")

    def _rebuild_packages_list(self) -> None:
        for child in self.pkgs_inner.winfo_children():
            child.destroy()
        self._pkg_buttons.clear()

        t = APP_THEMES[self._theme]
        is_ru = self._ui_lang == "ru"
        pkgs = discover_installed_packages()
        compilers = load_compilers_config()

        for idx, (alias, gen_mod) in enumerate(pkgs.items()):
            pkg = clean_pkg_name(gen_mod)
            ext = get_pkg_file_ext(pkg)
            comp_path = compilers.get(pkg, "")

            row = tk.Frame(self.pkgs_inner, bg=str(t["sidebar_bg"]), bd=0, highlightthickness=0)
            row.pack(fill="x", padx=8, pady=(6 if idx == 0 else 4, 4))

            info_col = tk.Frame(row, bg=str(t["sidebar_bg"]), bd=0, highlightthickness=0)
            info_col.pack(side="left", fill="x", expand=True)

            title_lbl = tk.Label(
                info_col,
                text=f"{alias}  ({pkg} • {ext})",
                font=FONTS["ui_bold"],
                bg=str(t["sidebar_bg"]),
                fg=str(t["text_primary"]),
                anchor="w",
            )
            title_lbl.pack(fill="x")

            if comp_path:
                comp_display = comp_path if len(comp_path) <= 42 else f"...{comp_path[-39:]}"
                sub_fg = str(t["prompt_ok"])
            else:
                comp_display = "Компилятор не подключён" if is_ru else "Compiler not linked"
                sub_fg = str(t["text_muted"])

            sub_lbl = tk.Label(
                info_col,
                text=comp_display,
                font=FONTS["ui_small"],
                bg=str(t["sidebar_bg"]),
                fg=sub_fg,
                anchor="w",
            )
            sub_lbl.pack(fill="x")

            if comp_path:
                clear_btn = MinimalButton(
                    row,
                    text="×",
                    command=lambda p=pkg: self._unlink_compiler(p),
                    font=FONTS["ui_bold"],
                    padx=6,
                    pady=3,
                )
                clear_btn.apply_colors(
                    str(t["sidebar_bg"]),
                    str(t["text_muted"]),
                    str(t["prompt_err"]),
                    str(t["btn_hover"]),
                    str(t["btn_active"]),
                )
                clear_btn.pack(side="right", padx=(2, 0))
                self._pkg_buttons.append(clear_btn)

            link_text = ("Изменить" if comp_path else "Подключить") if is_ru else ("Change" if comp_path else "Link")
            link_btn = MinimalButton(
                row,
                text=link_text,
                command=lambda p=pkg, a=alias: self._link_compiler(p, a),
                font=FONTS["ui_small_bold"],
                padx=10,
                pady=4,
            )
            link_btn.apply_colors(
                str(t["toolbar_bg"]),
                str(t["text_primary"]),
                str(t["list_select_fg"]),
                str(t["list_select_bg"]),
                str(t["btn_active"]),
            )
            link_btn.pack(side="right", padx=(6, 0))
            self._pkg_buttons.append(link_btn)

            if idx < len(pkgs) - 1:
                div = tk.Frame(self.pkgs_inner, height=1, bg=str(t["border"]), bd=0, highlightthickness=0)
                div.pack(fill="x", padx=8, pady=(2, 0))

    def _link_compiler(self, pkg_name: str, alias: str) -> None:
        is_ru = self._ui_lang == "ru"
        title = (
            f"Выберите компилятор / интерпретатор для {alias} ({pkg_name})"
            if is_ru
            else f"Select compiler / runtime for {alias} ({pkg_name})"
        )
        filetypes = (
            [("Executables", "*.exe *.bat *.cmd"), ("All files", "*.*")]
            if sys.platform == "win32"
            else [("All files", "*")]
        )
        chosen = filedialog.askopenfilename(
            parent=self,
            title=title,
            initialdir=str(core.get_app_dir()),
            filetypes=filetypes,
        )
        if not chosen:
            return

        compilers = load_compilers_config()
        compilers[pkg_name] = chosen
        try:
            save_compilers_config(compilers)
        except OSError as exc:
            self.status_lbl.configure(
                text=f"Ошибка сохранения: {exc}" if is_ru else f"Save error: {exc}",
                fg=str(APP_THEMES[self._theme]["prompt_err"]),
            )
            return

        self._rebuild_packages_list()
        self._app.on_settings_updated(switch_to_alias=None)
        msg = (
            f"Компилятор для {alias} подключён: {Path(chosen).name}"
            if is_ru
            else f"Compiler linked for {alias}: {Path(chosen).name}"
        )
        self.status_lbl.configure(text=msg, fg=str(APP_THEMES[self._theme]["prompt_ok"]))

    def _unlink_compiler(self, pkg_name: str) -> None:
        is_ru = self._ui_lang == "ru"
        compilers = load_compilers_config()
        if pkg_name in compilers:
            del compilers[pkg_name]
            save_compilers_config(compilers)
        self._rebuild_packages_list()
        self._app.on_settings_updated(switch_to_alias=None)
        self.status_lbl.configure(
            text=f"Компилятор отключён ({pkg_name})" if is_ru else f"Compiler unlinked ({pkg_name})",
            fg=str(APP_THEMES[self._theme]["text_muted"]),
        )

    def apply_theme(self, theme: str) -> None:
        self._theme = theme
        t = APP_THEMES[theme]
        self.configure(bg=str(t["surface_bg"]))
        self.container.configure(bg=str(t["surface_bg"]))
        self.row_lang.configure(bg=str(t["surface_bg"]))
        self.row_gen.configure(bg=str(t["surface_bg"]))
        self.lbl_lang.configure(bg=str(t["surface_bg"]), fg=str(t["text_primary"]))
        self.lbl_gen.configure(bg=str(t["surface_bg"]), fg=str(t["text_primary"]))
        self.lbl_pkgs.configure(bg=str(t["surface_bg"]), fg=str(t["text_primary"]))
        self.sep.configure(bg=str(t["border"]))
        self.status_lbl.configure(bg=str(t["surface_bg"]), fg=str(t["text_muted"]))

        self.lang_box.configure(bg=str(t["border"]))
        self.gen_box.configure(bg=str(t["border"]))
        self.pkgs_outer.configure(bg=str(t["border"]))
        self.pkgs_canvas.configure(bg=str(t["sidebar_bg"]))
        self.pkgs_inner.configure(bg=str(t["sidebar_bg"]))
        self.pkgs_scroll.apply_colors(str(t["sidebar_bg"]), str(t["scroll_thumb"]), str(t["scroll_hover"]))

        self.lang_select_btn.apply_colors(
            str(t["sidebar_bg"]),
            str(t["text_primary"]),
            str(t["list_select_fg"]),
            str(t["list_select_bg"]),
            str(t["btn_active"]),
        )
        self.load_zip_btn.apply_colors(
            str(t["sidebar_bg"]),
            str(t["text_primary"]),
            str(t["list_select_fg"]),
            str(t["list_select_bg"]),
            str(t["btn_active"]),
        )
        self._rebuild_packages_list()
        apply_windows_titlebar(self, theme)

    def _close_popup(self) -> None:
        if self._active_popup is not None:
            self._active_popup.close()
            self._active_popup = None

    def _open_lang_popup(self) -> None:
        self._close_popup()
        items = [
            ("eng (English)", lambda: self._set_ui_lang("eng")),
            ("ru (Русский)", lambda: self._set_ui_lang("ru")),
        ]
        popup = BorderlessPopup(self, items, theme=self._theme, min_width=145)
        self._active_popup = popup
        x = self.lang_box.winfo_rootx()
        y = self.lang_box.winfo_rooty() + self.lang_box.winfo_height() + 2
        popup.show_at(x, y)

    def _set_ui_lang(self, new_lang: str) -> None:
        self._ui_lang = "ru" if new_lang == "ru" else "eng"
        core.save_config_option("LANG", self._ui_lang)
        core.reload_app_config()

        self._refresh_texts()
        self._rebuild_packages_list()
        self._app.on_settings_updated(switch_to_alias=None)
        self.status_lbl.configure(
            text=f"Язык сохранён: {self._ui_lang}" if self._ui_lang == "ru" else f"Language saved: {self._ui_lang}",
            fg=str(APP_THEMES[self._theme]["prompt_ok"]),
        )

    def _on_import_zip(self) -> None:
        self._close_popup()
        title = (
            "Выберите архив генератора (.zip)"
            if self._ui_lang == "ru"
            else "Select generator archive (.zip)"
        )
        file_path = filedialog.askopenfilename(
            parent=self,
            title=title,
            initialdir=str(core.get_app_dir()),
            filetypes=[("ZIP archives", "*.zip"), ("All files", "*.*")],
        )
        if not file_path:
            return

        try:
            alias, pkg_name = install_gen_from_zip(Path(file_path), self, ui_lang=self._ui_lang)
        except Exception as exc:
            self.status_lbl.configure(
                text=str(exc),
                fg=str(APP_THEMES[self._theme]["prompt_err"]),
            )
            return

        self._rebuild_packages_list()
        self._app.on_settings_updated(switch_to_alias=alias)
        msg = (
            f"Загружен пакет: {alias} = {pkg_name}"
            if self._ui_lang == "ru"
            else f"Loaded package: {alias} = {pkg_name}"
        )
        self.status_lbl.configure(text=msg, fg=str(APP_THEMES[self._theme]["prompt_ok"]))
