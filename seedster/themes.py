"""Colour themes.  Each theme is eight colours; the stylesheet is generated."""
from __future__ import annotations

THEMES: dict[str, dict[str, str]] = {
    "Lime Dark": dict(bg="#12140f", bg2="#0d2b2a", panel="#1a1d14", card="#22271a", text="#e9f0dc",
                      muted="#8f9a7e", accent="#a6e22e", on_accent="#0f1405", border="#2f3623"),
    "Midnight": dict(bg="#0e1018", bg2="#2b1245", panel="#151826", card="#1d2133", text="#e6e9f5",
                     muted="#8a90aa", accent="#7c8cff", on_accent="#0b0d18", border="#2a2f48"),
    "Ocean": dict(bg="#0a1620", bg2="#083a40", panel="#0f2130", card="#163043", text="#e3f1f8",
                  muted="#84a3b5", accent="#2ec4e6", on_accent="#04141c", border="#1f3d52"),
    "Sunset": dict(bg="#1a1210", bg2="#3d1530", panel="#241915", card="#2f211c", text="#f6e9e1",
                   muted="#b39a8d", accent="#ff7a45", on_accent="#1c0c05", border="#45302a"),
    "Rose": dict(bg="#170f14", bg2="#2e1038", panel="#21151c", card="#2c1b25", text="#f8e8ef",
                 muted="#b896a6", accent="#ff5fa2", on_accent="#1d0713", border="#43283a"),
    "Hacker": dict(bg="#000000", bg2="#00280f", panel="#07110a", card="#0d1b11", text="#b6ffc8",
                   muted="#4f9a64", accent="#00ff66", on_accent="#001a0a", border="#0f3a1c"),
    "Classic": dict(bg="#e8edf4", bg2="#f6e7d6", panel="#ffffff", card="#d9e3f0", text="#18222f",
                    muted="#56667a", accent="#5aa31c", on_accent="#ffffff", border="#a7b8cc"),
    "Black Glass": dict(bg="#06080c", bg2="#3a1c0c", panel="#0b0f15", card="#151b26", text="#e9f0fa",
                        muted="#8a98ad", accent="#46c1ff", on_accent="#02131d", border="#2b3547", glass="1"),
    "Glass Lime": dict(bg="#06080a", bg2="#0c3a30", panel="#0b100d", card="#141d16", text="#eef7e6",
                       muted="#8ea388", accent="#b6f23c", on_accent="#0d1a02", border="#2b3a2a", glass="1"),
    "Light": dict(bg="#f4f6f0", bg2="#e1eff4", panel="#ffffff", card="#eef2e6", text="#1c2312",
                  muted="#6b7560", accent="#5e9c00", on_accent="#ffffff", border="#d5dcc8"),
    "Paper Mono": dict(bg="#f2f2f2", bg2="#e4e4f0", panel="#ffffff", card="#e9e9e9", text="#111111",
                       muted="#666666", accent="#111111", on_accent="#ffffff", border="#cfcfcf"),

    # ---- holiday themes: a split-colour backdrop with a gentle animation (Settings can switch the motion off)
    "Winter": dict(bg="#0b1830", bg2="#1d4a63", panel="#10223d", card="#183052", text="#eaf4ff", muted="#8fb0cc",
                   accent="#7fd3ff", on_accent="#04141f", border="#27456a", fx="snow", holiday="1"),
    "Christmas": dict(bg="#2a0a0e", bg2="#0b3322", panel="#341016", card="#451a20", text="#fff1e6", muted="#d1a79a",
                      accent="#ffd166", on_accent="#2a1500", border="#6a2a30", fx="christmas", holiday="1"),
    "Halloween": dict(bg="#160a22", bg2="#44200a", panel="#1f1030", card="#2b1842", text="#f6e8ff", muted="#b49ccc",
                      accent="#ff8a1f", on_accent="#1c0a00", border="#43275f", fx="halloween", holiday="1"),
    "Valentine": dict(bg="#2a0c1c", bg2="#4a1230", panel="#361226", card="#481a35", text="#ffeaf3", muted="#d3a0b8",
                      accent="#ff5fa2", on_accent="#2a0716", border="#6b2a4e", fx="hearts", holiday="1"),
    "New Year": dict(bg="#070b1c", bg2="#2a2208", panel="#0d1229", card="#161d3d", text="#fff8e0", muted="#a9a98a",
                     accent="#ffd34d", on_accent="#1e1600", border="#2c3566", fx="fireworks", holiday="1"),
    "Fourth of July": dict(bg="#0a1230", bg2="#3a0f18", panel="#101a3d", card="#18265a", text="#f2f6ff", muted="#9aa9d4",
                           accent="#ff4d5e", on_accent="#1f0307", border="#2a3a7a", fx="july", holiday="1"),
    "St Patrick's": dict(bg="#06220f", bg2="#2a2a06", panel="#0a2d15", card="#103b1d", text="#eafff0", muted="#8fc9a2",
                         accent="#5fe08a", on_accent="#03140a", border="#1b5a30", fx="clover", holiday="1"),
    "Autumn": dict(bg="#2a1409", bg2="#3a0f0f", panel="#35190d", card="#482412", text="#fff0e0", muted="#cfa98a",
                   accent="#ff9a3c", on_accent="#241000", border="#6a3a1e", fx="leaves", holiday="1"),
}

