"""
Alarmatory touchscreen UI (Raspberry Pi) — dark/light "Monarch" style.

Layout matches the Figma section "Monarch restyle — Pi touchscreen 1024×600":
  Sidebar (Dashboard / Volume used / Calibration + broker status)  |  Page
Pages: Dashboard, Volume used, Calibration, Load cell calibration (Technical).

Data/MQTT behaviour:
  * live bin status arrives as JSON on MQTT_TOPIC (alarmatory/ui)
  * Save & apply writes CONFIG_FILE and publishes
      alarmatory/config  -> "reload"
      alarmatory/cal/<bin>  -> calibration factor (retained)
      alarmatory/freq/<bin> -> measure interval seconds (retained)
  * Tare bin publishes
      alarmatory/tare/<bin> -> "tare" (non-retained)
  * Reset history clears USAGE_FILE

Buttons are drawn with tk.Canvas so colors render the same on
the Pi and on macOS (macOS ignores tk.Button background colors).
"""
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
import json
import math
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

# ---------------------------------------------------------------------------
# Design tokens (same values as the "Alarmatory" color variables in Figma)
# ---------------------------------------------------------------------------
THEMES = {
    #                  Figma variable      Dark        Light
    "dark": {
        "bg/app": "#161616", "bg/card": "#212121", "bg/raised": "#2C2C2C", "bg/control": "#1A1A1A",
        "border/subtle": "#3D3D3D", "border/divider": "#333333",
        "text/primary": "#F4F4F4", "text/secondary": "#A3A3A3", "text/muted": "#6F6F6F",
        "text/on-accent": "#FFFFFF", "text/control": "#D4D4D4",
        "accent/primary": "#FF6A2B", "accent/muted": "#A9471D", "accent/pressed": "#E0561C",
        "accent/soft-bg": "#3D271A", "accent/soft-text": "#F09951",
        "status/ok": "#3BCB7F", "status/low": "#F2B33D", "status/empty": "#F2545B",
        "tint": 0.16, "backdrop": "#0B0B0B", "key/pressed": "#3A3A3A",
    },
    "light": {
        "bg/app": "#F6F5F3", "bg/card": "#FFFFFF", "bg/raised": "#EFEDEA", "bg/control": "#FFFFFF",
        "border/subtle": "#D5D1CB", "border/divider": "#E3E0DB",
        "text/primary": "#161616", "text/secondary": "#5E5E5E", "text/muted": "#8E8E8E",
        "text/on-accent": "#FFFFFF", "text/control": "#2E2E2E",
        "accent/primary": "#FF6A2B", "accent/muted": "#F6A880", "accent/pressed": "#E0561C",
        "accent/soft-bg": "#FBE4D5", "accent/soft-text": "#C2571E",
        "status/ok": "#1E9E5E", "status/low": "#C88A0A", "status/empty": "#DF3F48",
        "tint": 0.12, "backdrop": "#E4E2DE", "key/pressed": "#E2DFDA",
    },
}
# Pick with ALARMATORY_THEME=light (or change the default here).
THEME = os.environ.get("ALARMATORY_THEME", "dark").lower()
_T = THEMES.get(THEME, THEMES["dark"])

BG_APP = _T["bg/app"]
BG_CARD = _T["bg/card"]
BG_RAISED = _T["bg/raised"]
BG_CONTROL = _T["bg/control"]
BORDER = _T["border/subtle"]          # outlines of buttons, tabs, value boxes
DIVIDER = _T["border/divider"]        # separator lines
TEXT = _T["text/primary"]
TEXT_2 = _T["text/secondary"]
TEXT_MUTED = _T["text/muted"]
TEXT_ON_ACCENT = _T["text/on-accent"]
TEXT_CONTROL = _T["text/control"]     # text/icons in outlined buttons and value boxes
ACCENT = _T["accent/primary"]
ACCENT_MUTED = _T["accent/muted"]
ACCENT_PRESSED = _T["accent/pressed"]
OK_C = _T["status/ok"]
LOW_C = _T["status/low"]
EMPTY_C = _T["status/empty"]
CHART = ACCENT_MUTED                  # chart/bar
SOFT_BG = _T["accent/soft-bg"]        # light-orange buttons + selected tab (Figma Button/Tonal, Pill/Active)
SOFT_TEXT = _T["accent/soft-text"]
TINT = _T["tint"]                     # opacity of the *-tint colors

TAP_SLOP = 12          # px a finger may move and still count as a tap
FONT_FAMILY = "Helvetica"


def blend(fg, bg, alpha):
    """Mix fg over bg (used for the 16% status tints)."""
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(bb + (ff - bb) * alpha) for ff, bb in zip(f, b))


