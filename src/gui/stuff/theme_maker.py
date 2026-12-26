from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from contextlib import suppress
from typing import Optional
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontDatabase, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import QApplication, QColorDialog, QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QListView, QListWidgetItem, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget
from qfluentwidgets import FluentIcon, isDarkTheme, Slider

from src.core.theme.gfx import opengl_available
from src.core.theme.layout import LAYOUT, PALETTE_ROLES
from src.core.theme.palettes import _FN_RE, _fmt, _parse_rgba, resolve_palette
from src.core.theme.presets import APP_SERIES, _BACKDROPS, _BASE, _TITLEBAR_DEFAULTS, _float, _int, _log
from src.core.theme.registry import _SFX_KEYS, _parse_icon_spec, _read_json, _themes_dir, _user_accent_color, _write_json
from src.core.theme.stores import ICON_SLOTS, _Debounced, icon_slot_default_name
from src.core.theme.icons import fluent_qicon
from src.core.theme.rules import _STATES, _css_to_dict, _slug, _spec_icon
from src.core.theme.nav import _ACTIVE_CHROME
from src.core.theme.theme_manager import manager, register_theme_refresh

def _ask_color(initial: str, parent) -> Optional[str]:
    p = _parse_rgba(initial or "") or (255, 255, 255, 1.0)
    c = QColorDialog.getColor(QColor(p[0], p[1], p[2], round(p[3] * 255)), parent, "Pick colour",
                              QColorDialog.ColorDialogOption.ShowAlphaChannel)
    return _fmt((c.red(), c.green(), c.blue(), c.alphaF())) if c.isValid() else None


class _IconPicker(QDialog):

    def __init__(self, parent=None, allow_reset: bool = True):
        super().__init__(parent)
        from qfluentwidgets import CaptionLabel, ListWidget, PushButton, SearchLineEdit
        self.setWindowTitle("Choose icon")
        self.resize(660, 560)
        self.spec: Optional[dict] = None
        self.reset = False
        lay = QVBoxLayout(self)
        self._search = SearchLineEdit()
        self._search.setPlaceholderText("Search built-in Fluent icons…")
        self._count = CaptionLabel("")
        self._grid = ListWidget()
        self._grid.setViewMode(QListView.ViewMode.IconMode)
        self._grid.setMovement(QListView.Movement.Static)
        self._grid.setResizeMode(QListView.ResizeMode.Adjust)
        self._grid.setIconSize(QSize(32, 32))
        self._grid.setGridSize(QSize(128, 100))
        self._grid.setSpacing(2)
        self._grid.setWordWrap(True)
        self._grid.setUniformItemSizes(True)
        self._grid.setTextElideMode(Qt.TextElideMode.ElideRight)
        row = QHBoxLayout()
        img = PushButton("Use a photo / image file…")
        img.clicked.connect(self._file)
        row.addWidget(img)
        if allow_reset:
            rst = PushButton("Reset to default")
            rst.clicked.connect(self._reset)
            row.addWidget(rst)
        lay.addWidget(self._search)
        lay.addWidget(self._count)
        lay.addWidget(self._grid, 1)
        lay.addLayout(row)
        self._names = [m.name for m in FluentIcon]
        self._search.textChanged.connect(self._fill)
        self._grid.itemDoubleClicked.connect(self._pick)
        self._fill("")

    def _fill(self, q: str = "") -> None:
        self._grid.clear()
        q = q.strip().lower().replace(" ", "_")
        col, n = QColor(manager.palette()["icon_color"]), 0
        for name in self._names:
            if q and q not in name.lower():
                continue
            try:
                icon = fluent_qicon(getattr(FluentIcon, name), col)
            except Exception:
                continue
            nice = name.replace("_", " ").title()
            item = QListWidgetItem(icon, nice)
            item.setToolTip(nice)
            item.setSizeHint(QSize(124, 96))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            item.setData(Qt.ItemDataRole.UserRole, name)
            self._grid.addItem(item)
            n += 1
            if n >= 300:
                break
        self._count.setText(f"{n} icons shown" + (" — refine the search to see more" if n >= 300 else "") + " · double-click to choose")

    def _pick(self, item) -> None:
        self.spec = {"type": "fluent", "value": item.data(Qt.ItemDataRole.UserRole)}
        self.accept()

    def _file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.svg *.ico);;All files (*)")
        if path:
            self.spec = {"type": "image", "value": path, "crop": True}
            self.accept()

    def _reset(self) -> None:
        self.reset = True
        self.accept()


class _PickOverlay(QWidget):
    picked = Signal(object)
    cancelled = Signal()

    def __init__(self, top, maker, flash=None):
        super().__init__(top)
        self._top, self._maker, self._flash, self._hover, self._last = top, maker, flash, flash, 0.0
        if flash is not None:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        else:
            self.setMouseTracking(True)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setCursor(Qt.CursorShape.CrossCursor)
        top.installEventFilter(self)
        self.setGeometry(top.rect())
        self.raise_()
        self.show()
        if flash is None:
            self.setFocus()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self._top and ev.type() == QEvent.Type.Resize:
            self.setGeometry(self._top.rect())
        return False

    def _visible_at(self, w, pos) -> bool:
        p = w
        while p is not self._top and p is not None:
            par = p.parent()
            if not isinstance(par, QWidget):
                break
            if not par.rect().contains(par.mapFrom(self._top, pos)):
                return False
            p = par
        return True

    def target_at(self, pos):
        cands = []
        for w in self._top.findChildren(QWidget):
            if w is self or w.isWindow() or not w.isVisible() or self._maker._mine(w):
                continue
            r = QRect(w.mapTo(self._top, QPoint(0, 0)), w.size())
            if r.contains(pos):
                cands.append((r.width() * r.height(), w))
        cands.sort(key=lambda c: c[0])
        return next((w for _, w in cands if self._visible_at(w, pos)), self._top)

    def mouseMoveEvent(self, e) -> None:
        now = time.monotonic()
        if now - self._last < 0.03:
            return
        self._last = now
        t = self.target_at(e.position().toPoint())
        if t is not self._hover:
            self._hover = t
            self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(self.target_at(e.position().toPoint()))
        else:
            self.cancelled.emit()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if self._flash is None:
            p.fillRect(self.rect(), QColor(0, 0, 0, 28))
        w = self._hover
        if w is None or not shiboken6.isValid(w):
            return
        r = QRect(w.mapTo(self._top, QPoint(0, 0)), w.size())
        pink = QColor(255, 59, 130)
        p.fillRect(r, QColor(255, 59, 130, 55))
        p.setPen(QPen(pink, 2))
        p.drawRect(r.adjusted(1, 1, -1, -1))
        label = w.metaObject().className() + (f"  #{w.objectName()}" if w.objectName() else "")
        tw = p.fontMetrics().horizontalAdvance(label) + 12
        tag = QRect(r.left(), max(0, r.top() - 20), tw, 20)
        p.fillRect(tag, pink)
        p.setPen(QColor(255, 255, 255))
        p.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)