DEFAULT_THEME = "Black Glass"


def mix(a: str, b: str, weight: float) -> str:
    """Blend colour ``a`` over ``b`` (weight 0..1 of a); both are #rrggbb."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * weight + y * (1 - weight)):02x}" for x, y in zip(ca, cb))


def selection_color(t: dict[str, str]) -> str:
    """Soft tint of the accent, so normal text, checkboxes and bars stay readable on selected rows."""
    return mix(t["accent"], t["panel"], 0.32)


def _rgb(hex_: str) -> str:
    return ",".join(str(int(hex_[i:i + 2], 16)) for i in (1, 3, 5))


def glass_qss(t: dict[str, str]) -> str:
    """Clean smoked glass: very light, see-through panels, hairline bright edges, one soft accent glow."""
    a = t["accent"]
    ar = _rgb(a)
    edge = "rgba(255,255,255,38)"
    hair = "rgba(255,255,255,20)"
    pane = "rgba(0,0,0,70)"
    sheen = "qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,40), stop:1 rgba(255,255,255,8))"
    sheen_hi = "qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,64), stop:1 rgba(255,255,255,16))"
    selsolid = mix(a, "#0b0f15", 0.30)
    hi = mix(a, "#ffffff", 0.55)
    return f"""
/* ---- Glass ---- */
QMainWindow {{ background: transparent; }}
QWidget {{ background: transparent; color: {t['text']}; }}
QDialog, QMessageBox {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #161d29, stop:1 #07090d); }}
QWidget#glassroot {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(20,28,40,112),
    stop:0.5 rgba(8,11,17,138), stop:1 rgba(3,5,9,170)); }}
QMenuBar {{ background: transparent; border-bottom: 1px solid {hair}; }}
QMenuBar::item {{ padding: 5px 11px; border-radius: 6px; }}
QMenuBar::item:selected {{ background: {sheen}; }}
QMenu {{ background: #0c1017; border: 1px solid {edge}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ border-radius: 6px; }}
QMenu::item:selected {{ background: rgba({ar},60); color: {t['text']}; }}
QFrame#tophead {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,34), stop:1 rgba(255,255,255,4));
    border-bottom: 1px solid {edge}; }}
QListWidget#nav {{ background: transparent; border: none; }}
QListWidget#nav::item {{ border: 1px solid transparent; border-radius: 12px; margin: 6px 3px; padding: 4px 2px; color: {t['muted']}; }}
QListWidget#nav::item:hover {{ background: {sheen}; border: 1px solid {hair}; color: {t['text']}; }}
QListWidget#nav::item:selected {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,56),
    stop:1 rgba({ar},58)); border: 1px solid rgba({ar},190); color: {t['text']}; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{ background: {pane}; border: 1px solid {edge};
    border-radius: 11px; padding: 8px 12px; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 1px solid {a}; background: rgba(0,0,0,100); }}