def _filled_round(c, x0, y0, x1, y1, r, color):
    """Solid rounded rectangle (true circular corners)."""
    r = int(max(0, min(r, (x1 - x0) // 2, (y1 - y0) // 2)))   # whole points -> smooth, even curves
    if r < 1:
        c.create_rectangle(x0, y0, x1, y1, fill=color, outline="")
        return
    d = 2 * r
    # only the straight parts that have size (a zero-height strip made pill ends look square)
    if x1 - x0 > d:
        c.create_rectangle(x0 + r, y0, x1 - r, y1, fill=color, outline="")
    if y1 - y0 > d:
        c.create_rectangle(x0, y0 + r, x1, y1 - r, fill=color, outline="")
    for (ax, ay) in ((x0, y0), (x1 - d, y0), (x0, y1 - d), (x1 - d, y1 - d)):
        c.create_oval(ax, ay, ax + d, ay + d, fill=color, outline="")


def round_rect(c, x0, y0, x1, y1, r, fill="", outline="", width=1, **_):
    """Rounded rectangle with smooth circular corners (Figma corner radius).

    Tk on macOS snaps polygon points to whole points, which turned traced
    corners into diagonal 'chamfers'. Ovals are drawn as true curves, so the
    shape is built from ovals + rectangles only, on whole-number coordinates:
      outline = solid rounded shape in the outline colour, then the fill shape
      inset by the border width on top -> even border on all four sides."""
    x0, y0, x1, y1 = (int(round(v)) for v in (x0, y0, x1, y1))
    r = int(round(r))
    if outline and outline != fill and fill:
        bw = max(1, int(round(width)))
        _filled_round(c, x0, y0, x1, y1, r, outline)
        _filled_round(c, x0 + bw, y0 + bw, x1 - bw, y1 - bw, max(0, r - bw), fill)
        return
    if fill:
        _filled_round(c, x0, y0, x1, y1, r, fill)
    elif outline:                              # outline with no fill (unused): native arcs + lines
        d = 2 * r
        for (ax, ay, start) in ((x0, y0, 90), (x1 - d, y0, 0), (x0, y1 - d, 180), (x1 - d, y1 - d, 270)):
            c.create_arc(ax, ay, ax + d, ay + d, start=start, extent=90, style="arc", outline=outline, width=width)
        for (a, b, e, f) in ((x0 + r, y0, x1 - r, y0), (x0 + r, y1, x1 - r, y1), (x0, y0 + r, x0, y1 - r), (x1, y0 + r, x1, y1 - r)):
            c.create_line(a, b, e, f, fill=outline, width=width)


def round_top_rect(c, x0, y0, x1, y1, r, **kw):
    """Rectangle with only the top corners rounded (chart bars)."""
    round_rect(c, x0, y0, x1, y1, r, **kw)
    if y1 - y0 > r:
        c.create_rectangle(x0, y1 - min(r, (y1 - y0) / 2), x1, y1, **kw)


STATUS = {
    "OK": (OK_C, "OK"),
    "LOW": (LOW_C, "Low"),
    "EMPTY": (EMPTY_C, "Empty"),
}


FONT_STYLES = {}   # weight -> (family, tk weight), filled by pick_font()


DISPLAY_FAMILY = None   # NATS when installed


def F(size, weight="regular", family="body"):
    """Font in pixels (negative size = exact Figma px).
    weight: "regular", "medium", "semibold" (True also means semibold).
    family: "body" = Inter, "display" = NATS (titles, big numbers, sidebar)."""
    if weight is True:
        weight = "semibold"
    elif weight is False or weight is None:
        weight = "regular"
    fam, w = FONT_STYLES.get((family, weight)) or FONT_STYLES.get(("body", weight)) or \
        (FONT_FAMILY, "bold" if weight == "semibold" else "normal")
    return (fam, -size, w)


NATS_SCALE = 70 / 50.41      # NATS caps are ~1.39x smaller than Montserrat/Inter at the same size


def D(size, weight="semibold"):
    """Heading font = NATS (Figma: titles 26, big numbers 42, 'Bins' + value numbers 25,
    wordmark 24, menu 22, 'Connected' 18). Sizes are the Figma NATS sizes; if NATS is not
    installed the body font is used at the equivalent visual size."""
    if DISPLAY_FAMILY:
        return F(size, weight, "display")
    return F(max(8, round(size / NATS_SCALE)), weight, "body")


def cap_ratio(font):
    """Cap height as a fraction of the font size (NATS has unusually small caps)."""
    fam = str(font[0]) if isinstance(font, tuple) else ""
    return 0.504 if fam.upper().startswith("NATS") else 0.72


def text_cap_centered(c, x, cy, text, font, fill, anchor="w"):
    """Draw text so its capital letters are centred on cy (Figma-style vertical centring).
    Tk centres the whole line box; NATS has a huge line box, so place by baseline instead."""
    m = tkfont.Font(font=font)
    px = abs(int(font[1])) if isinstance(font, tuple) else 14
    baseline = cy + cap_ratio(font) * px / 2
    a = {"w": "sw", "e": "se", "center": "s"}.get(anchor, "sw")
    return c.create_text(x, baseline + m.metrics("descent"), text=text, font=font, fill=fill, anchor=a)


def _weight_faces(root, base, families, prefix):
    """Find real Medium / Semi Bold faces of a font (Tk itself only has normal/bold)."""
    styles = {"regular": (base, "normal"), "medium": (base, "normal"), "semibold": (base, "bold")}
    sample = "Alarmatory 0123456789 FILAMENT_PLA"
    w_reg = tkfont.Font(root=root, family=base, size=-40).measure(sample)
    w_bold = tkfont.Font(root=root, family=base, size=-40, weight="bold").measure(sample)
    for weight, suffixes in (("medium", (" Medium", "-Medium")),
                             ("semibold", (" SemiBold", " Semi Bold", " Semibold", "-SemiBold"))):
        for suf in suffixes:
            n = prefix + suf
            f = tkfont.Font(root=root, family=n, size=-40)
            if not str(f.actual("family")).lower().startswith(prefix.lower()):
                continue
            if w_reg < f.measure(sample) < w_bold:
                styles[weight] = (n, "normal")
                break
    return styles


def pick_font(root):
    global FONT_FAMILY, DISPLAY_FAMILY
    families = set(tkfont.families(root))
    # The OS interface font: San Francisco on macOS (spaced much like Inter),
    # DejaVu Sans / Cantarell etc. on the Pi. Helvetica Neue is set too tight to pass for Inter.
    try:
        system_ui = tkfont.nametofont("TkDefaultFont", root=root).actual("family")
    except Exception:
        system_ui = None
    FONT_FAMILY = None
    for fam in ("Inter", "Inter Variable", "SF Pro Text", "SF Pro"):
        if fam in families:
            FONT_FAMILY = fam
            break
    if FONT_FAMILY is None:
        if system_ui and "helvetica" not in system_ui.lower():
            FONT_FAMILY = system_ui
        else:
            FONT_FAMILY = next((f for f in ("DejaVu Sans", "Helvetica Neue", "Helvetica") if f in families), "Helvetica")
    for fam in ("NATS",):
        if fam in families:
            DISPLAY_FAMILY = fam
            break
    missing = []
    if not FONT_FAMILY.startswith("Inter"):
        missing.append("Inter (https://rsms.me/inter — Pi: sudo apt install fonts-inter)")
    if not DISPLAY_FAMILY:
        missing.append("NATS (https://fonts.google.com/specimen/NATS)")
    if missing:
        print("\n[Alarmatory UI] Fonts used in the Figma design are not installed:\n  - "
              + "\n  - ".join(missing) + "\n  Install them and rerun; using fallbacks for now.\n")
    body = _weight_faces(root, FONT_FAMILY, families, "Inter") if FONT_FAMILY.startswith("Inter") else \
        {"regular": (FONT_FAMILY, "normal"), "medium": (FONT_FAMILY, "normal"), "semibold": (FONT_FAMILY, "bold")}
    # NATS only has a Regular weight (as in Figma)
    disp = {w: (DISPLAY_FAMILY, "normal") for w in ("regular", "medium", "semibold")} if DISPLAY_FAMILY else body
    for w, v in body.items():
        FONT_STYLES[("body", w)] = v
    for w, v in disp.items():
        FONT_STYLES[("display", w)] = v
    print(f"[Alarmatory UI] theme={THEME} fonts: body={FONT_FAMILY} display={DISPLAY_FAMILY or FONT_FAMILY}")
    return FONT_FAMILY


def draw_tracked_text(c, x, y, text, font, fill, tracking=0.0, anchor="w"):
    """Draw text as one string, capitals centred on y (even spacing, Figma centring)."""
    return text_cap_centered(c, x, y, text, font, fill, anchor)


def tracked_width(text, font, tracking=0.0):
    return tkfont.Font(font=font).measure(text) if text else 0


class DText(tk.Canvas):
    """One line of text pieces on a shared baseline, capitals centred in a band of
    `height` px (the Figma line height). Used for the NATS headings so their very tall
    built-in line spacing doesn't push the layout apart.
    parts = [(text, font, colour, gap_before_px), ...]"""
    def __init__(self, parent, parts, height):
        super().__init__(parent, bg=parent.cget("bg"), height=height, width=1, highlightthickness=0, bd=0)
        self.h = height
        self.set(parts)

    def set(self, parts):
        self.parts = list(parts)
        self.delete("all")
        if not self.parts:
            tk.Canvas.configure(self, width=1)
            return
        f0 = self.parts[0][1]
        baseline = self.h / 2 + cap_ratio(f0) * abs(int(f0[1])) / 2
        x = 0
        for text, font, color, gap in self.parts:
            x += gap
            if not text:
                continue
            m = tkfont.Font(font=font)
            self.create_text(x, baseline + m.metrics("descent"), text=text, font=font, fill=color, anchor="sw")
            x += m.measure(text)
        tk.Canvas.configure(self, width=max(1, int(x) + 2))

    def config(self, cnf=None, **kw):
        if "text" in kw and self.parts:              # replace the first piece's text
            t, f, c, g = self.parts[0]
            self.parts[0] = (kw.pop("text"), f, kw.pop("fg", c), g)
            self.set(self.parts)
        if cnf or kw:
            tk.Canvas.configure(self, cnf, **kw)
    configure = config


class TrackedLabel(tk.Canvas):
    """Label with letter spacing, e.g. 'BIN STATUS' (12px Semi Bold, 8%)."""
    def __init__(self, parent, text="", font=None, fg=TEXT, tracking=0.0):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, bd=0)
        self.font, self.fg, self.tracking = font, fg, tracking
        self.set(text)

    def set(self, text):
        self.text = text
        h = tkfont.Font(font=self.font).metrics("linespace")
        tk.Canvas.configure(self, width=max(1, int(tracked_width(text, self.font, self.tracking)) + 2), height=h)
        self.delete("all")
        draw_tracked_text(self, 0, h / 2, text, self.font, self.fg, self.tracking)

    def config(self, cnf=None, **kw):
        if "text" in kw:
            self.set(kw.pop("text"))
        if cnf or kw:
            tk.Canvas.configure(self, cnf, **kw)
    configure = config


def short_interval(seconds):
    sec = int(seconds)
    if sec >= 86400 and sec % 86400 == 0:
        return f"{sec // 86400}d"
    if sec >= 3600 and sec % 3600 == 0:
        return f"{sec // 3600}h"
    if sec >= 60 and sec % 60 == 0:
        return f"{sec // 60}m"
    return f"{sec}s"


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


def short_time(stamp):
    """'2026-12-06 12:36' -> '12:36' when it is today, otherwise unchanged."""
    if not stamp:
        return ""
    s = str(stamp)
    today = datetime.now().strftime("%Y-%m-%d")
    if s.startswith(today):
        return s[len(today):].strip()
    return s


def fmt_value(key, v):
    if key == "measureInterval":
        return short_interval(v)
    if isinstance(v, float):
        return f"{v:.1f}" if v.is_integer() else f"{round(v, 4)}"
    return str(v)


# ---------------------------------------------------------------------------
# Touch helpers
# ---------------------------------------------------------------------------
def make_tappable(widgets, command, on_pressed=None):
    """Call command on a tap (press + release without dragging)."""
    state = {"xy": None}

    def press(e):
        state["xy"] = (e.x_root, e.y_root)
        if on_pressed:
            on_pressed(True)

    def release(e):
        if on_pressed:
            on_pressed(False)
        if state["xy"] is None:
            return
        dx = abs(e.x_root - state["xy"][0])
        dy = abs(e.y_root - state["xy"][1])
        state["xy"] = None
        if dx < TAP_SLOP and dy < TAP_SLOP and command:
            command()

    for w in widgets:
        w.bind("<ButtonPress-1>", press, add="+")
        w.bind("<ButtonRelease-1>", release, add="+")


ICON_PATHS = {
    # lucide icons used in Figma (24-unit box): polyline points
    "check": [(20, 6), (9, 17), (4, 12)],
    "chevronLeft": [(15, 18), (9, 12), (15, 6)],
}


def draw_icon(c, name, cx, cy, size, color):
    pts = ICON_PATHS.get(name)
    if not pts:
        return
    k = size / 24.0
    flat = []
    for (x, y) in pts:
        flat += [cx + (x - 12) * k, cy + (y - 12) * k]
    c.create_line(*flat, fill=color, width=max(1.5, 2 * k), capstyle="round", joinstyle="round")


class FlatButton(tk.Canvas):
    """Rounded touch button drawn on a Canvas (Figma Button / Pill / Nav)."""
    STYLES = {
        # style: (bg, fg, pressed bg, border or None, corner radius; None = fully round)
        # Figma: every button / tab has 5px corners
        "primary": (ACCENT, TEXT_ON_ACCENT, ACCENT_PRESSED, None, 5),
        "tonal": (SOFT_BG, SOFT_TEXT, blend(SOFT_TEXT, SOFT_BG, 0.15), None, 5),     # Button/Tonal (Beta style)
        "secondary": (None, TEXT_CONTROL, BG_RAISED, BORDER, 5),   # Figma Button/Secondary + Button/Icon
        "danger": (blend(EMPTY_C, BG_APP, 0.16), EMPTY_C, blend(EMPTY_C, BG_APP, 0.30), None, 5),
        "pill": (BG_APP, TEXT_2, BG_RAISED, BORDER, 5),          # Figma Pill/Default
        "pill_active": (SOFT_BG, SOFT_TEXT, SOFT_BG, None, 5),   # Figma Pill/Active (Beta style)
        "nav": (BG_APP, TEXT_2, BG_RAISED, None, 8),
        "nav_active": (BG_RAISED, TEXT, BG_RAISED, None, 8),
        "key": (BG_RAISED, TEXT, _T["key/pressed"], None, 5),
        # pop-up keys like the outlined buttons on the main screens: background shows, grey outline
        "key_dim": (None, TEXT_CONTROL, BG_RAISED, BORDER, 5),          # . / ⌫ / Clear
        "popup_secondary": (None, TEXT_CONTROL, BG_RAISED, BORDER, 5),  # Cancel / presets
    }

    ICON_GAP = 8
    # Tk on macOS can only draw whole-point outlines (1 or 2). 2 matches the weight that looked right
    # (Figma shows 1.25px; on screen 1pt read too thin).
    BORDER_WIDTH = {"pill": 1, "secondary": 1, "popup_secondary": 1, "key_dim": 1}   # Figma: 1px outlines
    BUTTON_HEIGHT = 42                                # Figma: all buttons 42px tall
    SIZED_STYLES = {"primary", "secondary", "tonal", "danger", "pill", "pill_active"}

    def __init__(self, parent, text, command=None, style="secondary", font=None,
                 padx=18, pady=12, anchor="center", height=None, width=None, tracking=0.0, icon=None):
        self._parent_bg = parent.cget("bg")
        super().__init__(parent, bg=self._parent_bg, highlightthickness=0, bd=0)
        self.text = text
        self.font = font or F(15, "semibold")
        self._metrics = tkfont.Font(font=self.font)
        self.padx, self.pady, self.anchor = padx, pady, anchor
        self.tracking = tracking
        self.icon = icon                       # "check" / "chevronLeft" / None
        self.icon_size = 18 if text else 20    # Figma: 18px in a labelled button, 20px icon-only
        if height is None and style in self.SIZED_STYLES:
            height = self.BUTTON_HEIGHT
        self._fixed_w, self._fixed_h = width, height
        self.command = command
        self.enabled = True
        self._down = False
        self.style = style
        self._resize()
        self.set_style(style)
        self.bind("<Configure>", lambda e: self.draw(), add="+")
        make_tappable([self], self._fire, self._pressed)

    def _resize(self):
        border = 2 if self.STYLES[self.style][3] else 0
        icon_w = (self.icon_size + (self.ICON_GAP if self.text else 0)) if self.icon else 0
        w = self._fixed_w or round(tracked_width(self.text, self.font, self.tracking)) + 2 * self.padx + border + icon_w
        h = self._fixed_h or self._metrics.metrics("linespace") + 2 * self.pady + border
        tk.Canvas.configure(self, width=w, height=h)

    def config(self, cnf=None, **kw):
        if "text" in kw:
            self.text = kw.pop("text")
            self._resize()
        if cnf or kw:
            tk.Canvas.configure(self, cnf, **kw)
        self.draw()
    configure = config

    def set_style(self, style):
        self.style = style
        if not self._fixed_h:
            self._resize()
        self.draw()

    def set_enabled(self, on):
        self.enabled = on
        self.draw()

    def draw(self):
        bg, fg, pbg, border, radius = self.STYLES[self.style]
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1 or h <= 1:
            w, h = int(self.cget("width")), int(self.cget("height"))
        bg = self._parent_bg if bg is None else bg              # None = no fill, background shows
        fill = pbg if (self._down and self.enabled) else bg
        r = h / 2 if radius is None else radius
        bw = self.BORDER_WIDTH.get(self.style, 1)
        round_rect(self, 0, 0, w, h, r, fill=fill, outline=border or fill, width=bw)   # stroke inside, like Figma
        color = fg if self.enabled else TEXT_MUTED
        if self.icon and not self.text:                         # icon-only square button
            draw_icon(self, self.icon, w / 2, h / 2, self.icon_size, color)
        elif self.icon:                                         # icon + label, centred together
            tw = tracked_width(self.text, self.font, self.tracking)
            x0 = (w - (self.icon_size + self.ICON_GAP + tw)) / 2
            draw_icon(self, self.icon, x0 + self.icon_size / 2, h / 2, self.icon_size, color)
            draw_tracked_text(self, x0 + self.icon_size + self.ICON_GAP, h / 2, self.text, self.font, color,
                              self.tracking, "w")
        elif self.anchor == "w":
            draw_tracked_text(self, self.padx, h / 2, self.text, self.font, color, self.tracking, "w")
        else:
            draw_tracked_text(self, w / 2, h / 2, self.text, self.font, color, self.tracking, "center")

    def _pressed(self, down):
        self._down = down
        self.draw()

    def _fire(self):
        if self.enabled and self.command:
            self.command()


class ValueField(tk.Canvas):
    """Tap-to-edit value box with a pencil, like Field/Value in Figma (radius 8)."""
    def __init__(self, parent, text, command, width=180):
        self._pbg = parent.cget("bg")
        super().__init__(parent, bg=self._pbg, width=width, height=42,
                         highlightthickness=0, bd=0)                  # 42px, same height as the buttons
        self.text = text
        self._down = False
        self.bind("<Configure>", lambda e: self.draw(), add="+")
        make_tappable([self], command, self._pressed)
        self.draw()

    def _pressed(self, down):
        self._down = down
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1 or h <= 1:
            w, h = int(self.cget("width")), int(self.cget("height"))
        round_rect(self, 0, 0, w, h, 5, fill=BG_RAISED if self._down else self._pbg, outline=BORDER,
                   width=1)                                            # Figma Field/Value: 1px
        text_cap_centered(self, 14, h / 2, self.text, D(25, "medium"), TEXT_CONTROL, "w")   # Figma: NATS 25
        self.create_text(w - 14, h / 2, text="✎", font=F(16), fill=TEXT_MUTED, anchor="e")

    def set(self, text):
        self.text = text
        self.draw()


def bind_touch_scroll(canvas, inner_frame, orientation="vertical"):
    """Enables finger drag-scrolling and auto-updates scrollregion on a Tkinter Canvas."""
    def _on_frame_configure(event):
        canvas.configure(scrollregion=canvas.bbox("all"))

    inner_frame.bind("<Configure>", _on_frame_configure, add="+")

    def _local(event):
        return event.x_root - canvas.winfo_rootx(), event.y_root - canvas.winfo_rooty()

    def _on_press(event):
        x, y = _local(event)
        canvas.scan_mark(0 if orientation == "vertical" else x, y if orientation == "vertical" else 0)

    def _on_drag(event):
        x, y = _local(event)
        if orientation == "vertical":
            canvas.scan_dragto(0, y, gain=1)
        else:
            canvas.scan_dragto(x, 0, gain=1)

    for widget in (canvas, inner_frame):
        widget._drag_bound = True
        widget.bind("<ButtonPress-1>", _on_press, add="+")
        widget.bind("<B1-Motion>", _on_drag, add="+")


class ScrollArea(tk.Frame):
    """Canvas scroller with finger-drag (and mouse wheel for testing)."""
    def __init__(self, parent, bg, orient="vertical", height=None):
        super().__init__(parent, bg=bg)
        self.orient = orient
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        if height:
            self.canvas.config(height=height)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        bind_touch_scroll(self.canvas, self.inner, orient)
        self.inner.bind("<Configure>", self._update_region, add="+")
        self.canvas.bind("<Configure>", self._on_canvas)

    def _on_canvas(self, e):
        if self.orient == "vertical":
            self.canvas.itemconfig(self.win, width=e.width)
        self._update_region()

    def _update_region(self, _e=None):
        w = max(self.inner.winfo_reqwidth(), self.canvas.winfo_width())
        h = max(self.inner.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, w, h))
        if self.orient == "horizontal":
            self.canvas.configure(height=self.inner.winfo_reqheight())

    def _bind_drag(self, w):
        if getattr(w, "_drag_bound", False):
            return
        w._drag_bound = True
        w.bind("<ButtonPress-1>", self._press, add="+")
        w.bind("<B1-Motion>", self._drag, add="+")

    def bind_children(self):
        """Call after adding rows so drags that start on a row still scroll."""
        stack = [self.inner]
        while stack:
            w = stack.pop()
            self._bind_drag(w)
            stack.extend(w.winfo_children())

    def _local(self, e):
        return e.x_root - self.canvas.winfo_rootx(), e.y_root - self.canvas.winfo_rooty()

    def _press(self, e):
        x, y = self._local(e)
        if self.orient == "vertical":
            self.canvas.scan_mark(0, y)
        else:
            self.canvas.scan_mark(x, 0)

    def _drag(self, e):
        x, y = self._local(e)
        if self.orient == "vertical":
            self.canvas.scan_dragto(0, y, gain=1)
        else:
            self.canvas.scan_dragto(x, 0, gain=1)

    def wheel(self, step):
        if self.orient == "vertical":
            self.canvas.yview_scroll(step, "units")
        else:
            self.canvas.xview_scroll(step, "units")

    @staticmethod
    def on_wheel(e):
        """Mouse wheel / trackpad scrolling for testing on a computer."""
        if getattr(e, "num", None) in (4, 5):
            step = -1 if e.num == 4 else 1
        else:
            d = getattr(e, "delta", 0)
            step = -int(d / 120) if abs(d) >= 120 else -int(d)
        if not step:
            return
        try:
            w = e.widget.winfo_containing(e.x_root, e.y_root)
        except (tk.TclError, AttributeError):
            return
        while w is not None and not isinstance(w, ScrollArea):
            w = getattr(w, "master", None)
        if w is not None:
            w.wheel(step)

    def clear(self):
        for w in self.inner.winfo_children():
            w.destroy()

    def to_start(self):
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)


