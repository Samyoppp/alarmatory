import tkinter as tk
from datetime import datetime
import json
import os
import paho.mqtt.client as mqtt
from data import (
    consumables,
    CONFIG_FILE,
    USAGE_FILE,
    load_consumables,
    get_yearly_monthly_totals
)

MQTT_BROKER = "192.168.4.1"
MQTT_PORT = 1883
MQTT_TOPIC = "alarmatory/ui"
MAX_BINS = 10


def format_interval_display(seconds):
    """Formats seconds into a readable button label (e.g., '43200s (12h)')."""
    sec = int(seconds)
    if sec % 86400 == 0:
        return f"{sec}s ({sec // 86400}d)"
    if sec % 3600 == 0:
        return f"{sec}s ({sec // 3600}h)"
    if sec >= 60 and sec % 60 == 0:
        return f"{sec}s ({sec // 60}m)"
    return f"{sec}s"


class TouchKeypad(tk.Toplevel):
    """On-screen numeric keypad for editing calibration values without a keyboard."""
    def __init__(self, parent, field_label, initial_val, on_confirm):
        super().__init__(parent)
        self.title(f"Edit {field_label}")
        self.configure(bg="#1e1e1e")
        self.geometry("360x440")
        self.transient(parent)
        self.grab_set()

        self.on_confirm = on_confirm
        self.current_str = str(initial_val)

        tk.Label(self, text=field_label, font=("Helvetica", 15, "bold"), bg="#1e1e1e", fg="#cccccc").pack(pady=(12, 4))

        self.display = tk.Label(
            self, text=self.current_str, font=("Helvetica", 24, "bold"),
            bg="#2d2d30", fg="#ffffff", relief="sunken", anchor="e", padx=12, pady=8
        )
        self.display.pack(fill="x", padx=20, pady=8)

        grid_frame = tk.Frame(self, bg="#1e1e1e")
        grid_frame.pack(expand=True, fill="both", padx=20, pady=8)

        buttons = [
            ("7", 0, 0), ("8", 0, 1), ("9", 0, 2),
            ("4", 1, 0), ("5", 1, 1), ("6", 1, 2),
            ("1", 2, 0), ("2", 2, 1), ("3", 2, 2),
            (".", 3, 0), ("0", 3, 1), ("⌫", 3, 2),
        ]

        for r in range(4):
            grid_frame.rowconfigure(r, weight=1)
        for c in range(3):
            grid_frame.columnconfigure(c, weight=1)

        for label, r, c in buttons:
            btn = tk.Button(
                grid_frame, text=label, font=("Helvetica", 18, "bold"),
                bg="#3e3e42", fg="#ffffff", activebackground="#007acc",
                command=lambda l=label: self.press_key(l)
            )
            btn.grid(row=r, column=c, sticky="nsew", padx=4, pady=4)

        action_frame = tk.Frame(self, bg="#1e1e1e")
        action_frame.pack(fill="x", padx=20, pady=(4, 15))

        tk.Button(
            action_frame, text="Cancel", font=("Helvetica", 14, "bold"),
            bg="#8b1e1e", fg="#ffffff", pady=8, command=self.destroy
        ).pack(side="left", expand=True, fill="x", padx=(0, 5))

        tk.Button(
            action_frame, text="OK", font=("Helvetica", 14, "bold"),
            bg="#1e5631", fg="#ffffff", pady=8, command=self.confirm
        ).pack(side="right", expand=True, fill="x", padx=(5, 0))

    def press_key(self, key):
        if key == "⌫":
            self.current_str = self.current_str[:-1]
        elif key == ".":
            if "." not in self.current_str:
                self.current_str += "."
        else:
            if self.current_str == "0":
                self.current_str = key
            else:
                self.current_str += key
        self.display.config(text=self.current_str if self.current_str else "0")

    def confirm(self):
        try:
            val = float(self.current_str) if self.current_str else 0.0
            self.on_confirm(val)
            self.destroy()
        except ValueError:
            pass