QComboBox QAbstractItemView {{ background: #0c1017; border: 1px solid {edge}; border-radius: 8px; }}
QPushButton, QToolButton {{ background: {sheen}; border: 1px solid {edge}; border-radius: 11px; padding: 8px 18px; }}
QPushButton:hover, QToolButton:hover {{ border-color: rgba({ar},200); background: {sheen_hi}; }}
QPushButton:pressed {{ background: rgba(0,0,0,110); }}
QPushButton:disabled {{ color: {t['muted']}; }}
QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {hi}, stop:1 {a});
    color: {t['on_accent']}; border: 1px solid rgba(255,255,255,120); font-weight: 600; }}
QPushButton#primary:hover {{ border: 1px solid #ffffff; }}
QPushButton#primary:disabled {{ background: rgba(255,255,255,22); color: {t['muted']}; border: 1px solid {hair}; }}
QToolButton#action {{ background: transparent; border: 1px solid transparent; padding: 6px 12px; }}
QToolButton#action:hover {{ background: {sheen}; border: 1px solid {edge}; }}
QTableWidget, QTreeView, QTreeWidget {{ background: {pane}; alternate-background-color: rgba(255,255,255,7);
    border: 1px solid {edge}; border-radius: 12px; }}
QTableWidget::item:selected, QTableWidget::item:selected:!active {{ background: {selsolid}; color: {t['text']}; }}
QTreeView::item:selected, QTreeView::item:selected:!active {{ background: {selsolid}; color: {t['text']}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::down-arrow, QHeaderView::up-arrow {{ subcontrol-origin: padding; subcontrol-position: center right; right: 6px; width: 10px; height: 10px; }}
QHeaderView::section {{ background: transparent; color: {t['muted']}; border: none; border-bottom: 1px solid {edge};
    padding: 7px 8px; font-weight: 600; }}
QListWidget#filter {{ background: {pane}; border: 1px solid {edge}; border-top: none; border-bottom-left-radius: 10px;
    border-bottom-right-radius: 10px; }}
QListWidget#filter::item:selected {{ background: {selsolid}; color: {t['text']}; }}
QLabel#filterhead {{ background: {sheen}; border: 1px solid {edge}; color: {t['text']}; border-top-left-radius: 10px;
    border-top-right-radius: 10px; padding: 5px 10px; }}
QLabel#resulttab {{ background: {sheen}; border: 1px solid {edge}; border-bottom: none; border-top: 2px solid {a};
    border-top-left-radius: 9px; border-top-right-radius: 9px; }}
QLabel#banner {{ background: rgba(255,196,64,34); color: #ffd98a; border: 1px solid rgba(255,196,64,110);
    border-radius: 9px; padding: 6px 12px; font-weight: 500; }}