class Dot(tk.Canvas):
    """8px status dot that lines up with the middle of the text next to it.
    A plain 8x8 canvas centres on the label's whole box (which includes room
    for descenders), so the dot looked too high; this one is as tall as the
    text line and draws the dot at the centre of the capital letters."""
    def __init__(self, parent, color, font, size=8, height=None):
        f = tkfont.Font(font=font)
        line = f.metrics("linespace") + 2            # + label's 1px top/bottom padding
        px = abs(int(font[1])) if isinstance(font, tuple) else 14
        self._cy = 1 + f.metrics("ascent") - 0.36 * px   # middle of cap height
        if height:                                    # next to a DText: caps are centred in the band
            line, self._cy = height, height / 2
        self._size = size
        super().__init__(parent, width=size, height=line, bg=parent.cget("bg"),
                         highlightthickness=0, bd=0)
        self.set(color)

    def set(self, color):
        self.delete("all")
        r = self._size / 2
        self.create_oval(0, self._cy - r, self._size, self._cy + r, fill=color, outline="")


def divider(parent, color=DIVIDER):
    return tk.Frame(parent, bg=color, height=1)


class RoundCard(tk.Frame):
    """Card with rounded corners (Figma radius 12). Put content in .body."""
    def __init__(self, parent, bg=BG_CARD, radius=12):
        pbg = parent.cget("bg")
        super().__init__(parent, bg=pbg)
        self.fill, self.radius = bg, radius
        self._bgc = tk.Canvas(self, bg=pbg, highlightthickness=0, bd=0)
        self._bgc.place(x=0, y=0, relwidth=1, relheight=1)
        inset = int(radius * 0.3) + 1          # keeps square content inside the curve
        self.inset = inset
        self.body = tk.Frame(self, bg=bg)
        self.body.pack(fill="both", expand=True, padx=inset, pady=inset)
        self.bind("<Configure>", self._draw, add="+")

    def _draw(self, _e=None):
        c = self._bgc
        c.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w > 2 and h > 2:
            round_rect(c, 0, 0, w - 1, h - 1, self.radius, fill=self.fill, outline=self.fill)