_QUICK = (("Pill", {"border-radius": "999px"}), ("Rounded", {"border-radius": "12px"}), ("Square", {"border-radius": "0px"}),
          ("Transparent", {"background-color": "transparent", "border-color": "transparent"}),
          ("Glass", {"background-color": "rgba(255, 255, 255, 0.08)", "border-width": "1px", "border-style": "solid",
                     "border-color": "rgba(255, 255, 255, 0.18)"}),
          ("Bold", {"font-weight": "700"}))
_GROUPS = (("Accent", ("accent",)),
           ("Surfaces", ("page_bg", "card_", "section_", "poster_", "list_bg", "surface_", "hover_tint", "inactive_dot", "scrollbar_")),
           ("Text", ("primary_text", "muted", "faint_text", "body_text", "detail_", "icon_color")),
           ("Buttons & inputs", ("btn_", "input_")), ("Navigation", ("nav_",)), ("Dialogs", ("dialog_",)), ("States", ("state_",)))
_PROP_GROUPS = (
    ("Colour", (("Text", "color", "color"), ("Background", "background-color", "color"), ("Border", "border-color", "color"))),
    ("Shape", (("Border width", "border-width", "px"), ("Corner radius", "border-radius", "px"),
               ("Padding", "padding", "px"), ("Margin", "margin", "px"))),
    ("Text", (("Font family", "font-family", "font"), ("Font size", "font-size", "px"),
              ("Weight", "font-weight", "text"), ("Style", "font-style", "text"))),
    ("Size", (("Min width", "min-width", "px"), ("Min height", "min-height", "px"),
              ("Max width", "max-width", "px"), ("Max height", "max-height", "px"))))
_TABS = (("element", "Element"), ("colours", "Colours"), ("icons", "Icons"), ("backdrop", "Backdrop"),
         ("titlebar", "Title bar"), ("fonts", "Fonts"), ("sounds", "Sounds"), ("code", "Code"))


_EXAMPLE_SHADER = """#version 440

layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float time;
    float deltaTime;
    vec2 resolution;
    vec2 mousePosition;
    vec2 mouseVelocity;
    vec2 clickPosition;
    float clickTime;
    vec2 windowPosition;
    vec2 windowVelocity;
    float windowMovement;
    float movementSpeed;
    float scrollPosition;
    vec4 accentColor;
    float pageIndex;
    float tiltAngle;
    float tiltVelocity;
};

void main() {
    vec2 uv = qt_TexCoord0;
    vec2 pixel = uv * resolution;

    vec3 base = mix(vec3(0.02, 0.02, 0.03), accentColor.rgb * 0.55, uv.y);

    float bands = sin((uv.x * 6.0 + uv.y * 2.0) - time * 0.6) * 0.5 + 0.5;
    vec3 color = base + bands * accentColor.rgb * 0.08;

    float glow = exp(-distance(pixel, mousePosition) / max(resolution.y, 1.0) * 5.0);
    color += glow * accentColor.rgb * 0.12;

    fragColor = vec4(color, qt_Opacity);
}
"""


def _group_of(role: str) -> str:
    for name, pre in _GROUPS:
        if any(role == p or role.startswith(p) for p in pre):
            return name
    return "Other"


def _valid_color(v: str) -> bool:
    return bool(_parse_rgba(v)) or QColor(v).isValid()


def _valid_expr(v: str) -> bool:
    return v.startswith("@") or bool(_FN_RE.fullmatch(v)) or _valid_color(v)


class _ColorButton(QPushButton):
    changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(34, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Pick a colour")
        self._value = ""
        self.clicked.connect(self._pick)
        self.setValue("")

    def setValue(self, v: str) -> None:
        self._value = v or ""
        col = self._value if self._value and _valid_color(self._value) else "transparent"
        self.setStyleSheet(f"QPushButton {{ background: {col}; border: 1px solid rgba(128,128,128,.65); border-radius: 6px; }}"
                           "QPushButton:hover { border: 2px solid rgba(128,128,128,.95); }")

    def _pick(self) -> None:
        c = _ask_color(self._value, self.window())
        if c:
            self.setValue(c)
            self.changed.emit(c)


class _PropRow(QWidget):
    edited = Signal()

    def __init__(self, label: str, kind: str = "text", label_w: int = 104, placeholder: str = "inherit", parent=None):
        super().__init__(parent)
        from qfluentwidgets import BodyLabel, LineEdit, TransparentToolButton
        self.kind = kind
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.label = BodyLabel(label)
        self.label.setFixedWidth(label_w)
        self.line = LineEdit()
        self.line.setClearButtonEnabled(True)
        self.line.setPlaceholderText(placeholder)
        lay.addWidget(self.label)
        lay.addWidget(self.line, 1)
        self.swatch = None
        if kind == "color":
            self.swatch = _ColorButton()
            self.swatch.changed.connect(self.line.setText)
            lay.addWidget(self.swatch)
        elif kind in ("font", "file"):
            b = TransparentToolButton(FluentIcon.FONT if kind == "font" else FluentIcon.FOLDER)
            b.setToolTip("Choose font" if kind == "font" else "Choose file")
            b.clicked.connect(self._choose)
            lay.addWidget(b)
        self.line.textChanged.connect(self._on_text)

    def _on_text(self, text: str) -> None:
        if self.swatch is not None and text and _valid_color(text):
            self.swatch.setValue(text)
        elif self.swatch is not None and not text:
            self.swatch.setValue("")
        self.edited.emit()

    def _choose(self) -> None:
        if self.kind == "font":
            fam, ok = QInputDialog.getItem(self, "Font", "Family", QFontDatabase.families(), 0, True)
            if ok:
                self.line.setText(f'"{fam}"')
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Choose file", "", "All files (*)")
            if path:
                self.line.setText(path)

    def text(self) -> str:
        return self.line.text().strip()

    def setText(self, v: str) -> None:
        self.line.setText(v)

    def hint(self, text: str, swatch: Optional[str] = None) -> None:
        self.line.setPlaceholderText(text)
        if self.swatch is not None and not self.line.text():
            self.swatch.setValue(swatch or "")


def _card(title: str, parent=None):
    from qfluentwidgets import CaptionLabel, CardWidget
    card = CardWidget(parent)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 10, 14, 12)
    lay.setSpacing(6)
    if title:
        t = CaptionLabel(title.upper())
        t.setStyleSheet("font-weight: 600; letter-spacing: 1px;")
        lay.addWidget(t)
    return card, lay