QStatusBar {{ background: transparent; border-top: 1px solid {hair}; }}
QProgressBar {{ background: rgba(0,0,0,100); border: 1px solid {edge}; border-radius: 8px; text-align: center; min-height: 14px; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {hi}, stop:1 {a}); border-radius: 7px; }}
QSplitter::handle {{ background: transparent; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: rgba(255,255,255,50); }}
QCheckBox::indicator, QTableView::indicator, QTreeView::indicator {{ background: rgba(0,0,0,110); border: 1px solid {edge}; }}
QCheckBox::indicator:checked, QTableView::indicator:checked, QTreeView::indicator:checked {{ background: {a}; border-color: {a}; }}
QToolTip {{ background: #0c1017; color: {t['text']}; border: 1px solid {edge}; border-radius: 6px; }}
QFrame#playbar {{ background: rgba(0,0,0,110); border-top: 1px solid rgba(255,255,255,38); }}
QFrame#videodock {{ background: rgba(0,0,0,70); border-left: 1px solid rgba(255,255,255,38); }}
"""



def modern_qss(t: dict[str, str]) -> str:
    """The shared 'modern app' look: sidebar navigation, soft cards, filled primary buttons. Applied last."""
    g = bool(t.get("glass"))
    ar = _rgb(t["accent"])
    side_bg = "rgba(0,0,0,84)" if g else f"rgba({_rgb(t['panel'])},168)"      # see-through, so the split colour shows
    edge = "rgba(255,255,255,30)" if g else t["border"]
    card = "rgba(255,255,255,12)" if g else mix(t["panel"], t["card"], 0.6)
    hover = "rgba(255,255,255,18)" if g else t["card"]
    pill = f"rgba({ar},46)" if g else mix(t["accent"], t["panel"], 0.22)
    return f"""
/* ---- Modern layout ---- */
QFrame#sidebar {{ background: {side_bg}; border: none; border-right: 1px solid {edge}; }}
QListWidget#nav {{ background: transparent; border: none; outline: none; font-size: 10.5pt; }}
QListWidget#nav::item {{ color: {t['muted']}; padding: 4px 12px; margin: 1px 4px; border: none;
    border-left: 3px solid transparent; border-radius: 9px; }}
QListWidget#nav::item:hover {{ background: {hover}; color: {t['text']}; border: none; border-left: 3px solid transparent; }}
QListWidget#nav::item:selected {{ background: {pill}; color: {t['text']}; border: none;
    border-left: 3px solid {t['accent']}; }}
QListWidget#chatview {{ border-radius: 10px; padding: 6px; }}
QListWidget#chatview::item {{ padding: 4px 6px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QFrame#queuepop {{ background: {"#0c1017" if g else t["panel"]}; border: 1px solid {edge}; border-radius: 12px; }}
QSplitter::handle {{ background: transparent; }}
{"QSpinBox::up-button, QSpinBox::down-button { width: 0; border: none; }" if g else ""}
QToolButton#action {{ background: {card}; border: 1px solid {edge}; border-radius: 11px; padding: 7px 11px;
    font-weight: 600; color: {t['text']}; }}
QToolButton#action:hover {{ background: {hover}; border-color: {t['accent']}; }}
QToolButton#action:disabled {{ color: {t['muted']}; background: transparent; }}
QToolButton#action[primary="true"] {{ background: {t['accent']}; color: {t['on_accent']}; border: 1px solid {t['accent']}; }}
QToolButton#action[primary="true"]:hover {{ border-color: {t['text']}; }}
QToolButton#action[primary="true"]:disabled {{ background: {card}; color: {t['muted']}; border-color: {edge}; }}
QPushButton#primary {{ border-radius: 11px; padding: 9px 20px; }}
QLineEdit, QSpinBox, QComboBox {{ border-radius: 12px; padding: 9px 14px; }}
QTableWidget, QTreeView, QTreeWidget {{ border-radius: 14px; }}
QTableWidget::item {{ padding: 4px 10px; }}
QListWidget#filter {{ border-radius: 0 0 12px 12px; }}
QLabel#filterhead {{ border-radius: 0; border-top-left-radius: 12px; border-top-right-radius: 12px; background: {card};
    border: 1px solid {edge}; border-bottom: none; font-weight: 600; }}
QLabel#resulttab {{ background: transparent; border: none; border-bottom: 2px solid {t['accent']};
    border-radius: 0; font-weight: 600; padding: 4px 2px; }}
QLabel#banner {{ background: rgba(255,196,64,{34 if g else 70}); color: {"#ffd98a" if g or t['bg'] < "#808080" else "#6b4600"};
    border: 1px solid rgba(255,196,64,110); border-radius: 12px; padding: 8px 14px; font-weight: 500; }}