def card(parent, radius=12):
    return RoundCard(parent, radius=radius)


def badge(parent, status):
    """Fully rounded status label: dot + text on a 16% tint (Figma Badge/*)."""
    color, text = STATUS.get(status, STATUS["OK"])
    pbg = parent.cget("bg")
    f = F(13, "semibold")
    tw = tkfont.Font(font=f).measure(text)
    w, h = 10 + 8 + 6 + tw + 10, 24
    c = tk.Canvas(parent, width=w, height=h, bg=pbg, highlightthickness=0, bd=0)
    tint = blend(color, pbg, TINT)
    round_rect(c, 0, 0, w - 1, h - 1, h / 2, fill=tint, outline=tint)
    c.create_oval(10, h / 2 - 4, 18, h / 2 + 4, fill=color, outline="")
    c.create_text(24, h / 2, text=text, font=f, fill=color, anchor="w")
    return c


# ---------------------------------------------------------------------------
# Pop-up dialogs (restyled; same behaviour as before)
# ---------------------------------------------------------------------------
class Popup(tk.Frame):
    """Modal panel drawn INSIDE the main window (no separate OS window), so the
    keypad/keyboard simply appears on top — no window animation on macOS and
    nothing for the Pi's window manager to move around."""
    def __init__(self, parent, title, w, h):
        root = parent.winfo_toplevel()
        root.update_idletasks()
        # full-window backdrop blocks taps on the page underneath while open
        self._backdrop = tk.Frame(root, bg=_T["backdrop"])
        self._backdrop.place(x=0, y=0, relwidth=1, relheight=1)
        self._backdrop.lift()
        rw, rh = max(root.winfo_width(), 200), max(root.winfo_height(), 200)
        w, h = min(w, rw - 24), min(h, rh - 24)
        # rounded panel: a canvas draws the card shape, content sits inside it
        shell = tk.Frame(self._backdrop, bg=_T["backdrop"])
        shell.place(relx=0.5, rely=0.5, anchor="center", width=w, height=h)
        bgc = tk.Canvas(shell, bg=_T["backdrop"], highlightthickness=0, bd=0)
        bgc.place(x=0, y=0, relwidth=1, relheight=1)
        round_rect(bgc, 0, 0, w, h, 16, fill=BG_CARD, outline=BORDER)
        super().__init__(shell, bg=BG_CARD)
        self.pack(fill="both", expand=True, padx=6, pady=6)   # inset keeps content inside the curve
        self.popup_title = title

    def destroy(self):
        b = getattr(self, "_backdrop", None)
        if b is not None:
            self._backdrop = None
            b.destroy()               # takes this panel with it
        else:
            tk.Frame.destroy(self)

    def heading(self, text):
        tk.Label(self, text=text, font=F(15, "medium"), bg=BG_CARD, fg=TEXT_2).pack(pady=(8, 4))

    def display_label(self, text, fg=TEXT_CONTROL, anchor="e"):     # slightly dimmer white
        box = DisplayBox(self, text, fg=fg, anchor=anchor)
        box.pack(fill="x", padx=18, pady=6)          # same edges as the keys
        return box

    def action_row(self, ok_text="OK"):
        row = tk.Frame(self, bg=BG_CARD)
        row.pack(fill="x", padx=18, pady=(6, 14))
        even_row(row, [FlatButton(row, "Cancel", self.destroy, "popup_secondary", height=42),
                       FlatButton(row, ok_text, self.confirm, "primary", pady=12)])

    def confirm(self):
        self.destroy()


class DisplayBox(tk.Canvas):
    """Rounded read-out at the top of the keypads; supports .config(text=...)."""
    def __init__(self, parent, text="", fg=TEXT, anchor="e"):
        super().__init__(parent, bg=parent.cget("bg"), height=60, highlightthickness=0, bd=0)
        self.text, self.fg, self.anchor = text, fg, anchor
        self.bind("<Configure>", lambda e: self.draw(), add="+")
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1 or h <= 1:
            w, h = 300, int(self.cget("height"))
        pbg = self.cget("bg")
        round_rect(self, 0, 0, w, h, 5, fill=pbg, outline=BORDER, width=1)   # outlined, like the value boxes
        x = w - 16 if self.anchor == "e" else 16
        text_cap_centered(self, x, h / 2, self.text, F(26, True), self.fg, self.anchor)

    def config(self, cnf=None, **kw):
        if "text" in kw:
            self.text = kw.pop("text")
        if cnf or kw:
            tk.Canvas.configure(self, cnf, **kw)
        self.draw()
    configure = config