class IntervalKeypad(tk.Toplevel):
    """Numeric keypad + quick presets for setting a bin's measurement interval (in seconds)."""
    def __init__(self, parent, bin_name, initial_sec, on_confirm):
        super().__init__(parent)
        self.title(f"{bin_name.upper()} Measurement Frequency")
        self.configure(bg="#1e1e1e")
        self.geometry("420x480")
        self.transient(parent)
        self.grab_set()

        self.on_confirm = on_confirm
        self.current_str = str(int(initial_sec))

        tk.Label(
            self, text=f"{bin_name.upper()}: Interval (Seconds)",
            font=("Helvetica", 15, "bold"), bg="#1e1e1e", fg="#cccccc"
        ).pack(pady=(10, 4))

        self.display = tk.Label(
            self, text=self.current_str, font=("Helvetica", 24, "bold"),
            bg="#2d2d30", fg="#4ec9b0", relief="sunken", anchor="e", padx=12, pady=6
        )
        self.display.pack(fill="x", padx=20, pady=6)

        # Quick preset buttons for common test & production intervals
        preset_frame = tk.Frame(self, bg="#1e1e1e")
        preset_frame.pack(fill="x", padx=20, pady=4)

        presets = [
            ("10s (Test)", 10),
            ("1h (3600s)", 3600),
            ("12h (2x/Day)", 43200),
            ("24h (1x/Day)", 86400),
        ]
        for label, sec in presets:
            tk.Button(
                preset_frame, text=label, font=("Helvetica", 11, "bold"),
                bg="#2d2d30", fg="#dcdcaa", activebackground="#007acc",
                pady=6, command=lambda s=sec: self.set_preset(s)
            ).pack(side="left", expand=True, fill="x", padx=2)

        grid_frame = tk.Frame(self, bg="#1e1e1e")
        grid_frame.pack(expand=True, fill="both", padx=20, pady=6)

        buttons = [
            ("7", 0, 0), ("8", 0, 1), ("9", 0, 2),
            ("4", 1, 0), ("5", 1, 1), ("6", 1, 2),
            ("1", 2, 0), ("2", 2, 1), ("3", 2, 2),
            ("Clear", 3, 0), ("0", 3, 1), ("⌫", 3, 2),
        ]

        for r in range(4):
            grid_frame.rowconfigure(r, weight=1)
        for c in range(3):
            grid_frame.columnconfigure(c, weight=1)

        for label, r, c in buttons:
            btn = tk.Button(
                grid_frame, text=label, font=("Helvetica", 16, "bold"),
                bg="#3e3e42", fg="#ffffff", activebackground="#007acc",
                command=lambda l=label: self.press_key(l)
            )
            btn.grid(row=r, column=c, sticky="nsew", padx=4, pady=4)

        action_frame = tk.Frame(self, bg="#1e1e1e")
        action_frame.pack(fill="x", padx=20, pady=(4, 14))

        tk.Button(
            action_frame, text="Cancel", font=("Helvetica", 14, "bold"),
            bg="#8b1e1e", fg="#ffffff", pady=8, command=self.destroy
        ).pack(side="left", expand=True, fill="x", padx=(0, 5))

        tk.Button(
            action_frame, text="OK", font=("Helvetica", 14, "bold"),
            bg="#1e5631", fg="#ffffff", pady=8, command=self.confirm
        ).pack(side="right", expand=True, fill="x", padx=(5, 0))

    def set_preset(self, sec):
        self.current_str = str(sec)
        self.display.config(text=self.current_str)

    def press_key(self, key):
        if key == "⌫":
            self.current_str = self.current_str[:-1]
        elif key == "Clear":
            self.current_str = ""
        else:
            if self.current_str == "0":
                self.current_str = key
            else:
                self.current_str += key
        self.display.config(text=self.current_str if self.current_str else "0")

    def confirm(self):
        try:
            val = int(self.current_str) if self.current_str else 10
            if val < 1:
                val = 1
            self.on_confirm(val)
            self.destroy()
        except ValueError:
            pass