QWidget#namebox, QWidget#controls {{ background: transparent; }}
QMenuBar {{ background: {"#0d1118" if g else t["panel"]}; border-bottom: 1px solid {edge}; }}
QStatusBar {{ background: {"#0b0e14" if g else t["panel"]}; }}
"""

def stylesheet(t: dict[str, str]) -> str:
    sel = selection_color(t)
    return f"""
* {{ font-family: "Segoe UI", sans-serif; font-size: 10pt; }}
QWidget {{ background: transparent; color: {t['text']}; }}
QMainWindow, QDialog {{ background: {t['bg']}; }}
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {t['muted']}; }}
QLabel#h1 {{ font-family: "Bahnschrift", "Segoe UI"; font-size: 16pt; font-weight: 600; }}
QLabel#filterhead, QLabel#resulttab, QListWidget#nav {{ font-family: "Bahnschrift", "Segoe UI"; }}
QHeaderView::section {{ font-family: "Bahnschrift", "Segoe UI"; }}
QFrame#sidebar {{ background: {t['panel']}; border-right: 1px solid {t['border']}; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px;
    padding: 7px 10px; selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {t['accent']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {t['panel']}; border: 1px solid {t['border']};
    selection-background-color: {t['accent']}; selection-color: {t['on_accent']}; }}
QPushButton {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 8px;
    padding: 7px 16px; }}
QPushButton:hover {{ border-color: {t['accent']}; }}
QPushButton:pressed {{ background: {t['border']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QToolButton {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 7px 14px; }}
QToolButton:hover {{ border-color: {t['accent']}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QMenu::indicator {{ width: 16px; height: 16px; border-radius: 4px; margin-left: 6px;
    border: 1px solid {t['muted']}; background: {t['panel']}; }}
QMenu::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; }}
QPushButton#primary {{ background: {t['accent']}; color: {t['on_accent']}; border: none;
    font-weight: 600; padding: 8px 22px; }}
QPushButton#primary:hover {{ border: 1px solid {t['text']}; }}
QPushButton#primary:disabled {{ background: {t['border']}; color: {t['muted']}; }}
QTableWidget {{ background: {t['panel']}; alternate-background-color: {t['bg']};
    border: 1px solid {t['border']}; border-radius: 8px; gridline-color: transparent;
    selection-background-color: {sel}; selection-color: {t['text']}; outline: none; }}
QTableWidget::item {{ padding: 4px 8px; border: none; }}
QTableWidget::item:selected, QTableWidget::item:selected:!active {{ background: {sel}; color: {t['text']}; }}
QTreeView, QTreeWidget {{ background: {t['panel']}; alternate-background-color: {t['bg']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 8px; outline: none;
    selection-background-color: {sel}; selection-color: {t['text']}; }}
QTreeView::item {{ padding: 5px 6px; border: none; }}
QTreeView::item:selected, QTreeView::item:selected:!active {{ background: {sel}; color: {t['text']}; }}
QTreeView::indicator {{ width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid {t['muted']}; background: {t['panel']}; }}
QTreeView::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; }}
QHeaderView::section {{ background: {t['card']}; color: {t['muted']}; border: none;
    border-bottom: 1px solid {t['border']}; padding: 7px 8px; font-weight: 600; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator, QTableView::indicator {{ width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid {t['muted']}; background: {t['panel']}; }}
QCheckBox::indicator:checked, QTableView::indicator:checked {{ background: {t['accent']};
    border-color: {t['accent']}; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 5px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; }}
QScrollBar::handle:horizontal {{ background: {t['border']}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QStatusBar {{ background: {t['panel']}; border-top: 1px solid {t['border']}; color: {t['muted']}; }}
QStatusBar QLabel {{ color: {t['muted']}; }}
QMenu {{ background: {t['panel']}; border: 1px solid {t['border']}; padding: 4px; }}
QMenu::item {{ padding: 7px 22px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['accent']}; color: {t['on_accent']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 8px; }}
QToolTip {{ background: {t['card']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 4px; }}
QMessageBox {{ background: {t['bg']}; }}
QListWidget#nav {{ background: {t['card']}; border: none; border-bottom: 1px solid {t['border']}; outline: none; }}
QListWidget#nav::item {{ border: 1px solid transparent; border-radius: 4px; margin: 4px 1px 0 1px; padding: 4px 2px; }}
QListWidget#nav::item:hover {{ background: {mix(t['panel'], t['card'], 0.55)}; border-color: {t['border']}; }}
QListWidget#nav::item:selected {{ background: {t['panel']}; color: {t['text']}; border: 1px solid {t['border']};
    border-bottom: none; border-top: 3px solid {t['accent']}; }}
QFrame#tophead {{ background: {t['card']}; border-bottom: 1px solid {t['border']}; }}
QLabel#filterhead {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {mix(t['accent'], t['panel'], 0.55)},
    stop:1 {mix(t['accent'], t['panel'], 0.30)}); color: {t['text']}; font-weight: 700; padding: 3px 8px;
    border: 1px solid {t['border']}; }}