def even_row(row, buttons, gap=8):
    """Lay buttons out side by side at exactly equal widths (uniform grid columns)."""
    for i, b in enumerate(buttons):
        row.columnconfigure(i, weight=1, uniform="even")
        b.grid(row=0, column=i, sticky="nsew",
               padx=(0 if i == 0 else gap // 2, 0 if i == len(buttons) - 1 else gap // 2))
    return row


def key_grid(parent, labels, on_key, font_size=20):
    grid = tk.Frame(parent, bg=BG_CARD)
    grid.pack(expand=True, fill="both", padx=14, pady=6)
    for r in range(4):
        grid.rowconfigure(r, weight=1, uniform="krow")      # every key the same height
    for c in range(3):
        grid.columnconfigure(c, weight=1, uniform="kcol")   # every key the same width
    for i, label in enumerate(labels):
        style = "key_dim" if label in ("⌫", "Clear", ".") else "key"
        b = FlatButton(grid, label, lambda l=label: on_key(l), style, font=F(font_size, True), pady=8)
        b.grid(row=i // 3, column=i % 3, sticky="nsew", padx=4, pady=4)
    return grid


class TouchKeypad(Popup):
    """On-screen numeric keypad for decimal values."""
    def __init__(self, parent, field_label, initial_val, on_confirm):
        super().__init__(parent, f"Edit {field_label}", 380, 470)
        self.on_confirm = on_confirm
        self.current_str = fmt_value("", initial_val)
        self.heading(field_label)
        self.display = self.display_label(self.current_str)
        key_grid(self, ["7", "8", "9", "4", "5", "6", "1", "2", "3", ".", "0", "⌫"], self.press_key)
        self.action_row()

    def press_key(self, key):
        if key == "⌫":
            self.current_str = self.current_str[:-1]
        elif key == ".":
            if "." not in self.current_str:
                self.current_str += "."
        elif self.current_str == "0":
            self.current_str = key
        else:
            self.current_str += key
        self.display.config(text=self.current_str or "0")

    def confirm(self):
        try:
            val = float(self.current_str) if self.current_str else 0.0
        except ValueError:
            return
        self.on_confirm(val)
        self.destroy()


class IntervalKeypad(Popup):
    """Whole-seconds keypad with presets for a bin's measurement interval."""
    PRESETS = [("10s", 10), ("1h", 3600), ("12h", 43200), ("24h", 86400)]

    def __init__(self, parent, bin_name, initial_sec, on_confirm):
        super().__init__(parent, f"{bin_name.upper()} measure interval", 420, 520)
        self.on_confirm = on_confirm
        self.current_str = str(int(initial_sec))
        self.heading(f"{bin_name.upper()} · Measure interval (seconds)")
        self.display = self.display_label(self.current_str)
        self.hint = tk.Label(self, text=format_interval_display(int(initial_sec)), font=F(13),
                             bg=BG_CARD, fg=TEXT_MUTED)
        self.hint.pack()
        presets = tk.Frame(self, bg=BG_CARD)
        presets.pack(fill="x", padx=18, pady=(6, 2))
        even_row(presets, [FlatButton(presets, label, lambda s=sec: self.set_preset(s), "popup_secondary",
                                      font=F(14, True), padx=6, pady=9) for label, sec in self.PRESETS])
        key_grid(self, ["7", "8", "9", "4", "5", "6", "1", "2", "3", "Clear", "0", "⌫"], self.press_key, 18)
        self.action_row()

    def set_preset(self, sec):
        self.set_value(str(sec))

    def set_value(self, s):
        self.current_str = s
        self.display.config(text=s or "0")
        try:
            self.hint.config(text=format_interval_display(int(s)) if s else "")
        except ValueError:
            pass

    def press_key(self, key):
        if key == "⌫":
            s = self.current_str[:-1]
        elif key == "Clear":
            s = ""
        elif self.current_str == "0":
            s = key
        else:
            s = self.current_str + key
        self.set_value(s)

    def confirm(self):
        try:
            val = int(self.current_str) if self.current_str else 10
        except ValueError:
            return
        self.on_confirm(max(1, val))
        self.destroy()


class TouchKeyboard(Popup):
    """On-screen keyboard for naming a new bin."""
    def __init__(self, parent, title_text, existing_names, on_confirm):
        super().__init__(parent, title_text, 760, 440)
        self.existing_names = set(existing_names)
        self.on_confirm = on_confirm
        self.current_str = ""
        self.heading(title_text)
        self.display = self.display_label("", anchor="w")
        self.error_label = tk.Label(self, text="", font=F(13, True), bg=BG_CARD, fg=EMPTY_C)
        self.error_label.pack()
        rows = [list("1234567890"), list("qwertyuiop"), list("asdfghjkl_"), list("zxcvbnm-") + ["⌫"]]
        keys = tk.Frame(self, bg=BG_CARD)
        keys.pack(expand=True, fill="both", padx=16, pady=6)
        for r in range(len(rows)):
            keys.rowconfigure(r, weight=1, uniform="kbrow")
        for c in range(10):
            keys.columnconfigure(c, weight=1, uniform="kbcol")   # all keys the same width
        for r, row_keys in enumerate(rows):
            for c, k in enumerate(row_keys):
                FlatButton(keys, k, lambda k=k: self.press_key(k), "key_dim" if k == "⌫" else "key",
                           font=F(17, True), padx=4, pady=6).grid(row=r, column=c, sticky="nsew", padx=2, pady=2)
        self.action_row("Add bin")

    def press_key(self, key):
        self.error_label.config(text="")
        if key == "⌫":
            self.current_str = self.current_str[:-1]
        elif len(self.current_str) < 20:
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


class ConfirmDialog(Popup):
    def __init__(self, parent, message, confirm_text, on_yes, confirm_style="tonal"):
        super().__init__(parent, "Confirm", 440, 220)
        self.on_yes = on_yes
        tk.Label(self, text=message, font=F(17, True), bg=BG_CARD, fg=TEXT,
                 wraplength=380, justify="center").pack(expand=True, padx=20, pady=20)
        row = tk.Frame(self, bg=BG_CARD)
        row.pack(fill="x", padx=18, pady=(0, 14))
        even_row(row, [FlatButton(row, "Cancel", self.destroy, "popup_secondary", height=42),
                       FlatButton(row, confirm_text, self.confirm, confirm_style, pady=12)])

    def confirm(self):
        self.on_yes()
        self.destroy()


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
class Page(tk.Frame):
    def __init__(self, parent, app, title):
        super().__init__(parent, bg=BG_APP)
        self.app = app
        self.header = tk.Frame(self, bg=BG_APP, height=48)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        self.left_actions = tk.Frame(self.header, bg=BG_APP)
        self.left_actions.pack(side="left")
        self.title_lbl = DText(self.header, [(title, D(26), TEXT, 0)], 48)      # Figma: NATS 26
        self.title_lbl.pack(side="left")
        self.actions = tk.Frame(self.header, bg=BG_APP)
        self.actions.pack(side="right")
        self.body = tk.Frame(self, bg=BG_APP)
        self.body.pack(fill="both", expand=True, pady=(14, 0))

    def on_show(self):
        pass


class BinRow(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=BG_CARD)
        inner = tk.Frame(self, bg=BG_CARD)
        inner.pack(fill="x", padx=16, pady=12)        # Figma 12/20 (card inset adds 4)
        inner.columnconfigure(0, weight=1)
        inner.columnconfigure(2, minsize=96)
        text = tk.Frame(inner, bg=BG_CARD)
        text.grid(row=0, column=0, sticky="w")
        self.name = tk.Label(text, font=F(16, "medium"), bg=BG_CARD, fg=TEXT, anchor="w", bd=0)
        self.name.pack(anchor="w")
        self.sub = tk.Label(text, font=F(13), bg=BG_CARD, fg=TEXT_2, anchor="w", bd=0)
        self.sub.pack(anchor="w", pady=(2, 0))
        lvl = tk.Frame(inner, bg=BG_CARD)
        lvl.grid(row=0, column=1, padx=(14, 14))
        self.level_txt = tk.Label(lvl, font=F(12, "medium"), bg=BG_CARD, fg=TEXT_MUTED, anchor="e", bd=0)
        self.level_txt.pack(anchor="e", pady=(0, 6))          # Figma: "% left" above the bar
        self.level = tk.Canvas(lvl, width=110, height=6, bg=BG_CARD, highlightthickness=0)
        self.level.pack()
        right = tk.Frame(inner, bg=BG_CARD, width=96, height=54)
        right.grid(row=0, column=2, sticky="nse")
        right.pack_propagate(False)              # fixed width -> bars line up in every row
        self.weight = tk.Label(right, font=F(17, "semibold"), bg=BG_CARD, fg=TEXT, anchor="e", bd=0)
        self.weight.pack(anchor="e")
        self.badge_holder = tk.Frame(right, bg=BG_CARD)
        self.badge_holder.pack(anchor="e", pady=(4, 0))
        self.badge = None
        self._status = None
        divider(self).pack(fill="x", side="bottom")

    def update(self, name, info, item):
        status = str(info.get("status", "OK")).upper()
        if status not in STATUS:
            status = "OK"
        weight = float(info.get("weight", 0.0) or 0.0)
        interval = info.get("measureInterval", getattr(item, "measureInterval", 10) if item else 10)
        alert = short_time(info.get("lastAlertTime"))
        self.name.config(text=name.upper())
        if status == "EMPTY" and alert:
            sub = f"Every {short_interval(interval)} · alert since {alert}"
        elif status == "LOW" and alert:
            sub = f"Every {short_interval(interval)} · warning since {alert}"
        else:
            sub = f"Polls every {short_interval(interval)}"
        self.sub.config(text=sub)
        self.weight.config(text=f"{weight:.2f} kg")
        full = getattr(item, "weightFull", 0.0) if item else 0.0
        color = STATUS[status][0]
        self.level.delete("all")
        round_rect(self.level, 0, 0, 110, 6, 3, fill=BG_RAISED, outline=BG_RAISED)
        if full and full > 0:
            pct = max(0.0, min(1.0, weight / full))
            self.level_txt.config(text=f"{round(pct * 100)}% left")
            if pct > 0:
                round_rect(self.level, 0, 0, max(6, 110 * pct), 6, 3, fill=color, outline=color)
        else:
            self.level_txt.config(text="— left")
        if status != self._status:
            if self.badge:
                self.badge.destroy()
            self.badge = badge(self.badge_holder, status)
            self.badge.pack()
            self._status = status


class DashboardPage(Page):
    def __init__(self, parent, app):
        super().__init__(parent, app, "Dashboard")
        # Summary card
        summary = card(self.body)
        summary.pack(fill="x")
        s_in = tk.Frame(summary.body, bg=BG_CARD)
        s_in.pack(fill="x", padx=18, pady=14)          # Figma 18/22 minus card inset
        left = tk.Frame(s_in, bg=BG_CARD)
        left.pack(side="left", fill="x", expand=True)
        TrackedLabel(left, "BIN STATUS", F(12, "semibold"), TEXT_2, tracking=12 * 0.08).pack(anchor="w")
        self.big = DText(left, [("No data yet", D(42), TEXT, 0)], 37)        # Figma: NATS 42, line 37
        self.big.pack(anchor="w", pady=(6, 6))
        self.updated = tk.Label(left, text="Waiting for main.py…", font=F(13), bg=BG_CARD, fg=TEXT_2, bd=0)
        self.updated.pack(anchor="w")
        right = tk.Frame(s_in, bg=BG_CARD, width=250)
        right.pack(side="right", padx=(24, 0))
        self.bar = tk.Canvas(right, width=250, height=8, bg=BG_CARD, highlightthickness=0)
        self.bar.pack(anchor="w")
        self.legend = {}
        for key in ("OK", "LOW", "EMPTY"):
            color, label = STATUS[key]
            row = tk.Frame(right, bg=BG_CARD, width=250)
            row.pack(fill="x", pady=(10, 0))
            Dot(row, color, F(14, "medium")).pack(side="left", padx=(0, 8))
            tk.Label(row, text=label, font=F(14, "medium"), bg=BG_CARD, fg=TEXT, bd=0).pack(side="left")
            cnt = tk.Label(row, text="0 bins", font=F(14, "medium"), bg=BG_CARD, fg=TEXT_2, bd=0)
            cnt.pack(side="right")
            self.legend[key] = cnt

        # Bins card
        bins = card(self.body)
        bins.pack(fill="both", expand=True, pady=(14, 0))
        head = tk.Frame(bins.body, bg=BG_CARD)
        head.pack(fill="x", padx=16, pady=(10, 12))
        DText(head, [("Bins", D(25), TEXT, 0)], 22).pack(side="left")      # Figma: NATS 25, line 22
        self.count_lbl = tk.Label(head, text=f"0 of {MAX_BINS}", font=F(14, "medium"), bg=BG_CARD, fg=TEXT_MUTED, bd=0)
        self.count_lbl.pack(side="left", padx=(10, 0))
        tk.Label(head, text="Drag to scroll", font=F(13), bg=BG_CARD, fg=TEXT_MUTED).pack(side="right")
        divider(bins.body).pack(fill="x")
        self.list = ScrollArea(bins.body, BG_CARD)
        self.list.pack(fill="both", expand=True)
        self.rows = {}
        self.empty_lbl = tk.Label(self.list.inner, text="Waiting for bin data from main.py…",
                                  font=F(15), bg=BG_CARD, fg=TEXT_2)
        self.empty_lbl.pack(pady=24)
        self.draw_bar({})

    def draw_bar(self, counts):
        c = self.bar
        c.delete("all")
        total = sum(counts.values())
        if not total:
            round_rect(c, 0, 0, 250, 8, 4, fill=BG_RAISED, outline=BG_RAISED)
            return
        x = 0.0
        parts = [(k, counts.get(k, 0)) for k in ("OK", "LOW", "EMPTY") if counts.get(k, 0)]
        gap = 3
        usable = 250 - gap * (len(parts) - 1)
        for i, (k, n) in enumerate(parts):
            w = usable * n / total
            col = STATUS[k][0]
            round_rect(c, x, 0, x + w, 8, 4, fill=col, outline=col)
            if i > 0:                       # square the inner joins
                c.create_rectangle(x, 0, x + min(4, w / 2), 8, fill=col, outline="")
            if i < len(parts) - 1:
                c.create_rectangle(x + w - min(4, w / 2), 0, x + w, 8, fill=col, outline="")
            x += w + gap

    def refresh(self):
        data = self.app.latest
        names = sorted(data.keys())
        counts = {"OK": 0, "LOW": 0, "EMPTY": 0}
        for n in names:
            st = str(data[n].get("status", "OK")).upper()
            counts[st if st in counts else "OK"] += 1
        total = len(names)
        attention = counts["LOW"] + counts["EMPTY"]
        suffix = F(17, "medium")                     # Figma: Inter Medium 17, 10px after the number
        if not total:
            self.big.set([("No data yet", D(42), TEXT, 0)])
        elif attention:
            word, col = ("empty", EMPTY_C) if counts["EMPTY"] else ("low", LOW_C)
            self.big.set([(f"{attention} of {total} bins", D(42), TEXT, 0), (word, suffix, col, 10)])
        else:
            self.big.set([(f"All {total} bins", D(42), TEXT, 0), ("OK", suffix, OK_C, 10)])
        if self.app.last_update:
            self.updated.config(text=f"Last update {self.app.last_update:%H:%M}")
        for k, lbl in self.legend.items():
            lbl.config(text=f"{counts[k]} bin" + ("" if counts[k] == 1 else "s"))
        self.draw_bar(counts)
        self.count_lbl.config(text=f"{total} of {MAX_BINS}")

        if total:
            self.empty_lbl.pack_forget()
        if list(self.rows.keys()) != names:
            for r in self.rows.values():
                r.destroy()
            self.rows = {}
            for n in names:
                row = BinRow(self.list.inner)
                row.pack(fill="x")
                self.rows[n] = row
        for n in names:
            self.rows[n].update(n, data[n], consumables.get(n))
        self.list.bind_children()


class VolumeOverlay(Page):
    MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    def __init__(self, parent, app):
        super().__init__(parent, app, "Volume used")
        FlatButton(self.actions, "Reset history", self.confirm_reset, "tonal").pack(side="right")
        self.current_year = datetime.now().year
        self.selected_tab = None
        self.bin_names = []
        self.tabs = ScrollArea(self.body, BG_APP, orient="horizontal")
        self.tabs.pack(fill="x")
        self.tab_canvas, self.tab_frame = self.tabs.canvas, self.tabs.inner
        self.tab_buttons = {}
        self._tab_names = None

        chart_card = card(self.body)
        chart_card.pack(fill="both", expand=True, pady=(14, 0))
        top = tk.Frame(chart_card.body, bg=BG_CARD)
        top.pack(fill="x", padx=16, pady=(14, 10))     # Figma padding 18/20, spacing 10
        tl = tk.Frame(top, bg=BG_CARD)
        tl.pack(side="left")
        self.overline = TrackedLabel(tl, "", F(12, "semibold"), TEXT_2, tracking=12 * 0.08)
        self.overline.pack(anchor="w")
        self.big = DText(tl, [("0.00 kg", D(42), TEXT, 0), ("used this year", F(15, "medium"), TEXT_2, 6)], 37)
        self.big.pack(anchor="w", pady=(4, 0))                                 # Figma: NATS 42 + Inter 15, gap 6
        self.stats = []
        for _ in range(2):
            f = tk.Frame(top, bg=BG_CARD)
            l1 = tk.Label(f, font=F(13), bg=BG_CARD, fg=TEXT_MUTED, bd=0)
            l1.pack(anchor="e")
            l2 = tk.Label(f, font=F(17, "semibold"), bg=BG_CARD, fg=TEXT, bd=0)
            l2.pack(anchor="e", pady=(2, 0))
            self.stats.append((f, l1, l2))
        for f, _, _ in reversed(self.stats):
            f.pack(side="right", padx=(24, 0), anchor="s")
        self.stat_left, self.stat_right = self.big, self.stats[0][2]
        self.graph_canvas = tk.Canvas(chart_card.body, bg=BG_CARD, highlightthickness=0)
        self.graph_canvas.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        self.graph_canvas.bind("<Configure>", lambda e: self.draw_graph())

    def on_show(self):
        load_consumables()
        self.bin_names = sorted(consumables.keys())
        if self.selected_tab not in self.bin_names + ["ALL"]:
            self.selected_tab = self.bin_names[0] if self.bin_names else "ALL"
        if self.bin_names != self._tab_names:
            self.build_tabs()
        self.select_tab(self.selected_tab)

    def build_tabs(self):
        names = self.bin_names
        self._tab_names = list(names)
        self.tabs.clear()
        self.tab_buttons = {}
        for n in names + ["ALL"]:
            b = FlatButton(self.tabs.inner, "ALL BINS" if n == "ALL" else n.upper(),
                           lambda n=n: self.select_tab(n), "pill", font=F(14, "semibold"), tracking=14 * 0.04)
            b.pack(side="left", padx=(0, 8))
            self.tab_buttons[n] = b
        self.tabs.bind_children()
        self.tabs.to_start()

    def select_tab(self, name):
        self.selected_tab = name
        for n, b in self.tab_buttons.items():
            b.set_style("pill_active" if n == name else "pill")
        self.draw_graph()

    def confirm_reset(self):
        ConfirmDialog(self, "Clear all recorded yearly usage history?", "Reset", self.reset_history)

    def reset_history(self):
        try:
            if os.path.exists(USAGE_FILE):
                with open(USAGE_FILE, "w") as f:
                    json.dump({}, f)
        except Exception as e:
            print(f"Error resetting usage file: {e}")
        self.draw_graph()

    def draw_graph(self):
        if self.selected_tab is None:
            return
        load_consumables()
        names = sorted(consumables.keys())
        year = self.current_year
        if self.selected_tab == "ALL":
            labels = [n.upper() for n in names]
            values = [sum(get_yearly_monthly_totals(n, year)) for n in names]
            self.overline.config(text=f"{year} - ALL BINS")
            lifetime = sum(i.weightUsed for i in consumables.values())
            stats = [("Combined lifetime", f"{lifetime:.2f} kg"), ("Bins", f"{len(names)}")]
        else:
            labels = self.MONTHS
            values = get_yearly_monthly_totals(self.selected_tab, year)
            item = consumables.get(self.selected_tab)
            self.overline.config(text=f"{year} - {self.selected_tab.upper()}")
            stats = [("Lifetime", f"{(item.weightUsed if item else 0):.2f} kg"),
                     ("Full bin", f"{(item.weightFull if item else 0):.1f} kg")]
        self.big.set([(f"{sum(values):.2f} kg", D(42), TEXT, 0), ("used this year", F(15, "medium"), TEXT_2, 6)])
        for (f, l1, l2), (a, b) in zip(self.stats, stats):
            l1.config(text=a)
            l2.config(text=b)

        c = self.graph_canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 80 or h < 80:
            return
        pad_l, pad_r, pad_t, pad_b = 44, 0, 18, 28        # Figma chart frame
        pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
        y_max = max((max(values) if values else 0) * 1.2, 1.0)
        for i in range(5):
            y = pad_t + ph - ph * i / 4
            kw = {"dash": (4, 4)} if i else {}
            c.create_line(pad_l, y, pad_l + pw, y, fill=BORDER, **kw)    # Figma: grid = border/subtle
            c.create_text(0, y, text=f"{y_max * i / 4:.1f} kg", fill=TEXT_MUTED, font=F(11), anchor="w")
        if not labels:
            c.create_text(pad_l + pw / 2, pad_t + ph / 2, text="No bins yet", fill=TEXT_2, font=F(15))
            return
        slot = pw / len(labels)
        bw = min(slot * 0.56, 36)
        month = datetime.now().month
        for i, (lbl, v) in enumerate(zip(labels, values)):
            cx = pad_l + (i + 0.5) * slot
            current = self.selected_tab != "ALL" and i + 1 == month
            color = ACCENT if current else CHART
            bh = ph * v / y_max
            y1 = pad_t + ph
            if v > 0:
                round_top_rect(c, cx - bw / 2, y1 - max(bh, 2), cx + bw / 2, y1, 5, fill=color, outline=color)
                c.create_text(cx, y1 - max(bh, 2) - 10.5, text=f"{v:.2f}", font=F(11, "semibold"),
                              fill=ACCENT if current else TEXT_2)
            c.create_text(cx, y1 + 15.5, text=lbl, font=F(12, "semibold" if current else "medium"),
                          fill=TEXT if current else TEXT_MUTED)


class SettingRow(tk.Frame):
    def __init__(self, parent, label, help_text, value, command, pady=14):   # Figma Calibration rows: 14px
        super().__init__(parent, bg=BG_CARD)
        inner = tk.Frame(self, bg=BG_CARD)
        inner.pack(fill="x", padx=16, pady=pady)
        self.inner = inner
        text = tk.Frame(inner, bg=BG_CARD)
        text.pack(side="left", fill="x", expand=True)
        self.label = tk.Label(text, text=label, font=F(16, "semibold"), bg=BG_CARD, fg=TEXT, anchor="w", bd=0)
        self.label.pack(anchor="w")
        tk.Label(text, text=help_text, font=F(13), bg=BG_CARD, fg=TEXT_2, anchor="w", bd=0).pack(anchor="w", pady=(2, 0))
        self.field = ValueField(inner, value, command)
        self.field.pack(side="right")
        divider(self).pack(fill="x", side="bottom")


class CalibrationOverlay(Page):
    FIELDS = [
        ("weightUsed", "Weight used", "Total logged for this bin (kg)"),
        ("weightFull", "Full bin weight", "Weight of a completely full bin (kg)"),
        ("alertThreshold", "Alert threshold", "Empty alert below this fraction (0–1)"),
        ("warningThreshold", "Warning threshold", "Low warning below this fraction (0–1)"),
        ("measureInterval", "Measure interval", "How often the ESP32 weighs this bin"),
    ]

    def __init__(self, parent, app):
        super().__init__(parent, app, "Calibration")
        self.add_btn = FlatButton(self.actions, "Add bin", self.open_add_bin, "primary")
        self.add_btn.pack(side="right")
        FlatButton(self.actions, "Settings", self.open_technical_menu, "secondary").pack(side="right", padx=(0, 10))
        self.selected_name = None

        tabs_row = tk.Frame(self.body, bg=BG_APP)                # hugs the tabs, same spacing as Volume used
        tabs_row.pack(fill="x")
        self.delete_btn = FlatButton(tabs_row, "Delete bin", self.confirm_delete_bin, "tonal")
        self.delete_btn.pack(side="right", padx=(8, 0))
        self.tare_btn = FlatButton(tabs_row, "Tare bin", self.confirm_tare_bin, "secondary")
        self.tare_btn.pack(side="right", padx=(10, 0))
        self.tabs = ScrollArea(tabs_row, BG_APP, orient="horizontal")
        self.tabs.pack(side="left", fill="x", expand=True)
        self.tab_buttons = {}

        bar = tk.Frame(self.body, bg=BG_APP)
        bar.pack(fill="x", side="bottom", pady=(14, 0))
        # status dot (shown only after Save/Tare) + text, same style as the sidebar "Connected"
        self.status_dot = Dot(bar, OK_C, F(13, "medium"))
        self.status_lbl = tk.Label(bar, text="Changes apply when you save", font=F(13),
                                   bg=BG_APP, fg=TEXT_MUTED)
        self.status_lbl.pack(side="left")
        self._status_reset = None
        FlatButton(bar, "Save & apply", self.save_and_close, "primary").pack(side="right")
        FlatButton(bar, "Discard", self.discard, "secondary").pack(side="right", padx=(0, 10))

        settings = card(self.body)
        settings.pack(fill="both", expand=True, pady=(14, 0))
        self.rows_area = ScrollArea(settings.body, BG_CARD)
        self.rows_area.pack(fill="both", expand=True)
        self.rows = {}
        for key, label, help_text in self.FIELDS:
            r = SettingRow(self.rows_area.inner, label, help_text, "–",
                           lambda k=key, l=label: self.open_keypad(k, l))
            if key == "weightFull":
                self.use_current_btn = FlatButton(
                    r.inner, "Use current", self.set_full_to_current, "secondary", padx=12
                )
                self.use_current_btn.pack(side="right", padx=(0, 8))
            r.pack(fill="x")
            self.rows[key] = r
        self.rows_area.bind_children()
        self.field_defs = [(k, l) for k, l, _ in self.FIELDS]
        self.value_buttons = {k: r.field for k, r in self.rows.items()}
        self.fields_frame = self.rows_area.inner
        self.tab_canvas, self.tab_frame = self.tabs.canvas, self.tabs.inner
        self.tech_overlay = None

    @property
    def mqtt_client(self):
        return self.app.client

    def on_close(self):
        self.app.navigate("dashboard")

    def open_technical_menu(self):
        self.app.navigate("technical")

    def close_technical_menu(self):
        self.app.navigate("calibration")

    @property
    def buffer(self):
        return self.app.cal_buffer

    def on_show(self):
        if self.selected_name not in self.buffer:
            names = sorted(self.buffer.keys())
            self.selected_name = names[0] if names else None
        self.rebuild_tabs()
        self.select_consumable(self.selected_name)

    def rebuild_tabs(self):
        self.tabs.clear()
        self.tab_buttons = {}
        for n in sorted(self.buffer.keys()):
            b = FlatButton(self.tabs.inner, n.upper(), lambda n=n: self.select_consumable(n), "pill",
                           font=F(14, "semibold"), tracking=14 * 0.04)
            b.pack(side="left", padx=(0, 8))
            self.tab_buttons[n] = b
        self.tabs.bind_children()
        full = len(self.buffer) >= MAX_BINS
        self.add_btn.config(text=f"Max ({MAX_BINS})" if full else f"Add bin ({len(self.buffer)}/{MAX_BINS})")
        self.add_btn.set_enabled(not full)

    def select_consumable(self, name):
        self.selected_name = name
        for n, b in self.tab_buttons.items():
            b.set_style("pill_active" if n == name else "pill")
        self.tare_btn.set_enabled(bool(name))
        self.delete_btn.set_enabled(len(self.buffer) > 1)
        self.refresh_values()

    def refresh_values(self):
        cur = self.buffer.get(self.selected_name)
        for key, row in self.rows.items():
            row.field.set(fmt_value(key, cur[key]) if cur else "–")

    def set_full_to_current(self):
        if not self.selected_name or self.selected_name not in self.buffer:
            return
        info = self.app.latest.get(self.selected_name)
        if not info or info.get("weight") is None:
            self.show_status_dot(LOW_C)
            self.status_lbl.config(
                text=f"No live weight received yet for {self.selected_name.upper()}",
                fg=TEXT,
                font=F(13, "medium"),
            )
            if self._status_reset:
                self.after_cancel(self._status_reset)
            self._status_reset = self.after(4000, self.reset_status)
            return
        current_weight = round(float(info["weight"]), 2)
        self.update_val("weightFull", current_weight)

    def open_keypad(self, key, label):
        if not self.selected_name:
            return
        cur = self.buffer[self.selected_name][key]
        if key == "measureInterval":
            IntervalKeypad(self, self.selected_name, cur, lambda v: self.update_val(key, v))
        else:
            TouchKeypad(self, f"{self.selected_name.upper()} · {label}", cur, lambda v: self.update_val(key, v))

    def update_val(self, key, v):
        self.buffer[self.selected_name][key] = v
        self.mark_dirty()
        self.refresh_values()

    def mark_dirty(self):
        self.status_dot.pack_forget()
        self.status_lbl.config(text="Unsaved changes", fg=LOW_C, font=F(13))

    def open_add_bin(self):
        if len(self.buffer) >= MAX_BINS:
            return
        TouchKeyboard(self, "New bin name (match Arduino consumableName)", self.buffer.keys(), self.create_new_bin)

    def create_new_bin(self, name):
        self.buffer[name] = {
            "weightUsed": 0.0,
            "weightFull": 6.0,
            "alertThreshold": 0.2,
            "warningThreshold": 0.3,
            "calibrationFactor": 26999.0,
            "measureInterval": 10,
        }
        self.mark_dirty()
        self.rebuild_tabs()
        self.select_consumable(name)

    def confirm_tare_bin(self):
        if not self.selected_name:
            return
        target = self.selected_name
        ConfirmDialog(
            self,
            f"Tare '{target.upper()}' to 0.00 kg? Make sure the bin is empty first.",
            "Tare",
            lambda: self.tare_bin(target),
            confirm_style="primary",
        )

    def tare_bin(self, name):
        ok = self.app.tare_bin(name)
        if ok:
            self.show_status_dot(OK_C)
            self.status_lbl.config(text=f"Tare sent to {name.upper()}", fg=TEXT, font=F(13, "medium"))
        else:
            self.show_status_dot(EMPTY_C)
            self.status_lbl.config(text="Tare failed (broker offline)", fg=TEXT, font=F(13, "medium"))
        if self._status_reset:
            self.after_cancel(self._status_reset)
        self._status_reset = self.after(4000, self.reset_status)

    def confirm_delete_bin(self):
        if len(self.buffer) <= 1 or not self.selected_name:
            return
        ConfirmDialog(self, f"Delete '{self.selected_name.upper()}' from the system?", "Delete", self.delete_selected_bin)

    def delete_selected_bin(self):
        if len(self.buffer) <= 1:
            return
        del self.buffer[self.selected_name]
        self.selected_name = sorted(self.buffer.keys())[0]
        self.mark_dirty()
        self.rebuild_tabs()
        self.select_consumable(self.selected_name)

    def discard(self):
        self.app.reload_cal_buffer()
        self.status_dot.pack_forget()
        self.status_lbl.config(text="Changes discarded", fg=TEXT_MUTED, font=F(13))
        self.on_show()

    def show_status_dot(self, color):
        self.status_dot.set(color)
        self.status_lbl.pack_forget()
        self.status_dot.pack(side="left", padx=(0, 8))
        self.status_lbl.pack(side="left")

    def reset_status(self):
        self._status_reset = None
        self.status_dot.pack_forget()
        self.status_lbl.config(text="Changes apply when you save", fg=TEXT_MUTED, font=F(13))

    def save_and_close(self):
        ok = self.app.save_calibration()
        if ok:
            self.show_status_dot(OK_C)
            self.status_lbl.config(text="Saved", fg=TEXT, font=F(13, "medium"))
        else:
            self.show_status_dot(EMPTY_C)
            self.status_lbl.config(text="Save failed", fg=TEXT, font=F(13, "medium"))
        if self._status_reset:
            self.after_cancel(self._status_reset)
        self._status_reset = self.after(4000, self.reset_status)


class TechnicalCalibrationOverlay(Page):
    def __init__(self, parent, app):
        super().__init__(parent, app, "Settings - Load cell calibration")
        FlatButton(self.left_actions, "", self.on_back, "secondary", icon="chevronLeft",
                   width=42, height=42).pack(side="left", padx=(0, 10))          # Figma Button/Icon 42x42
        FlatButton(self.actions, "Done", self.on_back, "primary", icon="check").pack(side="right")
        tk.Label(self.body, text="Tap a value to edit, or tare an empty bin", font=F(14), bg=BG_APP, fg=TEXT_2,
                 bd=0, padx=0).pack(anchor="w")                                   # plain text, no box
        list_card = card(self.body)
        list_card.pack(fill="both", expand=True, pady=(14, 0))
        self.list = ScrollArea(list_card.body, BG_CARD)
        self.list.pack(fill="both", expand=True)
        self.rows = {}
        self.factor_buttons = {}
        self.canvas, self.list_frame = self.list.canvas, self.list.inner
        self.canvas_window = self.list.win

    @property
    def buffer(self):
        return self.app.cal_buffer

    def on_back(self):
        self.app.navigate("calibration")

    def on_show(self):
        self.list.clear()
        self.rows = {}
        buf = self.buffer
        for n in sorted(buf.keys()):
            r = SettingRow(self.list.inner, n.upper(), "calibration_factor",
                           fmt_value("", buf[n]["calibrationFactor"]), lambda n=n: self.open_keypad(n), pady=10)
            FlatButton(r.inner, "Tare", lambda n=n: self.confirm_tare(n), "secondary",
                       padx=14).pack(side="right", padx=(0, 10))
            r.pack(fill="x")
            self.rows[n] = r
        self.factor_buttons = {n: r.field for n, r in self.rows.items()}
        self.list.bind_children()
        self.list.to_start()

    def confirm_tare(self, name):
        ConfirmDialog(
            self,
            f"Tare '{name.upper()}' to 0.00 kg? Make sure the bin is empty first.",
            "Tare",
            lambda: self.app.tare_bin(name),
            confirm_style="primary",
        )

    def open_keypad(self, name):
        cur = self.buffer[name]["calibrationFactor"]
        TouchKeypad(self, f"{name.upper()} · Calibration factor", cur, lambda v: self.update_factor(name, v))

    def update_factor(self, name, v):
        self.buffer[name]["calibrationFactor"] = v
        self.factor_buttons[name].set(fmt_value("", v))
        self.app.pages["calibration"].mark_dirty()


# ---------------------------------------------------------------------------
# App shell
# ---------------------------------------------------------------------------
class AlarmatoryTouchscreenApp:
    NAV = [("dashboard", "Dashboard"), ("volume", "Volume used"), ("calibration", "Calibration")]

    def __init__(self, root):
        self.root = root
        self.root.title("Alarmatory Dashboard")
        if not os.environ.get("ALARMATORY_WINDOWED"):
            self.root.attributes("-fullscreen", True)
        self.root.configure(bg=BG_APP)
        self.root.bind("<Escape>", lambda event: self.root.attributes("-fullscreen", False))
        pick_font(root)

        self.latest = {}
        self.last_update = None
        self.connected = False
        self.client = None
        load_consumables()
        self.cal_buffer = {}
        self.reload_cal_buffer()

        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)
        self.build_sidebar()

        main = tk.Frame(root, bg=BG_APP)
        main.grid(row=0, column=1, sticky="nsew", padx=20, pady=(16, 20))
        main.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)
        self.pages = {
            "dashboard": DashboardPage(main, self),
            "volume": VolumeOverlay(main, self),
            "calibration": CalibrationOverlay(main, self),
            "technical": TechnicalCalibrationOverlay(main, self),
        }
        # Original attribute names, kept so existing code/notes still match
        dash = self.pages["dashboard"]
        self.waiting_label = dash.empty_lbl
        self.header_col3 = dash.big
        self.status_container = dash.list.inner
        self.col3_canvas = dash.list.canvas
        self.col3_canvas_win = dash.list.win
        self.panel_col3 = dash
        self.btn_col1 = self.nav_buttons["volume"]        # was the "Volume Used" big button
        self.btn_col2 = self.nav_buttons["calibration"]   # was the "Calibration Menu" big button
        self.vol_overlay = None   # set while the Volume page is showing
        self.cal_overlay = None   # set while Calibration/Technical is showing
        for p in self.pages.values():
            p.grid(row=0, column=0, sticky="nsew")
        self.current = None
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.bind_all(seq, ScrollArea.on_wheel)
        self.navigate("dashboard")
        self.setup_mqtt()

    # ----- sidebar -----
    def build_sidebar(self):
        sb = tk.Frame(self.root, bg=BG_APP, width=196)
        sb.grid(row=0, column=0, sticky="ns")
        sb.pack_propagate(False)
        tk.Frame(self.root, bg=DIVIDER, width=1).grid(row=0, column=0, sticky="nse")

        # Wordmark row = same 48px band as the page header (top 16), so "Alarmatory"
        # and the page title share a centre line; left edge matches the menu labels (24px).
        # Bottom gap 14 puts the first menu item level with the first card (y 78).
        logo = tk.Frame(sb, bg=BG_APP, height=48)
        logo.pack(fill="x", padx=(24, 12), pady=(16, 14))
        logo.pack_propagate(False)
        DText(logo, [("Alarmatory", D(24), TEXT, 0)], 48).pack(side="left")   # Figma: NATS 24

        self.nav_buttons = {}
        commands = {"dashboard": lambda: self.navigate("dashboard"),
                    "volume": self.on_btn1_click,
                    "calibration": self.on_btn2_click}
        for key, label in self.NAV:
            b = FlatButton(sb, label, commands[key], "nav", height=48,
                           font=D(22, "medium"), anchor="w", padx=12, pady=13)   # Figma: NATS 22
            b.pack(fill="x", padx=12, pady=(0, 4))
            self.nav_buttons[key] = b

        foot = tk.Frame(sb, bg=BG_APP)
        foot.pack(side="bottom", fill="x", padx=24, pady=(0, 16))
        row = tk.Frame(foot, bg=BG_APP)
        row.pack(anchor="w")
        self.conn_dot = Dot(row, EMPTY_C, D(18, "medium"), height=16)
        self.conn_dot.pack(side="left", padx=(0, 8))
        self.conn_lbl = DText(row, [("Connecting…", D(18, "medium"), TEXT, 0)], 16)   # Figma: NATS 18, line 16
        self.conn_lbl.pack(side="left")
        self.set_connection(False, "Connecting…")

    def set_connection(self, ok, text=None):
        self.connected = ok
        self.conn_dot.set(OK_C if ok else EMPTY_C)
        self.conn_lbl.config(text=text or ("Connected" if ok else "Disconnected"))

    # ----- navigation -----
    def navigate(self, name, fresh=False):
        if name == "calibration" and fresh and self.current not in ("calibration", "technical"):
            self.reload_cal_buffer()   # leaving and coming back discards unsaved edits
        page = self.pages[name]
        page.on_show()
        if name == "dashboard":
            page.refresh()
        page.tkraise()
        self.current = name
        if hasattr(self, "vol_overlay"):
            self.vol_overlay = page if name == "volume" else None
            self.cal_overlay = self.pages["calibration"] if name in ("calibration", "technical") else None
        active = "calibration" if name == "technical" else name
        for k, b in self.nav_buttons.items():
            b.set_style("nav_active" if k == active else "nav")

    # ----- original entry points (now sidebar pages instead of overlays) -----
    def on_btn1_click(self):
        self.navigate("volume", fresh=True)

    def close_volume(self):
        self.navigate("dashboard")

    def on_btn2_click(self):
        self.navigate("calibration", fresh=True)

    def close_calibration(self):
        self.navigate("dashboard")

    # ----- calibration data -----
    def reload_cal_buffer(self):
        load_consumables()
        self.cal_buffer.clear()
        for name, item in consumables.items():
            self.cal_buffer[name] = {
                "weightUsed": item.weightUsed,
                "weightFull": item.weightFull,
                "alertThreshold": item.alertThreshold,
                "warningThreshold": item.warningThreshold,
                "calibrationFactor": item.calibrationFactor,
                "measureInterval": getattr(item, "measureInterval", 10),
            }

    def tare_bin(self, name):
        if not name or not self.client or not self.connected:
            return False
        try:
            self.client.publish(f"alarmatory/tare/{name}", payload="tare", qos=1, retain=False)
            return True
        except Exception as e:
            print(f"Failed to send tare command for {name}: {e}")
            return False

    def save_calibration(self):
        try:
            with open(CONFIG_FILE, "w") as f:
                json.dump(self.cal_buffer, f, indent=2)
            load_consumables()
            if self.client:
                self.client.publish("alarmatory/config", payload="reload", qos=1)
                for name, vals in self.cal_buffer.items():
                    self.client.publish(f"alarmatory/cal/{name}", payload=str(vals["calibrationFactor"]), qos=1, retain=True)
                    self.client.publish(f"alarmatory/freq/{name}", payload=str(int(vals["measureInterval"])), qos=1, retain=True)
            self.pages["dashboard"].refresh()
            return True
        except Exception as e:
            print(f"Failed to save calibration config: {e}")
            return False

    # ----- MQTT -----
    def setup_mqtt(self):
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
        self.client.on_connect = self.on_mqtt_connect
        self.client.on_disconnect = self.on_mqtt_disconnect
        self.client.on_message = self.on_mqtt_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=5)
        try:
            self.client.connect_async(MQTT_BROKER, MQTT_PORT, 60)
            self.client.loop_start()
        except Exception as e:
            print(f"MQTT error: {e}")
            self.set_connection(False, "Broker offline")

    def on_mqtt_connect(self, client, userdata, flags, rc):
        print(f"Touchscreen UI connected to Mosquitto (rc={rc})")
        client.subscribe(MQTT_TOPIC)
        self.root.after(0, self.set_connection, rc == 0, None if rc == 0 else f"Refused (rc={rc})")

    def on_mqtt_disconnect(self, client, userdata, rc):
        self.root.after(0, self.set_connection, False, "Disconnected")

    def on_mqtt_message(self, client, userdata, msg):
        try:
            bins_data = json.loads(msg.payload.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            print(f"Invalid JSON on {msg.topic}")
            return
        self.root.after(0, self.handle_ui_update, bins_data)

    def handle_ui_update(self, bins_data):
        if not isinstance(bins_data, dict):
            return
        self.render_bin_statuses(bins_data)
        # Live-refresh the graph if the Volume Used page is currently open
        if self.vol_overlay is not None:
            self.vol_overlay.draw_graph()

    def render_bin_statuses(self, bins_data):
        self.latest = bins_data
        self.last_update = datetime.now()
        self.pages["dashboard"].refresh()


if __name__ == "__main__":
    root = tk.Tk()
    app = AlarmatoryTouchscreenApp(root)
    root.mainloop()