def _scrolled(inner: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setStyleSheet("QScrollArea { background: transparent; border: none; } QScrollArea > QWidget > QWidget { background: transparent; }")
    sa.setWidget(inner)
    return sa


class ThemeMaker(QWidget):
    _instance: Optional["ThemeMaker"] = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Tool, True)
        self.setObjectName("themeMaker")
        self.setWindowTitle("Theme Maker")
        self.resize(520, 800)
        self._restore = manager.active_preset_id()
        self._saved = self._loading = self._picking = self._compare = False
        self._overlays: list = []
        self._flash_ov = None
        self._slot: Optional[str] = None
        self.workdir = os.path.join(tempfile.gettempdir(), "pirachest_theme_draft")
        self._draft_path = os.path.join(_themes_dir(), "_draft.json")
        self.target = None
        self._hier: list = []
        self._clip: dict = {}
        self._dirty = {"colours", "code"}
        self._pal_rows: dict = {}
        self._pal_heads: dict = {}
        self._undo: list = []
        self._redo: list = []
        self._full = QTimer(self)
        self._full.setSingleShot(True)
        self._full.setInterval(120)
        self._full.timeout.connect(self._preview_full)
        self._light = QTimer(self)
        self._light.setSingleShot(True)
        self._light.setInterval(25)
        self._light.timeout.connect(self._preview_light)
        self._draft_save = _Debounced(self._write_draft, 800)
        self._init_data()
        self._build()
        for seq, fn in (("Ctrl+Z", self._do_undo), ("Ctrl+Y", self._do_redo), ("Ctrl+Shift+Z", self._do_redo),
                        ("Ctrl+S", self._save)):
            QShortcut(QKeySequence(seq), self, activated=fn)
        sc = QShortcut(QKeySequence("Ctrl+Shift+P"), self, activated=lambda: self._set_picking(not self._picking))
        sc.setContext(Qt.ShortcutContext.ApplicationShortcut)
        register_theme_refresh(self, self._restyle)
        draft = self._read_draft()
        if draft is not None:

            if not draft.get("accent") and self.data.get("accent"):
                draft["accent"] = self.data["accent"]
            if not draft.get("extends") and self.data.get("extends"):
                draft["extends"] = self.data["extends"]
        self._load_data(draft or self.data, resumed=draft is not None)
        self._snapshot()


    def _init_data(self) -> None:
        restore = self._restore
        meta = manager.presets.get(restore)
        self.data = {"label": "My theme", "base_dark": isDarkTheme(), "palette": {}, "rules": [], "widget_icons": [], "icons": {}}
        if restore and meta is not None:
            self.data["extends"] = restore
        accent = _user_accent_color() if meta is None or not meta.locked_accent else None
        accent = accent or (meta.accent if meta is not None else None)
        if accent:
            self.data["accent"] = accent

    def _read_draft(self):
        d = _read_json(self._draft_path)
        return d if isinstance(d, dict) and (d.get("rules") or d.get("palette") or d.get("icons") or d.get("widget_icons")) else None

    def _write_draft(self) -> None:
        _write_json(self._draft_path, self.data)

    def _snapshot(self) -> None:
        s = json.dumps(self.data, sort_keys=True)
        if not self._undo or self._undo[-1] != s:
            self._undo.append(s)
            self._undo[:] = self._undo[-100:]
            self._redo.clear()
            self._sync_undo()

    def _sync_undo(self) -> None:
        self._b_undo.setEnabled(len(self._undo) > 1)
        self._b_redo.setEnabled(bool(self._redo))

    def _do_undo(self) -> None:
        if len(self._undo) > 1:
            self._redo.append(self._undo.pop())
            self._load_data(json.loads(self._undo[-1]))
            self._sync_undo()

    def _do_redo(self) -> None:
        if self._redo:
            s = self._redo.pop()
            self._undo.append(s)
            self._load_data(json.loads(s))
            self._sync_undo()

    def _changed(self, full: bool = True) -> None:
        if self._loading:
            return
        self._snapshot()
        self._draft_save.poke()
        self._dirty |= {"colours", "code"}
        (self._full if full else self._light).start()

    def _load_data(self, data: dict, resumed: bool = False) -> None:
        self._loading = True
        self.data = {"rules": [], "widget_icons": [], "icons": {}, "palette": {}, **data}
        d = self.data
        self._name.setText(d.get("label", "My theme"))
        self._mode.setCurrentIndex(0 if d.get("base_dark", True) else 1)
        for role, row in self._pal_rows.items():
            row.setText(d["palette"].get(role, ""))
        bg = d.get("background") or {}
        kind = str(bg.get("type") or "").strip().lower()
        if kind not in ("image", "shader"):
            kind = "shader" if isinstance(bg.get("shader"), str) else ("image" if bg else "none")
        self._bg_type.setCurrentText(kind)
        self._bg_file.setText(str(bg.get("file") or (bg.get("shader") if kind == "shader" else "") or ""))
        self._bg_img.setText(str(bg.get("image") or ""))
        self._bg_blur.setValue(int(bg.get("blur", 12) or 0))
        self._bg_dark.setValue(int(bg.get("darken", 45) or 0))
        self._bg_scope.setCurrentText(bg.get("scope", "client"))
        fps = int(_float(bg.get("fps"), 0.0, 240.0, 0.0)) if kind == "shader" else 0
        if self._bg_fps.findData(fps) < 0:
            self._bg_fps.addItem(f"{fps} FPS", userData=fps)
        self._bg_fps.setCurrentIndex(max(0, self._bg_fps.findData(fps)))
        aa = _int(bg.get("aa"), 0, 8, 0) if kind == "shader" else 0
        self._bg_aa.setCurrentIndex(max(0, self._bg_aa.findData(aa if aa in (0, 2, 4, 8) else 0)))
        self._update_bg_controls()
        self._backdrop.setCurrentText(d.get("backdrop") or "none")
        self._transparent.setChecked(bool(d.get("transparent_window")))
        self._tb.setPlainText(json.dumps(d["titlebar"], indent=2) if d.get("titlebar") else "")
        self._win7.setChecked(bool(d.get("win7_frame")))
        self._fam.setText(", ".join(d.get("font_families", [])))
        self._fpaths.setText(";".join(d.get("font_paths", [])))
        sfx = d.get("sfx") or {}
        for key, row in getattr(self, "_sfx_rows", {}).items():
            row.setText(str(sfx.get(key, "") or ""))
        for k, row in self._lay_rows.items():
            row.setText(d.get("layout", {}).get(k, ""))
        self._raw.setPlainText(d.get("qss", ""))
        self._loading = False
        self._fill_slots()
        self._dirty |= {"colours", "code"}
        self._load_rule()
        self._status.setText("Resumed your unsaved draft" if resumed else "Live preview — changes apply instantly")
        self._full.start()


    def _restyle(self) -> None:
        self.setStyleSheet(f"#themeMaker {{ background-color: {manager.palette()['page_bg']}; }}")

    def _build(self) -> None:
        from qfluentwidgets import (CaptionLabel, ComboBox, LineEdit, PrimaryPushButton, PushButton,
                                    SegmentedWidget, StrongBodyLabel, ToolButton)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        head = QHBoxLayout()
        title = StrongBodyLabel("Theme Maker")
        self._status = CaptionLabel("")
        self._b_undo, self._b_redo = ToolButton(FluentIcon.RETURN), ToolButton(FluentIcon.SYNC)
        self._b_undo.setToolTip("Undo (Ctrl+Z)")
        self._b_redo.setToolTip("Redo (Ctrl+Y)")
        self._b_undo.clicked.connect(self._do_undo)
        self._b_redo.clicked.connect(self._do_redo)
        self._b_cmp = ToolButton(FluentIcon.VIEW)
        self._b_cmp.setCheckable(True)
        self._b_cmp.setToolTip("Compare with the original theme")
        self._b_cmp.toggled.connect(self._toggle_compare)
        head.addWidget(title)
        head.addStretch(1)
        for b in (self._b_undo, self._b_redo, self._b_cmp):
            head.addWidget(b)
        root.addLayout(head)
        self._name = LineEdit()
        self._name.setPlaceholderText("Theme name")
        self._mode = ComboBox()
        self._mode.addItems(["Dark base", "Light base"])
        self._name.textChanged.connect(lambda t: self._setkey("label", t))
        self._mode.currentIndexChanged.connect(lambda i: self._setkey("base_dark", i == 0))
        row = QHBoxLayout()
        row.addWidget(self._name, 1)
        row.addWidget(self._mode)
        root.addLayout(row)
        pr = QHBoxLayout()
        self._pick_btn = PrimaryPushButton("Pick an element")
        self._pick_btn.setToolTip("Then click anything in the app (Ctrl+Shift+P)")
        self._pick_btn.clicked.connect(lambda: self._set_picking(not self._picking))
        self._b_parent = PushButton("Parent ↑")
        self._b_parent.clicked.connect(self._select_parent)
        self._b_locate = PushButton("Locate")
        self._b_locate.clicked.connect(self._flash)
        pr.addWidget(self._pick_btn, 1)
        pr.addWidget(self._b_parent)
        pr.addWidget(self._b_locate)
        root.addLayout(pr)
        root.addWidget(self._status)
        self._seg = SegmentedWidget()
        self._stack = QStackedWidget()
        builders = (self._tab_element, self._tab_colours, self._tab_icons, self._tab_backdrop,
                    self._tab_titlebar, self._tab_fonts, self._tab_sfx, self._tab_code)
        for (key, text), build in zip(_TABS, builders, strict=True):
            self._stack.addWidget(build())
            self._seg.addItem(key, text, onClick=lambda _checked=False, k=key: self._goto(k))
        self._seg.setCurrentItem("element")
        root.addWidget(self._seg)
        root.addWidget(self._stack, 1)
        bar = QHBoxLayout()
        save = PrimaryPushButton("Save theme")
        save.setToolTip("Ctrl+S")
        save.clicked.connect(self._save)
        bar.addWidget(save, 1)
        for text, fn in (("Export", self._export), ("Import", self._import), ("Open saved", self._edit_saved), ("New", self._new)):
            b = PushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        root.addLayout(bar)

    def _goto(self, key: str) -> None:
        idx = [k for k, _ in _TABS].index(key)
        self._stack.setCurrentIndex(idx)
        self._seg.setCurrentItem(key)
        if key == "colours":
            self._ensure_palette()
            self._refresh_palette()
        elif key == "code":
            self._refresh_code()


    def _tab_element(self) -> QWidget:
        from qfluentwidgets import BodyLabel, CaptionLabel, ComboBox, ListWidget, PlainTextEdit, PushButton
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setSpacing(10)
        card, cl = _card("Selected element")
        self._info = BodyLabel("Nothing selected — press “Pick an element”, then click anything in the app.")
        self._info.setWordWrap(True)
        cl.addWidget(self._info)
        self._sel, self._state = ComboBox(), ComboBox()
        self._state.addItems([s or "normal" for s in _STATES])
        sr = QHBoxLayout()
        sr.addWidget(self._sel, 3)
        sr.addWidget(self._state, 2)
        cl.addLayout(sr)
        cl.addWidget(CaptionLabel("Applies to this selector, in this state. Change to affect one item or all of its kind."))
        self._hier_list = ListWidget()
        self._hier_list.setFixedHeight(120)
        self._hier_list.itemClicked.connect(lambda it: self._pick_hier(self._hier_list.row(it)))
        cl.addWidget(self._hier_list)
        lay.addWidget(card)
        self._sel.currentIndexChanged.connect(self._load_rule)
        self._state.currentIndexChanged.connect(self._load_rule)
        card, cl = _card("Quick styles")
        qr = QHBoxLayout()
        for name, props in _QUICK:
            b = PushButton(name)
            b.clicked.connect(lambda _=False, p=props: self._apply_quick(p))
            qr.addWidget(b)
        cl.addLayout(qr)
        ar = QHBoxLayout()
        for text, fn in (("Copy style", self._copy_style), ("Paste style", self._paste_style), ("Clear", self._clear_rule)):
            b = PushButton(text)
            b.clicked.connect(fn)
            ar.addWidget(b)
        self._icon_btn = PushButton("Change icon…")
        self._icon_btn.clicked.connect(self._pick_icon)
        ar.addWidget(self._icon_btn)
        cl.addLayout(ar)
        lay.addWidget(card)
        self._edits: dict = {}
        for gtitle, props in _PROP_GROUPS:
            card, cl = _card(gtitle)
            for label, prop, kind in props:
                r = _PropRow(label, kind)
                r.edited.connect(self._commit_rule)
                self._edits[prop] = r
                cl.addWidget(r)
            lay.addWidget(card)
        card, cl = _card("Any other QSS property — limitless")
        self._extra = PlainTextEdit()
        self._extra.setPlaceholderText("name: value   (one per line)")
        self._extra.setFixedHeight(90)
        self._extra.textChanged.connect(self._commit_rule)
        cl.addWidget(self._extra)
        lay.addWidget(card)
        lay.addStretch(1)
        return _scrolled(inner)


    def _tab_colours(self) -> QWidget:
        from qfluentwidgets import SearchLineEdit
        w = QWidget()
        lay = QVBoxLayout(w)
        self._pal_search = SearchLineEdit()
        self._pal_search.setPlaceholderText("Search colours (e.g. nav, button, card)…")
        self._pal_search.textChanged.connect(self._filter_palette)
        lay.addWidget(self._pal_search)
        self._pal_host = QWidget()
        self._pal_lay = QVBoxLayout(self._pal_host)
        self._pal_lay.setSpacing(4)
        lay.addWidget(_scrolled(self._pal_host), 1)
        return w

    def _ensure_palette(self) -> None:
        if self._pal_rows:
            return
        from qfluentwidgets import StrongBodyLabel
        last = None
        for role in sorted(PALETTE_ROLES, key=lambda r: ([g for g, _ in _GROUPS].index(_group_of(r)) if _group_of(r) != "Other" else 99, r)):
            g = _group_of(role)
            if g != last:
                head = StrongBodyLabel(g)
                head.setContentsMargins(0, 8, 0, 0)
                self._pal_heads[g] = head
                self._pal_lay.addWidget(head)
                last = g
            row = _PropRow(role.replace("_", " "), "color", label_w=150, placeholder="inherited")
            row.setText(self.data["palette"].get(role, ""))
            row.edited.connect(lambda r=role, rw=row: self._set_palette(r, rw.text()))
            self._pal_rows[role] = row
            self._pal_lay.addWidget(row)
        self._pal_lay.addStretch(1)

    def _filter_palette(self, q: str) -> None:
        q = q.strip().lower().replace(" ", "_")
        for role, row in self._pal_rows.items():
            row.setVisible(not q or q in role)
        for head in self._pal_heads.values():
            head.setVisible(not q)

    def _refresh_palette(self) -> None:
        if "colours" not in self._dirty or not self._pal_rows:
            return
        self._dirty.discard("colours")
        src = self._effective_src()
        res = resolve_palette(src)
        for role, row in self._pal_rows.items():
            row.hint(src.get(role, ""), res[role])

    def _effective_src(self) -> dict:
        parent = manager.presets.get(self.data.get("extends"))
        return {**(parent.src if parent else _BASE[bool(self.data.get("base_dark", True))]), **self.data.get("palette", {})}

    def _set_palette(self, role: str, text: str) -> None:
        if self._loading:
            return
        pal = self.data.setdefault("palette", {})
        if not text:
            pal.pop(role, None)
        elif _valid_expr(text):
            pal[role] = text
        else:
            return
        self._changed()


    def _tab_icons(self) -> QWidget:
        from qfluentwidgets import CaptionLabel, ListWidget, SearchLineEdit
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(CaptionLabel("Sidebar, settings and page icons — double-click one to change it."))
        self._slot_search = SearchLineEdit()
        self._slot_search.setPlaceholderText("Filter icon slots…")
        self._slot_search.textChanged.connect(self._fill_slots)
        self._slot_list = ListWidget()
        self._slot_list.setIconSize(QSize(22, 22))
        self._slot_list.itemDoubleClicked.connect(self._slot_pick)
        lay.addWidget(self._slot_search)
        lay.addWidget(self._slot_list, 1)
        return w

    def _fill_slots(self, q=None) -> None:
        q = (q if isinstance(q, str) else self._slot_search.text()).lower()
        self._slot_list.clear()
        icons = self.data.get("icons", {})
        for slot in ICON_SLOTS:
            if q and q not in slot.lower():
                continue
            s = icons.get(slot)
            spec = (_parse_icon_spec(self.workdir, s) if s is not None else None)
            if spec is None:
                n = icon_slot_default_name(slot)
                spec = {"type": "fluent", "value": n} if n else None
            item = QListWidgetItem(_spec_icon(spec, 22), slot + ("   ✎" if slot in icons else ""))
            item.setData(Qt.ItemDataRole.UserRole, slot)
            self._slot_list.addItem(item)

    def _slot_pick(self, item) -> None:
        slot = item.data(Qt.ItemDataRole.UserRole)
        dlg = _IconPicker(self)
        if not dlg.exec():
            return
        icons = self.data.setdefault("icons", {})
        if dlg.spec is not None:
            icons[slot] = {"image": dlg.spec["value"], "crop": True} if dlg.spec["type"] == "image" else dlg.spec["value"]
        else:
            icons.pop(slot, None)
        self._fill_slots()
        self._changed()


    def _tab_backdrop(self) -> QWidget:
        from qfluentwidgets import BodyLabel, CheckBox, ComboBox, PushButton, Slider
        inner = QWidget()
        lay = QVBoxLayout(inner)
        card, cl = _card("Background")
        self._bg_type = ComboBox()
        self._bg_type.addItems(["none", "image", "shader"])
        if not opengl_available():
            self._bg_type.setItemEnabled(2, False)
            self._bg_type.setToolTip("Shaders need OpenGL 3.3, which is not available on this system")
        self._bg_file = _PropRow("File", "file", placeholder="photo, GIF or shader file")
        self._bg_img = _PropRow("Shader texture", "file", placeholder="optional image for shaders")
        self._bg_scope = ComboBox()
        self._bg_scope.addItems(["content", "client", "window"])
        self._bg_scope.setCurrentText("client")
        self._bg_fps, self._bg_aa = ComboBox(), ComboBox()
        for label, value in (("Unlimited (display rate)", 0), ("30 FPS", 30), ("60 FPS", 60), ("120 FPS", 120)):
            self._bg_fps.addItem(label, userData=value)
        for label, value in (("Anti-aliasing off", 0), ("2× MSAA", 2), ("4× MSAA", 4), ("8× MSAA", 8)):
            self._bg_aa.addItem(label, userData=value)
        fps_row = QHBoxLayout()
        for combo in (self._bg_fps, self._bg_aa):
            combo.setMinimumWidth(150)
            fps_row.addWidget(combo, 1)
        self._bg_example = PushButton("Write example shader")
        self._bg_example.setToolTip("Drops a commented starter .frag next to the draft and selects it")
        self._bg_example.clicked.connect(self._write_example_shader)
        self._bg_blur, self._bg_dark = Slider(Qt.Orientation.Horizontal), Slider(Qt.Orientation.Horizontal)
        for s, v in ((self._bg_blur, 12), (self._bg_dark, 45)):
            s.setRange(0, 100)
            s.setValue(v)
        self._bg_thumb = QLabel()
        self._bg_thumb.setFixedHeight(110)
        self._bg_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(self._bg_type)
        cl.addWidget(self._bg_file)
        cl.addWidget(self._bg_img)
        cl.addLayout(fps_row)
        cl.addWidget(self._bg_example)
        cl.addWidget(BodyLabel("Blur"))
        cl.addWidget(self._bg_blur)
        cl.addWidget(BodyLabel("Darken"))
        cl.addWidget(self._bg_dark)
        cl.addWidget(BodyLabel("Cover"))
        cl.addWidget(self._bg_scope)
        cl.addWidget(self._bg_thumb)
        lay.addWidget(card)
        card, cl = _card("Window")
        self._backdrop = ComboBox()
        self._backdrop.addItems(["none", *sorted(b for b in _BACKDROPS if b != "none")])
        self._transparent = CheckBox("Transparent window")
        cl.addWidget(BodyLabel("Backdrop material"))
        cl.addWidget(self._backdrop)
        cl.addWidget(self._transparent)
        lay.addWidget(card)
        lay.addStretch(1)
        for sig in (self._bg_type.currentIndexChanged, self._bg_scope.currentIndexChanged, self._backdrop.currentIndexChanged,
                    self._bg_blur.valueChanged, self._bg_dark.valueChanged, self._bg_file.edited, self._bg_img.edited,
                    self._bg_fps.currentIndexChanged, self._bg_aa.currentIndexChanged, self._transparent.stateChanged):
            sig.connect(self._commit_bg)
        self._update_bg_controls()
        return _scrolled(inner)

    def _update_bg_controls(self) -> None:
        kind = self._bg_type.currentText()
        shader = kind == "shader" and opengl_available()
        for w in (self._bg_fps, self._bg_aa, self._bg_example, self._bg_img):
            w.setEnabled(shader)
        for w in (self._bg_blur, self._bg_dark):
            w.setEnabled(kind == "image")

    def _write_example_shader(self) -> None:
        if not opengl_available():
            return self._toast("Shaders need OpenGL 3.3, which is not available on this system", False)
        path = os.path.join(self.workdir, "example.frag")
        try:
            os.makedirs(self.workdir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(_EXAMPLE_SHADER)
        except OSError as exc:
            return self._toast(f"Could not write the example shader: {exc}", False)
        self._loading = True
        self._bg_type.setCurrentText("shader")
        self._bg_file.setText(path)
        self._loading = False
        self._commit_bg()
        self._toast("Wrote example.frag — edit it and the preview reloads")

    def _commit_bg(self, *_a) -> None:
        if self._loading:
            return
        kind, f = self._bg_type.currentText(), self._bg_file.text()
        self.data["backdrop"] = self._backdrop.currentText()
        self.data["transparent_window"] = self._transparent.isChecked()
        pm = QPixmap(f) if f and kind == "image" else QPixmap()
        self._bg_thumb.setPixmap(pm.scaledToHeight(104, Qt.TransformationMode.SmoothTransformation) if not pm.isNull() else QPixmap())
        self._update_bg_controls()
        if kind == "none" or not f:
            self.data.pop("background", None)
        else:
            bg = {"type": kind, "file": f, "image": self._bg_img.text(), "blur": self._bg_blur.value(),
                  "darken": self._bg_dark.value(), "scope": self._bg_scope.currentText()}
            if kind == "shader":
                bg["fps"] = self._bg_fps.currentData()
                bg["aa"] = self._bg_aa.currentData()
            self.data["background"] = bg
        self._changed()


    def _tab_titlebar(self) -> QWidget:
        from qfluentwidgets import CaptionLabel, PlainTextEdit, PushButton
        w = QWidget()
        lay = QVBoxLayout(w)
        from qfluentwidgets import CheckBox
        self._win7 = CheckBox("Windows 7 glass title bar frame")
        self._win7.setToolTip("Off (default): clean custom title bar in every backdrop mode (none, blur, acrylic, transparent).\n"
                              "On: keep the native Windows 7 / Aero glass frame.")
        self._win7.stateChanged.connect(lambda *_: self._setkey("win7_frame", self._win7.isChecked()))
        lay.addWidget(self._win7)
        lay.addWidget(CaptionLabel("Title bar DSL (JSON) — applies live as soon as it is valid."))
        self._tb = PlainTextEdit()
        self._tb.setPlaceholderText("{}  — layers, glyphs, chips, nav, mode, corner …")
        self._tb_err = CaptionLabel("")
        tpl = PushButton("Insert defaults to start from")
        tpl.clicked.connect(lambda: self._tb.setPlainText(json.dumps(_TITLEBAR_DEFAULTS, indent=2, default=str)))
        self._tb_t = QTimer(self)
        self._tb_t.setSingleShot(True)
        self._tb_t.setInterval(350)
        self._tb_t.timeout.connect(self._apply_titlebar)
        self._tb.textChanged.connect(lambda: None if self._loading else self._tb_t.start())
        lay.addWidget(self._tb, 1)
        lay.addWidget(self._tb_err)
        lay.addWidget(tpl)
        return w

    def _apply_titlebar(self) -> None:
        text = self._tb.toPlainText().strip()
        try:
            if text:
                self.data["titlebar"] = json.loads(text)
            else:
                self.data.pop("titlebar", None)
            self._tb_err.setText("")
            self._changed()
        except ValueError as exc:
            self._tb_err.setText(f"JSON error: {exc}")


    def _tab_fonts(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        card, cl = _card("Fonts")
        self._fam = _PropRow("Families", "font", placeholder="Segoe UI, Consolas …")
        self._fpaths = _PropRow("Font files", "file", placeholder="path.ttf;other.otf")
        for r in (self._fam, self._fpaths):
            r.edited.connect(self._commit_fonts)
            cl.addWidget(r)
        lay.addWidget(card)
        card, cl = _card("Layout")
        self._lay_rows = {}
        for key, default in LAYOUT.items():
            r = _PropRow(key.replace("_", " "), "text", label_w=170, placeholder=str(default))
            r.edited.connect(self._commit_layout)
            self._lay_rows[key] = r
            cl.addWidget(r)
        lay.addWidget(card)
        lay.addStretch(1)
        return _scrolled(inner)

    def _commit_fonts(self) -> None:
        if self._loading:
            return
        self.data["font_families"] = [f.strip().strip('"') for f in self._fam.text().split(",") if f.strip()]
        self.data["font_paths"] = [p.strip() for p in self._fpaths.text().split(";") if p.strip()]
        self._changed()

    def _commit_layout(self) -> None:
        if self._loading:
            return
        self.data["layout"] = {k: r.text() for k, r in self._lay_rows.items() if r.text()}
        self._changed()


    def _tab_sfx(self) -> QWidget:
        from qfluentwidgets import BodyLabel, PushButton
        inner = QWidget()
        lay = QVBoxLayout(inner)
        card, cl = _card("Sound effects")
        cl.addWidget(BodyLabel("Leave a row empty to inherit the built-in sound. Files are packed into the theme on save."))
        self._sfx_rows: dict = {}
        for key in _SFX_KEYS:
            row = _PropRow(key.replace("_", " ").title(), "file", placeholder="inherit")
            row.edited.connect(self._commit_sfx)
            self._sfx_rows[key] = row
            cl.addWidget(row)
        clear = PushButton("Clear all sounds")
        clear.clicked.connect(self._clear_sfx)
        cl.addWidget(clear)
        lay.addWidget(card)
        lay.addStretch(1)
        return _scrolled(inner)

    def _commit_sfx(self) -> None:
        if self._loading:
            return
        sfx = {k: row.text() for k, row in self._sfx_rows.items() if row.text()}
        if sfx:
            self.data["sfx"] = sfx
        else:
            self.data.pop("sfx", None)
        self._snapshot()
        self._draft_save.poke()

    def _clear_sfx(self) -> None:
        self._loading = True
        for row in self._sfx_rows.values():
            row.setText("")
        self._loading = False
        self._commit_sfx()


    def _tab_code(self) -> QWidget:
        from qfluentwidgets import CaptionLabel, ListWidget, PlainTextEdit, PushButton
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(CaptionLabel("Rules and icon overrides"))
        self._rule_list = ListWidget()
        self._rule_list.setFixedHeight(150)
        d = PushButton("Delete selected")
        d.clicked.connect(self._delete_rule)
        lay.addWidget(self._rule_list)
        lay.addWidget(d)
        lay.addWidget(CaptionLabel("Raw QSS added to the whole app"))
        self._raw = PlainTextEdit()
        self._raw.setFixedHeight(120)
        self._raw.textChanged.connect(lambda: self._setkey("qss", self._raw.toPlainText()))
        lay.addWidget(self._raw)
        lay.addWidget(CaptionLabel("theme.json (read-only preview)"))
        self._json_view = PlainTextEdit()
        self._json_view.setReadOnly(True)
        lay.addWidget(self._json_view, 1)
        return w

    def _refresh_code(self) -> None:
        if "code" not in self._dirty:
            return
        self._dirty.discard("code")
        self._rule_list.clear()
        for r in self.data["rules"]:
            self._rule_list.addItem(QListWidgetItem(f'{r["selector"]}{r.get("state", "")}  {{ {r["css"]} }}'))
        for i in self.data["widget_icons"]:
            self._rule_list.addItem(QListWidgetItem(f'icon  {i["match"]}  →  {i["spec"].get("value")}'))
        self._json_view.setPlainText(json.dumps(self.data, indent=2, ensure_ascii=False))

    def _delete_rule(self) -> None:
        row, nr = self._rule_list.currentRow(), len(self.data["rules"])
        if row < 0:
            return
        if row < nr:
            del self.data["rules"][row]
        else:
            del self.data["widget_icons"][row - nr]
        self._dirty.add("code")
        self._refresh_code()
        self._load_rule()
        self._changed(full=False)

    def _setkey(self, key, value) -> None:
        if not self._loading:
            self.data[key] = value
            self._changed()


    def _preview_full(self) -> None:
        if self._compare:
            return
        try:
            os.makedirs(self.workdir, exist_ok=True)
            warns = manager.preview(self.data, self.workdir)
            self._status.setText("⚠ " + "; ".join(warns[:2]) if warns else "Live preview — changes apply instantly")
        except Exception as exc:
            self._status.setText(f"Preview error: {exc}")
        if self._stack.currentIndex() == 1:
            self._refresh_palette()
        elif self._stack.currentIndex() == len(_TABS) - 1:
            self._refresh_code()

    def _preview_light(self) -> None:
        if self._compare:
            return
        try:
            manager.preview_light(self.data, self.workdir)
        except Exception as exc:
            self._status.setText(f"Preview error: {exc}")

    def _toggle_compare(self, on: bool) -> None:
        self._compare = on
        if on:
            manager.set_active_preset(self._restore)
            self._status.setText("Showing the ORIGINAL theme — toggle again to resume editing")
        else:
            self._preview_full()


    def _mine(self, w) -> bool:
        while w is not None:
            if w is self or isinstance(w, _PickOverlay):
                return True
            w = w.parent()
        return False

    def _set_picking(self, on: bool) -> None:
        for o in self._overlays:
            o.hide()
            o.deleteLater()
        self._overlays = []
        self._picking = False
        self._pick_btn.setText("Pick an element")
        if not on:
            return
        self._end_flash()
        for top in QApplication.topLevelWidgets():
            if (top.isVisible() and top.isWindow() and not self._mine(top) and top.width() > 80 and top.height() > 40
                    and top.windowType() not in (Qt.WindowType.ToolTip, Qt.WindowType.SplashScreen)):
                ov = _PickOverlay(top, self)
                ov.picked.connect(self._on_picked)
                ov.cancelled.connect(lambda: self._set_picking(False))
                self._overlays.append(ov)
        self._picking = bool(self._overlays)
        self._pick_btn.setText("Click any element…  (Esc or right-click cancels)" if self._picking else "Pick an element")

    def _on_picked(self, w) -> None:
        self._set_picking(False)
        try:
            self._set_target(w)
            self._flash()
        except Exception as exc:
            _log.exception("theme maker: selecting element failed")
            self._status.setText(f"Selected {w.metaObject().className()}, but the editor failed: {exc}")

    def _end_flash(self) -> None:
        if self._flash_ov is not None:
            self._flash_ov.hide()
            self._flash_ov.deleteLater()
            self._flash_ov = None

    def _flash(self) -> None:
        self._end_flash()
        w = self.target
        if w is not None and shiboken6.isValid(w) and w.isVisible():
            self._flash_ov = _PickOverlay(w.window(), self, flash=w)
            QTimer.singleShot(1000, self._end_flash)

    def _slot_of(self, w) -> Optional[str]:
        chrome = _ACTIVE_CHROME.get("chrome")
        slots = getattr(chrome, "_nav_slots", None) or {}
        panel = getattr(getattr(w.window(), "navigationInterface", None), "panel", None)
        for route, item in (getattr(panel, "items", None) or {}).items():
            btn = getattr(item, "widget", item)
            try:
                if btn is w or btn.isAncestorOf(w):
                    s = slots.get(route)
                    return s[0] if s else None
            except (RuntimeError, AttributeError):
                continue
        return None

    def _set_target(self, w) -> None:
        self.target = w
        cls = w.metaObject().className()
        self._slot = self._slot_of(w)
        self._info.setText(f"<b>{cls}</b>" + (f"  #{w.objectName()}" if w.objectName() else "  (no object name)")
                           + (f"<br>Icon slot: <b>{self._slot}</b>" if self._slot else ""))
        cands = ([f"#{w.objectName()}"] if w.objectName() else []) + [cls]
        a = w.parent()
        while a is not None and not a.objectName():
            a = a.parent()
        if a is not None:
            cands.append(f"#{a.objectName()} {cls}")
        self._loading = True
        self._sel.clear()
        self._sel.addItems(cands)
        self._loading = False
        self._icon_btn.setVisible(bool(self._slot) or hasattr(w, "setIcon"))
        self._icon_btn.setText("Change sidebar icon…" if self._slot else "Change icon…")
        self._fill_hierarchy()
        self._goto("element")
        self._load_rule()

    def _fill_hierarchy(self) -> None:
        w, chain, a = self.target, [], self.target.parent()
        while a is not None and len(chain) < 8:
            chain.append(a)
            a = a.parent()
        kids = [c for c in w.children() if hasattr(c, "isVisible") and c.isVisible()][:30]
        self._hier = list(reversed(chain)) + [w] + kids
        self._hier_list.clear()
        base = len(chain)
        for i, o in enumerate(self._hier):
            depth = i if i <= base else base + 1
            mark = "●  " if o is w else ""
            self._hier_list.addItem(QListWidgetItem("    " * min(depth, 6) + mark + o.metaObject().className()
                                                    + (f"#{o.objectName()}" if o.objectName() else "")))
        self._hier_list.setCurrentRow(base)

    def _pick_hier(self, row: int) -> None:
        if 0 <= row < len(self._hier) and shiboken6.isValid(self._hier[row]) and hasattr(self._hier[row], "isVisible"):
            self._set_target(self._hier[row])
            self._flash()

    def _select_parent(self) -> None:
        p = self.target.parent() if self.target is not None and shiboken6.isValid(self.target) else None
        while p is not None and not hasattr(p, "isVisible"):
            p = p.parent()
        if p is not None:
            self._set_target(p)
            self._flash()


    def _rule_key(self):
        return self._sel.currentText(), _STATES[max(0, self._state.currentIndex())]

    def _find_rule(self):
        sel, state = self._rule_key()
        return next((r for r in self.data["rules"] if r["selector"] == sel and r.get("state", "") == state), None)

    def _load_rule(self) -> None:
        if self._loading:
            return
        rule = self._find_rule()
        props = _css_to_dict(rule["css"]) if rule else {}
        hints = {}
        if self.target is not None and shiboken6.isValid(self.target):
            pal, f = self.target.palette(), self.target.font()
            px = f.pixelSize() if f.pixelSize() > 0 else round(f.pointSizeF() * 96 / 72)
            hints = {"color": pal.windowText().color().name(), "background-color": pal.window().color().name(),
                     "font-family": f.family(), "font-size": f"{px}px"}
        self._loading = True
        for prop, row in self._edits.items():
            row.setText(props.pop(prop, ""))
            h = hints.get(prop)
            row.hint(h or "inherit", h if prop in ("color", "background-color") else None)
        self._extra.setPlainText("\n".join(f"{k}: {v}" for k, v in props.items()))
        self._loading = False

    def _collect(self) -> dict:
        props = {}
        for prop, row in self._edits.items():
            v = row.text()
            if not v:
                continue
            if prop.endswith("color") and not _valid_color(v):
                continue
            props[prop] = v + "px" if re.fullmatch(r"-?\d+(\.\d+)?", v) and prop != "font-weight" else v
        props.update(_css_to_dict(self._extra.toPlainText()))
        return props

    def _commit_rule(self) -> None:
        if self._loading or not self._sel.currentText():
            return
        props = self._collect()
        sel, state = self._rule_key()
        rules = self.data["rules"]
        rules[:] = [r for r in rules if not (r["selector"] == sel and r.get("state", "") == state)]
        if props:
            rules.append({"selector": sel, "state": state, "css": " ".join(f"{k}: {v};" for k, v in props.items())})
        self._changed(full=False)

    def _apply_quick(self, props: dict) -> None:
        if not self._sel.currentText():
            self._status.setText("Pick an element first")
            return
        self._loading = True
        extra = _css_to_dict(self._extra.toPlainText())
        for k, v in props.items():
            if k in self._edits:
                self._edits[k].setText(v)
            else:
                extra[k] = v
        self._extra.setPlainText("\n".join(f"{k}: {v}" for k, v in extra.items()))
        self._loading = False
        self._commit_rule()

    def _copy_style(self) -> None:
        self._clip = self._collect()
        self._status.setText(f"Copied {len(self._clip)} properties")

    def _paste_style(self) -> None:
        if self._clip:
            self._apply_quick(self._clip)

    def _clear_rule(self) -> None:
        self._loading = True
        for row in self._edits.values():
            row.setText("")
        self._extra.clear()
        self._loading = False
        self._commit_rule()

    def _pick_icon(self) -> None:
        dlg = _IconPicker(self)
        if not dlg.exec():
            return
        if self._slot:
            icons = self.data.setdefault("icons", {})
            if dlg.spec is not None:
                icons[self._slot] = {"image": dlg.spec["value"], "crop": True} if dlg.spec["type"] == "image" else dlg.spec["value"]
            else:
                icons.pop(self._slot, None)
            self._fill_slots()
            return self._changed()
        sel = self._sel.currentText()
        if not sel:
            return
        lst = self.data["widget_icons"]
        lst[:] = [i for i in lst if i["match"] != sel]
        if dlg.spec is not None:
            lst.append({"match": sel, "spec": dlg.spec})
        self._changed(full=False)


    def _toast(self, text: str, ok: bool = True) -> None:
        self._status.setText(text)
        with suppress(Exception):
            from qfluentwidgets import InfoBar, InfoBarPosition
            (InfoBar.success if ok else InfoBar.error)("Theme Maker", text, duration=2600, position=InfoBarPosition.TOP, parent=self)

    def _pack(self) -> dict:
        out = json.loads(json.dumps(self.data))
        out["format_version"] = APP_SERIES
        out["id"] = tid = _slug(out.get("label", "my-theme"))
        assets = os.path.join(_themes_dir(), tid, "assets")
        os.makedirs(assets, exist_ok=True)

        def grab(p):
            if not isinstance(p, str) or not os.path.isabs(p) or not os.path.isfile(p):
                return p
            dest = os.path.join(assets, os.path.basename(p))
            if os.path.abspath(dest) != os.path.abspath(p):
                shutil.copy2(p, dest)
            return "assets/" + os.path.basename(p)
        bg = out.get("background")
        if isinstance(bg, dict):
            bg["file"], bg["image"] = grab(bg.get("file")), grab(bg.get("image"))
        out["font_paths"] = [grab(p) for p in out.get("font_paths", [])]
        for s in out.get("icons", {}).values():
            if isinstance(s, dict):
                s["image"] = grab(s.get("image"))
        for i in out.get("widget_icons", []):
            if i["spec"].get("type") == "image":
                i["spec"]["value"] = grab(i["spec"]["value"])
        sfx = out.get("sfx")
        if isinstance(sfx, dict):
            out["sfx"] = {k: grab(v) for k, v in sfx.items() if isinstance(v, str) and v.strip()}
            if not out["sfx"]:
                out.pop("sfx", None)
        return out

    def _save(self) -> None:
        try:
            data = self._pack()
            folder = os.path.join(_themes_dir(), data["id"])
            with open(os.path.join(folder, "theme.json"), "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            return self._toast(f"Save failed: {exc}", False)
        self._saved = True
        manager.presets.clear_draft()
        manager.reload_custom_presets()
        manager.activate(data["id"])
        with suppress(Exception):
            from src.core.config import settings, save_settings
            settings.theme_preset = data["id"]
            save_settings(settings)
        with suppress(OSError):
            os.remove(self._draft_path)
        self._draft_save.cancel()
        self.workdir = folder
        self._toast(f"Saved “{data['label']}” — it is now your active theme")

    def _export(self) -> None:
        self._save()
        tid = _slug(self.data.get("label", "my-theme"))
        path, _ = QFileDialog.getSaveFileName(self, "Export theme", f"{tid}.zip", "Theme package (*.zip)")
        if path:
            shutil.make_archive(path[:-4] if path.lower().endswith(".zip") else path, "zip", os.path.join(_themes_dir(), tid))
            self._toast(f"Exported → {path}")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import theme", "", "Theme package (*.zip)")
        if not path:
            return
        try:
            with zipfile.ZipFile(path) as z:
                if "theme.json" not in z.namelist():
                    raise ValueError("package has no theme.json")
                dest = os.path.abspath(os.path.join(_themes_dir(), _slug(os.path.splitext(os.path.basename(path))[0])))
                for m in z.namelist():
                    if os.path.commonpath([dest, os.path.abspath(os.path.join(dest, m))]) != dest:
                        raise ValueError("unsafe path in package")
                z.extractall(dest)
            manager.reload_custom_presets()
            self._toast(f"Imported → {os.path.basename(dest)}")
        except Exception as exc:
            self._toast(f"Import failed: {exc}", False)

    def _edit_saved(self) -> None:
        custom = [p for p in manager.presets.all().values() if p.dir and p.id != "__draft__"]
        if not custom:
            return self._toast("No saved custom themes yet", False)
        labels = [p.label for p in custom]
        choice, ok = QInputDialog.getItem(self, "Open saved theme", "Theme", labels, 0, False)
        if not ok:
            return
        preset = custom[labels.index(choice)]
        raw = _read_json(os.path.join(preset.dir, "theme.json"))
        if isinstance(raw, dict):
            self.workdir = preset.dir
            self._load_data(raw)
            self._snapshot()

    def _new(self) -> None:
        self._init_data()
        self._load_data(self.data)
        self._snapshot()

    def closeEvent(self, event) -> None:
        self._set_picking(False)
        self._end_flash()
        self._draft_save.flush()
        ThemeMaker._instance = None
        manager.end_preview(manager.active_preset_id() if self._saved else self._restore)
        super().closeEvent(event)


def open_theme_maker(parent=None) -> ThemeMaker:
    if ThemeMaker._instance is None:
        ThemeMaker._instance = ThemeMaker(parent)
    ThemeMaker._instance.show()
    ThemeMaker._instance.raise_()
    return ThemeMaker._instance