QLabel#filterlabel {{ font-weight: 600; }}
QListWidget#filter {{ background: {t['panel']}; border: 1px solid {t['border']}; border-top: none; border-radius: 0;
    outline: none; }}
QListWidget#filter::item {{ padding: 3px 6px; }}
QListWidget#filter::item:selected {{ background: {sel}; color: {t['text']}; font-weight: 600; }}
QLabel#resulttab {{ background: {t['panel']}; border: 1px solid {t['border']}; border-bottom: none;
    border-top: 3px solid {t['accent']}; border-top-left-radius: 4px; border-top-right-radius: 4px;
    padding: 4px 12px; font-weight: 600; }}
QLabel#banner {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #ffd35c, stop:1 #f5ab1f);
    color: #3a2800; border: 1px solid #c98a10; padding: 5px 10px; font-weight: 600; }}
QToolButton#action {{ background: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 5px 12px; font-weight: 600; }}
QToolButton#action:hover {{ background: {t['card']}; border-color: {t['border']}; }}
QToolButton#action:disabled {{ color: {t['muted']}; }}
QSplitter::handle {{ background: {t['border']}; }}
QSplitter::handle:vertical {{ height: 4px; }}
QSplitter::handle:horizontal {{ width: 4px; }}
QMenuBar {{ background: {t['panel']}; border-bottom: 1px solid {t['border']}; }}
QMenuBar::item {{ padding: 4px 10px; background: transparent; }}
QMenuBar::item:selected {{ background: {t['card']}; }}

QFrame#playbar {{ background: {t['panel']}; border-top: 1px solid {t['border']}; }}
QWidget#videowin {{ background: #000000; }}
QFrame#videodock {{ background: {t['panel']}; border-left: 1px solid {t['border']}; }}
QListWidget#queue {{ background: transparent; border: 1px solid {t['border']}; border-radius: 8px; }}
QWidget#videoholder {{ background: #000000; }}
QLabel#trackname {{ font-family: "Bahnschrift", "Segoe UI"; font-size: 11pt; font-weight: 600; background: transparent; }}
QPushButton#ctl, QPushButton#ctlplay {{ background: transparent; border: none; border-radius: 16px; min-width: 32px; max-width: 32px;
    min-height: 32px; max-height: 32px; padding: 0; font-family: "Segoe UI Symbol", "Segoe UI"; font-size: 13pt; }}
QPushButton#ctl:hover {{ background: rgba(255,255,255,30); }}
QPushButton#ctl:disabled {{ color: {t['muted']}; }}
QPushButton#ctlplay {{ background: {t['accent']}; color: {t['on_accent']}; }}
QPushButton#ctlplay:hover {{ background: #ffffff; color: #000000; }}
QPushButton#ctltext {{ padding: 4px 10px; font-size: 9pt; border-radius: 12px; }}
QSlider::groove:horizontal {{ height: 4px; background: rgba(255,255,255,40); border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #ffffff; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }}
""" + (glass_qss(t) if t.get("glass") else "") + modern_qss(t)