class TouchKeyboard(tk.Toplevel):
    """On-screen QWERTY keyboard styled identically to TouchKeypad for naming new bins."""
    def __init__(self, parent, title_text, existing_names, on_confirm):
        super().__init__(parent)
        self.title(title_text)
        self.configure(bg="#1e1e1e")
        self.geometry("760x420")
        self.transient(parent)
        self.grab_set()

        self.existing_names = set(existing_names)
        self.on_confirm = on_confirm
        self.current_str = ""

        tk.Label(self, text=title_text, font=("Helvetica", 15, "bold"), bg="#1e1e1e", fg="#cccccc").pack(pady=(10, 4))

        self.display = tk.Label(
            self, text="", font=("Helvetica", 22, "bold"),
            bg="#2d2d30", fg="#4ec9b0", relief="sunken", anchor="w", padx=12, pady=8
        )
        self.display.pack(fill="x", padx=16, pady=6)

        self.error_label = tk.Label(self, text="", font=("Helvetica", 12, "bold"), bg="#1e1e1e", fg="#f48771")
        self.error_label.pack()

        rows = [
            ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
            ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
            ["a", "s", "d", "f", "g", "h", "j", "k", "l", "_"],
            ["z", "x", "c", "v", "b", "n", "m", "-", "⌫"]
        ]

        keys_container = tk.Frame(self, bg="#1e1e1e")
        keys_container.pack(expand=True, fill="both", padx=16, pady=6)

        for r_idx, row_keys in enumerate(rows):
            row_frame = tk.Frame(keys_container, bg="#1e1e1e")
            row_frame.pack(expand=True, fill="both", pady=2)
            for key in row_keys:
                bg_col = "#5a2d2d" if key == "⌫" else "#3e3e42"
                btn = tk.Button(
                    row_frame, text=key, font=("Helvetica", 16, "bold"),
                    bg=bg_col, fg="#ffffff", activebackground="#007acc",
                    command=lambda k=key: self.press_key(k)
                )
                btn.pack(side="left", expand=True, fill="both", padx=2)

        action_frame = tk.Frame(self, bg="#1e1e1e")
        action_frame.pack(fill="x", padx=16, pady=(4, 12))

        tk.Button(
            action_frame, text="Cancel", font=("Helvetica", 15, "bold"),
            bg="#8b1e1e", fg="#ffffff", pady=8, command=self.destroy
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

        tk.Button(
            action_frame, text="OK", font=("Helvetica", 15, "bold"),
            bg="#1e5631", fg="#ffffff", pady=8, command=self.confirm
        ).pack(side="right", expand=True, fill="x", padx=(6, 0))

    def press_key(self, key):
        self.error_label.config(text="")
        if key == "⌫":
            self.current_str = self.current_str[:-1]
        else:
            if len(self.current_str) < 20:
                self.current_str += key
        self.display.config(text=self.current_str)

    def confirm(self):
        cleaned = self.current_str.strip().lower()
        if not cleaned:
            self.error_label.config(text="Name cannot be empty.")
            return
        if cleaned in self.existing_names:
            self.error_label.config(text=f"'{cleaned}' already exists.")
            return
        self.on_confirm(cleaned)
        self.destroy()


class ConfirmDialog(tk.Toplevel):
    """Touch-friendly confirmation popup."""
    def __init__(self, parent, message, confirm_text, on_yes):
        super().__init__(parent)
        self.title("Confirm")
        self.configure(bg="#1e1e1e")
        self.geometry("420x220")
        self.transient(parent)
        self.grab_set()
        self.on_yes = on_yes

        tk.Label(
            self, text=message, font=("Helvetica", 15, "bold"),
            bg="#1e1e1e", fg="#ffffff", wraplength=380, justify="center"
        ).pack(expand=True, padx=20, pady=20)

        btn_frame = tk.Frame(self, bg="#1e1e1e")
        btn_frame.pack(fill="x", padx=20, pady=(0, 18))

        tk.Button(
            btn_frame, text="Cancel", font=("Helvetica", 15, "bold"),
            bg="#444444", fg="#ffffff", pady=10, command=self.destroy
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

        tk.Button(
            btn_frame, text=confirm_text, font=("Helvetica", 15, "bold"),
            bg="#8b1e1e", fg="#ffffff", pady=10, command=self.confirm
        ).pack(side="right", expand=True, fill="x", padx=(6, 0))

    def confirm(self):
        self.on_yes()
        self.destroy()


def bind_touch_scroll(canvas, inner_frame, orientation="vertical"):
    """Enables finger drag-scrolling and auto-updates scrollregion on a Tkinter Canvas."""
    def _on_frame_configure(event):
        canvas.configure(scrollregion=canvas.bbox("all"))

    inner_frame.bind("<Configure>", _on_frame_configure)

    def _on_press(event):
        canvas.scan_mark(event.x, event.y)

    def _on_drag(event):
        if orientation == "vertical":
            canvas.scan_dragto(0, event.y, gain=1)
        else:
            canvas.scan_dragto(event.x, 0, gain=1)

    for widget in (canvas, inner_frame):
        widget.bind("<ButtonPress-1>", _on_press)
        widget.bind("<B1-Motion>", _on_drag)


class VolumeOverlay(tk.Frame):
    """Full-screen Yearly Volume Graph menu matching the Calibration Menu layout."""
    def __init__(self, parent, on_close):
        super().__init__(parent, bg="#1e1e1e")
        self.on_close = on_close
        self.current_year = datetime.now().year

        load_consumables()
        self.bin_names = list(consumables.keys())
        self.selected_tab = self.bin_names[0] if self.bin_names else "ALL"

        top_bar = tk.Frame(self, bg="#007acc", pady=8, padx=10)
        top_bar.pack(fill="x")
        tk.Label(
            top_bar, text=f"VOLUME USED — {self.current_year} YEARLY GRAPH",
            font=("Helvetica", 18, "bold"), bg="#007acc", fg="#ffffff"
        ).pack(side="left", padx=6)

        tk.Button(
            top_bar, text="Reset History", font=("Helvetica", 13, "bold"),
            bg="#5a1d1d", fg="#f48771", activebackground="#8b1e1e",
            padx=10, pady=4, command=self.confirm_reset
        ).pack(side="right", padx=4)

        tab_wrapper = tk.Frame(self, bg="#1e1e1e", height=64)
        tab_wrapper.pack(fill="x", padx=20, pady=(8, 4))
        tab_wrapper.pack_propagate(False)

        self.tab_canvas = tk.Canvas(tab_wrapper, bg="#1e1e1e", highlightthickness=0, height=56)
        self.tab_canvas.pack(fill="both", expand=True)

        self.tab_frame = tk.Frame(self.tab_canvas, bg="#1e1e1e")
        self.tab_canvas.create_window((0, 0), window=self.tab_frame, anchor="nw")
        bind_touch_scroll(self.tab_canvas, self.tab_frame, orientation="horizontal")

        self.tab_buttons = {}
        self.build_tabs()

        stats_frame = tk.Frame(self, bg="#252526", bd=2, relief="ridge", padx=16, pady=8)
        stats_frame.pack(fill="x", padx=20, pady=4)

        self.stat_left = tk.Label(
            stats_frame, text="Total Used (Year): 0.00 kg",
            font=("Helvetica", 15, "bold"), bg="#252526", fg="#4ec9b0"
        )
        self.stat_left.pack(side="left")

        self.stat_right = tk.Label(
            stats_frame, text="Lifetime Logged: 0.00 kg",
            font=("Helvetica", 15, "bold"), bg="#252526", fg="#dcdcaa"
        )
        self.stat_right.pack(side="right")

        graph_wrapper = tk.Frame(self, bg="#252526", bd=2, relief="ridge", padx=10, pady=10)
        graph_wrapper.pack(expand=True, fill="both", padx=20, pady=4)

        self.graph_canvas = tk.Canvas(graph_wrapper, bg="#1e1e1e", highlightthickness=0)
        self.graph_canvas.pack(fill="both", expand=True)
        self.graph_canvas.bind("<Configure>", lambda e: self.draw_graph())

        bottom_bar = tk.Frame(self, bg="#1e1e1e", pady=10)
        bottom_bar.pack(fill="x", padx=20)

        tk.Button(
            bottom_bar, text="Back to Dashboard", font=("Helvetica", 16, "bold"),
            bg="#444444", fg="#ffffff", pady=10, command=self.on_close
        ).pack(fill="x")

        self.select_tab(self.selected_tab)

    def build_tabs(self):
        for w in self.tab_frame.winfo_children():
            w.destroy()
        self.tab_buttons.clear()

        tabs = self.bin_names + ["ALL"]
        for name in tabs:
            label = "ALL BINS" if name == "ALL" else name.upper()
            btn = tk.Button(
                self.tab_frame, text=label, font=("Helvetica", 15, "bold"),
                padx=16, pady=10, command=lambda n=name: self.select_tab(n)
            )
            btn.pack(side="left", padx=4)
            btn.bind("<ButtonPress-1>", lambda e: self.tab_canvas.scan_mark(e.x, e.y))
            btn.bind("<B1-Motion>", lambda e: self.tab_canvas.scan_dragto(e.x, 0, gain=1))
            self.tab_buttons[name] = btn

    def select_tab(self, name):
        self.selected_tab = name
        for n, btn in self.tab_buttons.items():
            if n == name:
                btn.config(bg="#007acc", fg="#ffffff")
            else:
                btn.config(bg="#2d2d30", fg="#aaaaaa")
        self.draw_graph()

    def confirm_reset(self):
        ConfirmDialog(
            self,
            "Clear all recorded yearly usage history?",
            "Reset",
            self.reset_history
        )

    def reset_history(self):
        try:
            if os.path.exists(USAGE_FILE):
                with open(USAGE_FILE, "w") as f:
                    json.dump({}, f)
        except Exception as e:
            print(f"Error resetting usage file: {e}")
        self.draw_graph()

    def draw_graph(self):
        load_consumables()
        c = self.graph_canvas
        c.delete("all")

        w = c.winfo_width()
        h = c.winfo_height()
        if w < 50 or h < 50:
            return

        pad_left = 65
        pad_right = 25
        pad_top = 30
        pad_bottom = 45

        plot_w = w - pad_left - pad_right
        plot_h = h - pad_top - pad_bottom

        if self.selected_tab == "ALL":
            labels = [b.upper() for b in self.bin_names]
            values = [sum(get_yearly_monthly_totals(b, self.current_year)) for b in self.bin_names]
            total_year = sum(values)
            total_lifetime = sum(item.weightUsed for item in consumables.values())
            self.stat_left.config(text=f"All Bins Used ({self.current_year}): {total_year:.2f} kg")
            self.stat_right.config(text=f"Combined Lifetime: {total_lifetime:.2f} kg")
            bar_color = "#4ec9b0"
        else:
            labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
            values = get_yearly_monthly_totals(self.selected_tab, self.current_year)
            total_year = sum(values)
            item = consumables.get(self.selected_tab)
            lifetime = item.weightUsed if item else 0.0
            full_wt = item.weightFull if item else 0.0
            self.stat_left.config(text=f"{self.selected_tab.upper()} ({self.current_year}): {total_year:.2f} kg")
            self.stat_right.config(text=f"Lifetime: {lifetime:.2f} kg  |  Full Bin: {full_wt:.1f} kg")
            bar_color = "#007acc"

        max_val = max(values) if values else 0.0
        y_max = max(max_val * 1.2, 1.0)

        grid_steps = 4
        for i in range(grid_steps + 1):
            frac = i / grid_steps
            y = pad_top + plot_h - (frac * plot_h)
            val_label = f"{frac * y_max:.1f} kg"
            c.create_line(pad_left, y, pad_left + plot_w, y, fill="#333333", dash=(3, 3))
            c.create_text(pad_left - 8, y, text=val_label, fill="#aaaaaa", font=("Helvetica", 11), anchor="e")

        c.create_line(pad_left, pad_top, pad_left, pad_top + plot_h, fill="#888888", width=2)
        c.create_line(pad_left, pad_top + plot_h, pad_left + plot_w, pad_top + plot_h, fill="#888888", width=2)

        num_bars = len(labels)
        if num_bars == 0:
            return

        slot_w = plot_w / num_bars
        bar_w = min(slot_w * 0.62, 54)

        for idx, (lbl, val) in enumerate(zip(labels, values)):
            cx = pad_left + (idx + 0.5) * slot_w
            bar_h = (val / y_max) * plot_h
            x0 = cx - bar_w / 2
            x1 = cx + bar_w / 2
            y1 = pad_top + plot_h
            y0 = y1 - bar_h

            fill_col = bar_color
            if self.selected_tab != "ALL" and (idx + 1) == datetime.now().month:
                fill_col = "#4ec9b0"

            if val > 0:
                c.create_rectangle(x0, y0, x1, y1, fill=fill_col, outline="#ffffff", width=1)
                c.create_text(
                    cx, y0 - 10, text=f"{val:.2f}",
                    fill="#ffffff", font=("Helvetica", 10, "bold")
                )

            c.create_text(
                cx, y1 + 18, text=lbl,
                fill="#dddddd", font=("Helvetica", 11, "bold")
            )


class TechnicalCalibrationOverlay(tk.Frame):
    """Scrollable sub-menu inside Calibration Menu to adjust HX711 calibration_factor per bin."""
    def __init__(self, parent, buffer, on_back):
        super().__init__(parent, bg="#1e1e1e")
        self.buffer = buffer
        self.on_back = on_back

        top_bar = tk.Frame(self, bg="#8a6d1b", pady=10)
        top_bar.pack(fill="x")
        tk.Label(top_bar, text="TECHNICAL MENU — LOAD CELL CALIBRATION", font=("Helvetica", 18, "bold"), bg="#8a6d1b", fg="#ffffff").pack()

        tk.Label(
            self,
            text="Swipe/scroll to adjust HX711 calibration_factor per ESP32-C3 bin (Default: 26999.0)",
            font=("Helvetica", 13), bg="#1e1e1e", fg="#cccccc"
        ).pack(pady=(8, 4))

        scroll_wrapper = tk.Frame(self, bg="#252526", bd=2, relief="ridge")
        scroll_wrapper.pack(expand=True, fill="both", padx=20, pady=5)

        self.canvas = tk.Canvas(scroll_wrapper, bg="#252526", highlightthickness=0)
        scrollbar = tk.Scrollbar(scroll_wrapper, orient="vertical", command=self.canvas.yview, width=24)
        self.canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.list_frame = tk.Frame(self.canvas, bg="#252526", padx=16, pady=10)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfig(self.canvas_window, width=e.width))
        bind_touch_scroll(self.canvas, self.list_frame, orientation="vertical")

        self.factor_buttons = {}
        for idx, name in enumerate(self.buffer.keys()):
            row = tk.Frame(self.list_frame, bg="#2d2d30", bd=1, relief="solid", padx=12, pady=8)
            row.pack(fill="x", pady=5)

            lbl = tk.Label(
                row, text=f"{name.upper()} Calibration Factor:", font=("Helvetica", 16, "bold"),
                bg="#2d2d30", fg="#ffffff", anchor="w"
            )
            lbl.pack(side="left")

            btn = tk.Button(
                row, text=f"{self.buffer[name]['calibrationFactor']}", font=("Helvetica", 18, "bold"),
                bg="#3e3e42", fg="#dcdcaa", activebackground="#007acc",
                width=14, pady=6, command=lambda n=name: self.open_keypad(n)
            )
            btn.pack(side="right")
            self.factor_buttons[name] = btn

            for w in (row, lbl):
                w.bind("<ButtonPress-1>", lambda e: self.canvas.scan_mark(e.x, e.y))
                w.bind("<B1-Motion>", lambda e: self.canvas.scan_dragto(0, e.y, gain=1))

        bottom_bar = tk.Frame(self, bg="#1e1e1e", pady=12)
        bottom_bar.pack(fill="x", padx=20)

        tk.Button(
            bottom_bar, text="Done (Return to Calibration Menu)", font=("Helvetica", 16, "bold"),
            bg="#007acc", fg="#ffffff", pady=12, command=self.on_back
        ).pack(fill="x")

    def open_keypad(self, name):
        current_val = self.buffer[name]["calibrationFactor"]
        TouchKeypad(self, f"{name.upper()} Calibration Factor", current_val, lambda v: self.update_factor(name, v))

    def update_factor(self, name, new_val):
        self.buffer[name]["calibrationFactor"] = new_val
        self.factor_buttons[name].config(text=f"{new_val}")


class CalibrationOverlay(tk.Frame):
    """Full-screen calibration menu supporting up to 10 bins with per-bin measurement frequency."""
    def __init__(self, parent, mqtt_client, on_close):
        super().__init__(parent, bg="#1e1e1e")
        self.mqtt_client = mqtt_client
        self.on_close = on_close

        load_consumables()
        self.buffer = {}
        for name, item in consumables.items():
            self.buffer[name] = {
                "weightUsed": item.weightUsed,
                "weightFull": item.weightFull,
                "alertThreshold": item.alertThreshold,
                "warningThreshold": item.warningThreshold,
                "calibrationFactor": item.calibrationFactor,
                "measureInterval": item.measureInterval
            }

        self.selected_name = list(self.buffer.keys())[0]

        top_bar = tk.Frame(self, bg="#007acc", pady=8, padx=10)
        top_bar.pack(fill="x")
        tk.Label(top_bar, text="CALIBRATION MENU", font=("Helvetica", 18, "bold"), bg="#007acc", fg="#ffffff").pack(side="left", padx=6)

        tk.Button(
            top_bar, text="⚙ Technical", font=("Helvetica", 14, "bold"),
            bg="#2d2d30", fg="#dcdcaa", activebackground="#3e3e42",
            padx=10, pady=4, command=self.open_technical_menu
        ).pack(side="right", padx=4)

        self.add_btn = tk.Button(
            top_bar, text="+ Add Bin", font=("Helvetica", 14, "bold"),
            bg="#1e5631", fg="#ffffff", activebackground="#2a7543",
            padx=10, pady=4, command=self.open_add_bin
        )
        self.add_btn.pack(side="right", padx=4)

        tab_wrapper = tk.Frame(self, bg="#1e1e1e", height=64)
        tab_wrapper.pack(fill="x", padx=20, pady=(8, 4))
        tab_wrapper.pack_propagate(False)

        self.tab_canvas = tk.Canvas(tab_wrapper, bg="#1e1e1e", highlightthickness=0, height=56)
        self.tab_canvas.pack(fill="both", expand=True)

        self.tab_frame = tk.Frame(self.tab_canvas, bg="#1e1e1e")
        self.tab_canvas.create_window((0, 0), window=self.tab_frame, anchor="nw")
        bind_touch_scroll(self.tab_canvas, self.tab_frame, orientation="horizontal")

        self.tab_buttons = {}
        self.rebuild_tabs()

        self.fields_frame = tk.Frame(self, bg="#252526", bd=2, relief="ridge", padx=20, pady=8)
        self.fields_frame.pack(expand=True, fill="both", padx=20, pady=4)

        self.field_defs = [
            ("weightUsed", "Weight Used (kg)"),
            ("weightFull", "Full Bin Weight (kg)"),
            ("alertThreshold", "Alert Threshold (0.0 - 1.0)"),
            ("warningThreshold", "Warning Threshold (0.0 - 1.0)"),
            ("measureInterval", "Measure Interval (sec)")
        ]
        self.value_buttons = {}

        for idx, (key, label) in enumerate(self.field_defs):
            self.fields_frame.rowconfigure(idx, weight=1)
            self.fields_frame.columnconfigure(0, weight=1)
            self.fields_frame.columnconfigure(1, weight=1)

            tk.Label(
                self.fields_frame, text=label, font=("Helvetica", 15, "bold"),
                bg="#252526", fg="#ffffff", anchor="w"
            ).grid(row=idx, column=0, sticky="w", pady=3)

            val_btn = tk.Button(
                self.fields_frame, text="0.0", font=("Helvetica", 16, "bold"),
                bg="#3e3e42", fg="#4ec9b0", activebackground="#007acc",
                width=14, pady=4, command=lambda k=key, l=label: self.open_keypad(k, l)
            )
            val_btn.grid(row=idx, column=1, sticky="e", pady=3)
            self.value_buttons[key] = val_btn

        self.fields_frame.rowconfigure(5, weight=1)
        self.delete_btn = tk.Button(
            self.fields_frame, text="Delete Selected Bin", font=("Helvetica", 14, "bold"),
            bg="#5a1d1d", fg="#f48771", activebackground="#8b1e1e",
            pady=5, command=self.confirm_delete_bin
        )
        self.delete_btn.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(6, 2))

        bottom_bar = tk.Frame(self, bg="#1e1e1e", pady=10)
        bottom_bar.pack(fill="x", padx=20)

        tk.Button(
            bottom_bar, text="Back (Discard)", font=("Helvetica", 16, "bold"),
            bg="#444444", fg="#ffffff", pady=10, command=self.on_close
        ).pack(side="left", expand=True, fill="x", padx=(0, 8))

        tk.Button(
            bottom_bar, text="Save & Apply", font=("Helvetica", 16, "bold"),
            bg="#1e5631", fg="#ffffff", pady=10, command=self.save_and_close
        ).pack(side="right", expand=True, fill="x", padx=(8, 0))

        self.tech_overlay = None
        self.select_consumable(self.selected_name)

    def rebuild_tabs(self):
        for w in self.tab_frame.winfo_children():
            w.destroy()
        self.tab_buttons.clear()

        for name in self.buffer.keys():
            btn = tk.Button(
                self.tab_frame, text=name.upper(), font=("Helvetica", 15, "bold"),
                padx=16, pady=10, command=lambda n=name: self.select_consumable(n)
            )
            btn.pack(side="left", padx=4)
            btn.bind("<ButtonPress-1>", lambda e: self.tab_canvas.scan_mark(e.x, e.y))
            btn.bind("<B1-Motion>", lambda e: self.tab_canvas.scan_dragto(e.x, 0, gain=1))
            self.tab_buttons[name] = btn

        if len(self.buffer) >= MAX_BINS:
            self.add_btn.config(state="disabled", text=f"Max ({MAX_BINS})")
        else:
            self.add_btn.config(state="normal", text=f"+ Add Bin ({len(self.buffer)}/{MAX_BINS})")

    def open_add_bin(self):
        if len(self.buffer) >= MAX_BINS:
            return
        TouchKeyboard(self, "Enter New Bin Name (match Arduino consumableName)", self.buffer.keys(), self.create_new_bin)

    def create_new_bin(self, new_name):
        self.buffer[new_name] = {
            "weightUsed": 0.0,
            "weightFull": 6.0,
            "alertThreshold": 0.2,
            "warningThreshold": 0.3,
            "calibrationFactor": 26999.0,
            "measureInterval": 10
        }
        self.rebuild_tabs()
        self.select_consumable(new_name)

    def confirm_delete_bin(self):
        if len(self.buffer) <= 1:
            return
        ConfirmDialog(
            self,
            f"Delete '{self.selected_name.upper()}' from the system?",
            "Delete",
            self.delete_selected_bin
        )

    def delete_selected_bin(self):
        if len(self.buffer) <= 1:
            return
        del self.buffer[self.selected_name]
        self.selected_name = list(self.buffer.keys())[0]
        self.rebuild_tabs()
        self.select_consumable(self.selected_name)

    def open_technical_menu(self):
        if self.tech_overlay is None:
            self.tech_overlay = TechnicalCalibrationOverlay(self, self.buffer, self.close_technical_menu)
            self.tech_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)

    def close_technical_menu(self):
        if self.tech_overlay is not None:
            self.tech_overlay.destroy()
            self.tech_overlay = None

    def select_consumable(self, name):
        self.selected_name = name
        for n, btn in self.tab_buttons.items():
            if n == name:
                btn.config(bg="#007acc", fg="#ffffff")
            else:
                btn.config(bg="#2d2d30", fg="#aaaaaa")

        if len(self.buffer) <= 1:
            self.delete_btn.config(state="disabled")
        else:
            self.delete_btn.config(state="normal", text=f"Delete '{name.upper()}'")

        self.refresh_values()

    def refresh_values(self):
        current = self.buffer[self.selected_name]
        for key, btn in self.value_buttons.items():
            if key == "measureInterval":
                btn.config(text=format_interval_display(current[key]))
            else:
                btn.config(text=f"{current[key]}")

    def open_keypad(self, key, label):
        current_val = self.buffer[self.selected_name][key]
        if key == "measureInterval":
            IntervalKeypad(self, self.selected_name, current_val, lambda v: self.update_val(key, v))
        else:
            TouchKeypad(self, f"{self.selected_name.upper()}: {label}", current_val, lambda v: self.update_val(key, v))

    def update_val(self, key, new_val):
        self.buffer[self.selected_name][key] = new_val
        self.refresh_values()

    def save_and_close(self):
        try:
            with open(CONFIG_FILE, "w") as f:
                json.dump(self.buffer, f, indent=2)
            load_consumables()
            if self.mqtt_client:
                self.mqtt_client.publish("alarmatory/config", payload="reload", qos=1)
                for name, vals in self.buffer.items():
                    self.mqtt_client.publish(f"alarmatory/cal/{name}", payload=str(vals["calibrationFactor"]), qos=1, retain=True)
                    self.mqtt_client.publish(f"alarmatory/freq/{name}", payload=str(int(vals["measureInterval"])), qos=1, retain=True)
        except Exception as e:
            print(f"Failed to save calibration config: {e}")
        self.on_close()


class AlarmatoryTouchscreenApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Alarmatory Dashboard")

        self.root.attributes("-fullscreen", True)
        self.root.configure(bg="#1e1e1e")
        self.root.bind("<Escape>", lambda event: self.root.attributes("-fullscreen", False))

        self.root.columnconfigure(0, weight=1, uniform="col")
        self.root.columnconfigure(1, weight=1, uniform="col")
        self.root.columnconfigure(2, weight=1, uniform="col")
        self.root.rowconfigure(0, weight=1)

        # --- Column 1 Button (Yearly Volume Graph) ---
        self.btn_col1 = tk.Button(
            self.root,
            text="Volume Used\n(Yearly Graph)",
            font=("Helvetica", 22, "bold"),
            bg="#2d2d30",
            fg="#ffffff",
            activebackground="#3e3e42",
            activeforeground="#ffffff",
            bd=2,
            relief="ridge",
            command=self.on_btn1_click
        )
        self.btn_col1.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)

        # --- Column 2 Button (Calibration Menu) ---
        self.btn_col2 = tk.Button(
            self.root,
            text="Calibration\nMenu",
            font=("Helvetica", 22, "bold"),
            bg="#2d2d30",
            fg="#ffffff",
            activebackground="#3e3e42",
            activeforeground="#ffffff",
            bd=2,
            relief="ridge",
            command=self.on_btn2_click
        )
        self.btn_col2.grid(row=0, column=1, sticky="nsew", padx=10, pady=10)

        # --- Column 3 Panel (Scrollable Active Alerts & Live Bin Statuses) ---
        self.panel_col3 = tk.Frame(
            self.root,
            bg="#252526",
            bd=2,
            relief="ridge"
        )
        self.panel_col3.grid(row=0, column=2, sticky="nsew", padx=10, pady=10)

        self.header_col3 = tk.Label(
            self.panel_col3,
            text="BIN STATUS & ALERTS",
            font=("Helvetica", 18, "bold"),
            bg="#007acc",
            fg="#ffffff",
            pady=12
        )
        self.header_col3.pack(fill="x")

        col3_scroll_wrapper = tk.Frame(self.panel_col3, bg="#252526")
        col3_scroll_wrapper.pack(fill="both", expand=True, padx=6, pady=6)

        self.col3_canvas = tk.Canvas(col3_scroll_wrapper, bg="#252526", highlightthickness=0)
        col3_scrollbar = tk.Scrollbar(col3_scroll_wrapper, orient="vertical", command=self.col3_canvas.yview, width=20)
        self.col3_canvas.configure(yscrollcommand=col3_scrollbar.set)

        col3_scrollbar.pack(side="right", fill="y")
        self.col3_canvas.pack(side="left", fill="both", expand=True)

        self.status_container = tk.Frame(self.col3_canvas, bg="#252526", padx=4)
        self.col3_canvas_win = self.col3_canvas.create_window((0, 0), window=self.status_container, anchor="nw")
        self.col3_canvas.bind("<Configure>", lambda e: self.col3_canvas.itemconfig(self.col3_canvas_win, width=e.width))
        bind_touch_scroll(self.col3_canvas, self.status_container, orientation="vertical")

        self.waiting_label = tk.Label(
            self.status_container,
            text="Waiting for main.py data...",
            font=("Helvetica", 16),
            bg="#252526",
            fg="#cccccc"
        )
        self.waiting_label.pack(pady=20)

        self.vol_overlay = None
        self.cal_overlay = None
        self.client = None
        self.setup_mqtt()

    def on_btn1_click(self):
        if self.vol_overlay is None:
            self.vol_overlay = VolumeOverlay(self.root, self.close_volume)
            self.vol_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)

    def close_volume(self):
        if self.vol_overlay is not None:
            self.vol_overlay.destroy()
            self.vol_overlay = None

    def on_btn2_click(self):
        if self.cal_overlay is None:
            self.cal_overlay = CalibrationOverlay(self.root, self.client, self.close_calibration)
            self.cal_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)

    def close_calibration(self):
        if self.cal_overlay is not None:
            self.cal_overlay.destroy()
            self.cal_overlay = None

    def setup_mqtt(self):
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
        self.client.on_connect = self.on_mqtt_connect
        self.client.on_message = self.on_mqtt_message

        try:
            self.client.connect(MQTT_BROKER, MQTT_PORT, 60)
            self.client.loop_start()
        except Exception as e:
            self.waiting_label.config(text=f"MQTT Error:\n{e}")

    def on_mqtt_connect(self, client, userdata, flags, rc):
        print(f"Touchscreen UI connected to Mosquitto (rc={rc})")
        client.subscribe(MQTT_TOPIC)

    def on_mqtt_message(self, client, userdata, msg):
        payload_str = msg.payload.decode("utf-8")
        try:
            bins_data = json.loads(payload_str)
            self.root.after(0, self.handle_ui_update, bins_data)
        except json.JSONDecodeError:
            print(f"Invalid JSON on {msg.topic}")

    def handle_ui_update(self, bins_data):
        self.render_bin_statuses(bins_data)
        if self.vol_overlay is not None:
            self.vol_overlay.draw_graph()

    def render_bin_statuses(self, bins_data):
        for widget in self.status_container.winfo_children():
            widget.destroy()

        any_active_alert = False

        for name, info in bins_data.items():
            status = info.get("status", "OK")
            weight = info.get("weight", 0.0)
            interval_sec = info.get("measureInterval", 10)
            alert_time = info.get("lastAlertTime")

            if status == "EMPTY":
                card_bg = "#8b1e1e"
                badge_text = "EMPTY (ALERT)"
                any_active_alert = True
            elif status == "LOW":
                card_bg = "#8a6d1b"
                badge_text = "LOW (WARNING)"
                any_active_alert = True
            else:
                card_bg = "#1e5631"
                badge_text = "OK"

            card = tk.Frame(self.status_container, bg=card_bg, bd=1, relief="solid", padx=10, pady=8)
            card.pack(fill="x", pady=5)

            top_row = tk.Label(
                card,
                text=f"{name.upper()}  —  {badge_text}",
                font=("Helvetica", 15, "bold"),
                bg=card_bg,
                fg="#ffffff",
                anchor="w"
            )
            top_row.pack(fill="x")

            detail_text = f"Weight: {weight:.2f} kg  |  Poll: {format_interval_display(interval_sec)}"
            if alert_time:
                detail_text += f"\nAlerted since: {alert_time}"

            bottom_row = tk.Label(
                card,
                text=detail_text,
                font=("Helvetica", 13),
                bg=card_bg,
                fg="#f0f0f0",
                justify="left",
                anchor="w"
            )
            bottom_row.pack(fill="x", pady=(2, 0))

            for w in (card, top_row, bottom_row):
                w.bind("<ButtonPress-1>", lambda e: self.col3_canvas.scan_mark(e.x, e.y))
                w.bind("<B1-Motion>", lambda e: self.col3_canvas.scan_dragto(0, e.y, gain=1))

        if any_active_alert:
            self.header_col3.config(bg="#c42b1c", text="ACTIVE ALERTS & BINS")
        else:
            self.header_col3.config(bg="#007acc", text="BIN STATUS (ALL OK)")

if __name__ == "__main__":
    root = tk.Tk()
    app = AlarmatoryTouchscreenApp(root)
    root.mainloop()