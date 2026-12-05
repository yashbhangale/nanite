#!/usr/bin/python3
"""Nanite AI Bar — a compact GTK4 command surface for Nanite OS."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

if os.environ.get("NANITE_BAR_LAYER_SHELL"):
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell
else:
    LayerShell = None

from nanite_core import Engine


class NaniteBar(Gtk.Application):
    """Single-instance command bar; backend work always runs off the UI thread."""

    def __init__(self) -> None:
        super().__init__(application_id="site.nanite.Bar", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.engine = Engine()
        self.window: Gtk.ApplicationWindow | None = None
        self.query: Gtk.Entry | None = None
        self.results: Gtk.ListBox | None = None
        self.output: Gtk.Label | None = None
        self.status: Gtk.Label | None = None
        self.model_button: Gtk.MenuButton | None = None
        self._suggestion_generation = 0
        self._busy = False
        self._idle = False
        self._keep_idle = False
        self._layer = False
        self._details = []
        self._models_checked = False
        self.add_main_option("show", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, "Show the Nanite Bar", None)
        self.add_main_option("hide", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, "Hide the Nanite Bar", None)
        self.add_main_option("toggle", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, "Toggle the Nanite Bar", None)

        self.add_main_option("background", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, "Start the bar service", None)
        self.add_main_option("idle", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, "Show the compact command bar", None)

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)
        self._install_actions()
        css = Gtk.CssProvider()
        css.load_from_path("/usr/lib/nanite-bar/nanite-bar.css")
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._css_provider = css

    def do_activate(self) -> None:
        self._present()

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        options = command_line.get_options_dict()
        if options.contains("background"):
            self.hold()
        elif options.contains("idle"):
            self._keep_idle = True
            self._present(idle=True)
        elif options.contains("show"):
            self._present()
        elif options.contains("hide"):
            self._keep_idle = False
            self._hide()
        else:
            self._toggle()
        return 0

    def _install_actions(self) -> None:
        for name, callback in (("show", self._present), ("hide", self._dismiss), ("toggle", self._toggle), ("focus-query", self._focus_query), ("clear", self._clear_query)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, fn=callback: fn())
            self.add_action(action)

    def _build_window(self) -> Gtk.ApplicationWindow:
        window = Gtk.ApplicationWindow(application=self, title="Nanite AI Bar")
        window.set_default_size(680, -1)
        if LayerShell and LayerShell.is_supported():
            LayerShell.init_for_window(window)
            LayerShell.set_namespace(window, "nanite-ai-bar")
            self._layer = True
        window.set_resizable(False)
        window.set_decorated(False)
        window.add_css_class("nanite-shell")
        shortcuts = Gtk.ShortcutController.new()
        shortcuts.set_scope(Gtk.ShortcutScope.GLOBAL)
        for trigger, action in (("<Control>space", "toggle"), ("Escape", "hide"), ("<Control>l", "focus-query"), ("<Control>BackSpace", "clear")):
            shortcuts.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string(trigger), Gtk.NamedAction.new(f"app.{action}")))
        window.add_controller(shortcuts)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.add_css_class("bar-card")
        window.set_child(outer)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.add_css_class("bar-header")
        brand = Gtk.Label(label="NANITE")
        brand.add_css_class("brand")
        header.append(brand)
        brand.set_hexpand(True)
        brand.set_halign(Gtk.Align.START)

        self.model_button = Gtk.MenuButton(label="Model")
        self.model_button.add_css_class("model-button")
        header.append(self.model_button)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic")
        close.set_tooltip_text("Hide Nanite Bar (Esc)")
        close.add_css_class("icon-button")
        close.connect("clicked", lambda *_: self._dismiss())
        header.append(close)
        outer.append(header)

        self.query = Gtk.Entry()
        self.query.set_max_length(4096)
        self.query.set_placeholder_text("Ask Nanite or type a command…")
        self.query.set_hexpand(True)
        self.query.add_css_class("query")
        self.query.connect("changed", self._on_query_changed)
        self.query.connect("activate", self._submit)
        query_keys = Gtk.EventControllerKey.new()
        query_keys.connect("key-pressed", self._query_key_pressed)
        self.query.add_controller(query_keys)
        outer.append(self.query)

        suggestions_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        suggestions_frame.add_css_class("suggestions")
        self.results = Gtk.ListBox()
        self.results.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.results.add_css_class("result-list")
        self.results.connect("row-activated", self._activate_result)
        suggestions_frame.append(self.results)
        outer.append(suggestions_frame)

        response_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        response_header.add_css_class("response-header")
        self.status = Gtk.Label(label="READY")
        self.status.add_css_class("status")
        response_header.append(self.status)
        history_button = Gtk.Button(label="History")
        history_button.add_css_class("text-button")
        history_button.connect("clicked", self._show_history)
        response_header.append(history_button)
        outer.append(response_header)

        self.output = Gtk.Label(label="")
        self.output.set_wrap(True)
        self.output.set_xalign(0)
        self.output.set_yalign(0)
        self.output.set_selectable(True)
        self.output.add_css_class("response")
        output_scroll = Gtk.ScrolledWindow()
        output_scroll.set_min_content_height(110)
        output_scroll.set_max_content_height(160)
        output_scroll.set_child(self.output)
        output_scroll.set_vexpand(True)
        outer.append(output_scroll)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.add_css_class("bar-footer")
        hint = Gtk.Label(label="↑ ↓ navigate     ↵ run     Esc hide")
        hint.set_hexpand(True)
        hint.set_halign(Gtk.Align.START)
        hint.add_css_class("hint")
        footer.append(hint)
        run = Gtk.Button(label="Run  ↵")
        run.add_css_class("run-button")
        run.connect("clicked", self._submit)
        footer.append(run)
        outer.append(footer)

        self._details = [header, suggestions_frame, response_header, output_scroll, footer]
        self._refresh_history_suggestions()
        return window

    def _build_model_menu(self) -> None:
        if not self.model_button:
            return
        self.model_button.set_label("Loading models…")
        self._run_worker(lambda: (self.engine.models(), self.engine.current_model()), self._populate_model_menu)

    def _populate_model_menu(self, result: object, error: Exception | None) -> None:
        if not self.model_button:
            return
        if error or not isinstance(result, tuple):
            models, current = [], "Unavailable"
        else:
            models, current = result
        self.model_button.set_label(current or "Select model")
        popover = Gtk.Popover()
        model_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        model_box.add_css_class("model-menu")
        for model in models:
            item = Gtk.Button(label=model)
            item.add_css_class("model-item")
            item.connect("clicked", self._select_model, model)
            model_box.append(item)
        if not models:
            model_box.append(Gtk.Label(label="No models available"))
        refresh = Gtk.Button(label="Refresh models")
        refresh.connect("clicked", lambda *_: self._build_model_menu())
        model_box.append(refresh)
        popover.set_child(model_box)
        self.model_button.set_popover(popover)

    def _select_model(self, _button: Gtk.Button, model: str) -> None:
        self.model_button.popdown()
        self._focus_query()
        self._set_status("SETTING MODEL")
        self._run_worker(lambda: self.engine.set_model(model), lambda _result, error: self._model_selected(model, error))

    def _model_selected(self, model: str, error: Exception | None) -> None:
        if error:
            self._show_error(error)
            return
        if self.model_button:
            self.model_button.set_label(model)
        self._set_status("READY")

    def _present(self, *, idle: bool = False) -> None:
        if not self.window:
            self.window = self._build_window()
        self._idle = idle
        self._set_expanded(not idle)
        if idle and not self._busy:
            self.query.set_text("")
            self.output.set_text("")
        if self._layer:
            keyboard = (LayerShell.KeyboardMode.ON_DEMAND if idle
                        else LayerShell.KeyboardMode.EXCLUSIVE)
            LayerShell.set_keyboard_mode(self.window, keyboard)
        self.window.present()
        if not idle:
            self._focus_query()

    def _set_expanded(self, expanded: bool) -> None:
        for widget in self._details:
            widget.set_visible(expanded)
        if expanded and not self._models_checked:
            self._models_checked = True
            self._build_model_menu()

    def _hide(self) -> None:
        if self.window:
            self.window.set_visible(False)

    def _dismiss(self) -> None:
        if self._keep_idle:
            self._present(idle=True)
        else:
            self._hide()

    def _toggle(self) -> None:
        if self.window and self.window.get_visible() and not self._idle:
            self._dismiss()
        else:
            self._present()

    def _focus_query(self) -> None:
        if self.query:
            self.query.grab_focus()

    def _clear_query(self) -> None:
        if self.query:
            self.query.set_text("")
            self.query.grab_focus()

    def _on_query_changed(self, entry: Gtk.Entry) -> None:
        text = entry.get_text().strip()
        if text:
            self._idle = False
            self._set_expanded(True)
        self._suggestion_generation += 1
        generation = self._suggestion_generation
        if not text:
            self._refresh_history_suggestions()
            return
        self._run_worker(lambda: self.engine.suggest(text), lambda result, error: self._apply_suggestions(generation, result, error))

    def _apply_suggestions(self, generation: int, result: object, error: Exception | None) -> None:
        if generation != self._suggestion_generation:
            return
        suggestions = result if isinstance(result, list) else []
        self._populate_results([str(item) for item in suggestions[:6]])

    def _refresh_history_suggestions(self) -> None:
        generation = self._suggestion_generation
        self._run_worker(self.engine.history, lambda result, error: self._apply_suggestions(generation, result, error))

    def _populate_results(self, items: list[str]) -> None:
        if not self.results:
            return
        while child := self.results.get_first_child():
            self.results.remove(child)
        for value in items:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            box.add_css_class("result-row")
            bullet = Gtk.Label(label="↳")
            bullet.add_css_class("result-mark")
            box.append(bullet)
            label = Gtk.Label(label=value)
            label.set_xalign(0)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_hexpand(True)
            label.add_css_class("result-text")
            box.append(label)
            row.set_child(box)
            row.set_activatable(True)
            self.results.append(row)

    def _activate_result(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        child = row.get_child()
        label = child.get_last_child() if child else None
        if label and self.query:
            value = label.get_text()
            self.query.set_text(value)
            self.query.set_position(-1)
            if not value.endswith(" "):
                self._submit()

    def _query_key_pressed(self, _controller: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gtk.ModifierType) -> bool:
        if not self.results:
            return False
        selected = self.results.get_selected_row()
        if keyval == Gdk.KEY_Down:  # Down
            target = self.results.get_row_at_index(0) if selected is None else self.results.get_row_at_index(selected.get_index() + 1)
            if target:
                self.results.select_row(target)
            return True
        if keyval == Gdk.KEY_Up and selected is not None:  # Up
            target = self.results.get_row_at_index(max(0, selected.get_index() - 1))
            if target:
                self.results.select_row(target)
            return True
        if keyval == Gdk.KEY_Tab and selected is not None:
            label = selected.get_child().get_last_child()
            self.query.set_text(label.get_text())
            self.query.set_position(-1)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and selected is not None:  # Return / keypad Enter
            self._activate_result(self.results, selected)
            return True
        return False

    def _submit(self, *_args: object) -> None:
        if not self.query or self._busy:
            return
        text = self.query.get_text().strip()
        if not text:
            return
        self._busy = True
        self._set_expanded(True)
        if self.output:
            self.output.set_text("")
        self._set_status("WORKING")

        def emit(chunk: str) -> None:
            GLib.idle_add(self._append_output, chunk)

        self._run_worker(lambda: self.engine.execute(text, emit), lambda _result, error: self._execution_finished(text, error))

    def _append_output(self, chunk: str) -> bool:
        if self.output:
            self.output.set_text(self.output.get_text() + chunk)
        return GLib.SOURCE_REMOVE

    def _execution_finished(self, text: str, error: Exception | None) -> None:
        self._busy = False
        if error:
            self._show_error(error)
        else:
            self._set_status("DONE")
            if text.casefold() == "start ollama":
                self._build_model_menu()
            if text.casefold().startswith(("open ", "search web for ", "search the web for ", "run agent ")):
                self._hide()
            self._refresh_history_suggestions()

    def _show_history(self, *_args: object) -> None:
        self._set_status("HISTORY")
        self._run_worker(self.engine.history, lambda result, error: self._show_history_result(result, error))

    def _show_history_result(self, result: object, error: Exception | None) -> None:
        if error:
            self._show_error(error)
        elif self.output:
            values = result if isinstance(result, list) else []
            self.output.set_text("\n".join(str(item) for item in values[:20]) or "No recent commands")
            self._set_status("HISTORY")

    def _show_error(self, error: Exception) -> None:
        if self.output:
            self.output.set_text(f"{error}")
        self._set_status("ERROR")

    def _set_status(self, message: str) -> None:
        if self.status:
            self.status.set_text(message)

    @staticmethod
    def _run_worker(work: Callable[[], object], done: Callable[[object, Exception | None], None]) -> None:
        def run() -> None:
            result: object = None
            error: Exception | None = None
            try:
                result = work()
            except Exception as exc:
                error = exc
            GLib.idle_add(lambda: (done(result, error), GLib.SOURCE_REMOVE)[1])

        threading.Thread(target=run, daemon=True, name="nanite-bar-worker").start()


if __name__ == "__main__":
    raise SystemExit(NaniteBar().run(sys.argv))
