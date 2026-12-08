"""Dark theme: color tokens, application palette and stylesheet."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication

ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons"

BG = "#0f1012"
PANEL = "#141518"
CARD = "#1a1b1f"
CARD_HOVER = "#202227"
INPUT = "#111215"
BORDER = "#26282d"
BORDER_STRONG = "#34373e"
TEXT = "#e8e9ec"
TEXT_MUTED = "#8e939c"
TEXT_DIM = "#5f636b"
ACCENT = "#7385ff"
ACCENT_HOVER = "#8796ff"
ACCENT_PRESSED = "#6274f0"
ACCENT_SOFT = "rgba(115, 133, 255, 0.14)"
SUCCESS = "#4cc38a"
WARNING = "#e5b454"
DANGER = "#ef6461"


def icon(name: str) -> QIcon:
    return QIcon(str(ICON_DIR / f"{name}.svg"))


def icon_path(name: str) -> str:
    return (ICON_DIR / f"{name}.svg").as_posix()


def _stylesheet() -> str:
    chevron = icon_path("chevron-down")
    check = icon_path("check")
    return f"""
* {{ outline: none; }}
QWidget {{ color: {TEXT}; font-size: 13px; }}
QMainWindow, #Root {{ background: {BG}; }}
QToolTip {{ background: {CARD_HOVER}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; padding: 5px 8px; border-radius: 6px; }}

/* Header */
#Header {{ background: {BG}; border-bottom: 1px solid {BORDER}; }}
#AppName {{ font-size: 17px; font-weight: 600; letter-spacing: 0.2px; }}
#AppTagline {{ color: {TEXT_MUTED}; font-size: 12px; }}

/* Panels and cards */
#SidePanel {{ background: {PANEL}; border-right: 1px solid {BORDER}; }}
#SidePanel QScrollArea, #SideScrollContent {{ background: {PANEL}; border: none; }}
#Card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}
#SectionTitle {{ color: {TEXT_MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 0.8px; }}
#FieldLabel {{ color: {TEXT_MUTED}; font-size: 12px; }}
#Hint {{ color: {TEXT_DIM}; font-size: 11.5px; }}
#Warning {{ color: {WARNING}; font-size: 11.5px; }}
#Error {{ color: {DANGER}; font-size: 12px; }}
#ValueLabel {{ color: {TEXT}; font-size: 12px; font-weight: 600; }}
#BigValue {{ color: {TEXT}; font-size: 22px; font-weight: 600; }}
#BigUnit {{ color: {TEXT_MUTED}; font-size: 12px; }}

/* Drop zone */
#DropZone {{ background: {CARD}; border: 1.5px dashed {BORDER_STRONG}; border-radius: 12px; }}
#DropZone[dragActive="true"] {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; }}
#DropZone:hover {{ border-color: #474b54; }}
#DropTitle {{ font-size: 14px; font-weight: 600; }}

/* Buttons */
QPushButton {{
    background: {CARD_HOVER}; border: 1px solid {BORDER_STRONG}; border-radius: 7px;
    padding: 6px 14px; color: {TEXT};
}}
QPushButton:hover {{ background: #272a30; border-color: #41454d; }}
QPushButton:pressed {{ background: #1c1e22; }}
QPushButton:disabled {{ color: {TEXT_DIM}; background: {CARD}; border-color: {BORDER}; }}
QPushButton#Primary {{
    background: {ACCENT}; border: 1px solid {ACCENT}; color: white; font-weight: 600; padding: 9px 22px;
}}
QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#Primary:pressed {{ background: {ACCENT_PRESSED}; }}
QPushButton#Primary:disabled {{ background: #2b2f45; border-color: #2b2f45; color: #7d83a3; }}
QPushButton#Danger {{ color: {DANGER}; }}
QPushButton#Danger:hover {{ border-color: {DANGER}; }}
QPushButton#Ghost, QToolButton#Ghost {{ background: transparent; border: 1px solid transparent; color: {TEXT_MUTED}; padding: 5px 9px; border-radius: 7px; }}
QPushButton#Ghost:hover, QToolButton#Ghost:hover {{ background: {CARD_HOVER}; color: {TEXT}; }}
QPushButton#Link {{ background: transparent; border: none; color: {ACCENT}; padding: 0; font-weight: 600; }}
QPushButton#Link:hover {{ color: {ACCENT_HOVER}; text-decoration: underline; }}
QPushButton#Chip {{ background: {INPUT}; border: 1px solid {BORDER}; border-radius: 9px; padding: 3px 0px; font-size: 12px; color: {TEXT_MUTED}; min-width: 38px; min-height: 18px; }}
QPushButton#Chip:hover {{ border-color: {BORDER_STRONG}; color: {TEXT}; }}
QPushButton#Chip:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {TEXT}; }}

/* Segmented control */
#Segmented {{ background: {INPUT}; border: 1px solid {BORDER}; border-radius: 9px; }}
#Segmented QPushButton {{ background: transparent; border: none; border-radius: 7px; padding: 8px 10px; color: {TEXT_MUTED}; font-weight: 600; }}
#Segmented QPushButton:hover {{ color: {TEXT}; }}
#Segmented QPushButton:checked {{ background: {CARD_HOVER}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; }}

/* Inputs */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {INPUT}; border: 1px solid {BORDER}; border-radius: 7px; padding: 5px 8px;
    selection-background-color: {ACCENT}; min-height: 18px;
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {BORDER_STRONG}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit[invalid="true"] {{ border-color: {DANGER}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {TEXT_DIM}; }}
QLineEdit:read-only {{ color: {TEXT_MUTED}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {CARD_HOVER}; border: 1px solid {BORDER_STRONG}; border-radius: 7px; padding: 4px;
    selection-background-color: {ACCENT_SOFT}; selection-color: {TEXT};
}}
QCheckBox, QRadioButton {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {BORDER_STRONG}; background: {INPUT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{check}"); }}
QRadioButton::indicator {{ width: 15px; height: 15px; border-radius: 8px; border: 1px solid {BORDER_STRONG}; background: {INPUT}; }}
QRadioButton::indicator:checked {{ background: {INPUT}; border: 5px solid {ACCENT}; width: 7px; height: 7px; }}

/* Sliders */
QSlider::groove:horizontal {{ height: 4px; background: {BORDER_STRONG}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: #f2f3f5; border: none; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{ background: white; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }}
QSlider::sub-page:horizontal:disabled {{ background: #3a3d55; }}
QSlider::handle:horizontal:disabled {{ background: {TEXT_DIM}; }}

/* Progress */
QProgressBar {{ background: {INPUT}; border: 1px solid {BORDER}; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

/* Tabs */
QTabWidget::pane {{ border: none; background: transparent; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{
    background: transparent; color: {TEXT_MUTED}; padding: 7px 14px; margin-right: 4px;
    border: none; border-bottom: 2px solid transparent; font-weight: 600;
}}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom-color: {ACCENT}; }}
QTabBar::tab:disabled {{ color: {TEXT_DIM}; }}

/* Preview surfaces */
#Stage {{ background: #0a0a0c; border: 1px solid {BORDER}; border-radius: 10px; }}
#StageCaption {{ color: {TEXT_MUTED}; font-size: 11.5px; }}
QListView#Gallery {{ background: #0a0a0c; border: 1px solid {BORDER}; border-radius: 10px; padding: 8px; }}
QListView#Gallery::item {{ border-radius: 6px; padding: 4px; color: {TEXT_MUTED}; }}
QListView#Gallery::item:hover {{ background: {CARD_HOVER}; }}
QListView#Gallery::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}

/* Stats */
#StatTile {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 9px; }}
#StatLabel {{ color: {TEXT_MUTED}; font-size: 11px; }}
#StatValue {{ color: {TEXT}; font-size: 14px; font-weight: 600; }}

/* Scrollbars */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER_STRONG}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #4a4e57; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BORDER_STRONG}; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: {BORDER}; }}
QDialog {{ background: {PANEL}; }}
QMessageBox {{ background: {PANEL}; }}
QMenu {{ background: {CARD_HOVER}; border: 1px solid {BORDER_STRONG}; padding: 4px; border-radius: 7px; }}
QMenu::item {{ padding: 6px 16px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")  # Consistent rendering of styled widgets on every OS
    palette = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, BG),
        (QPalette.ColorRole.WindowText, TEXT),
        (QPalette.ColorRole.Base, INPUT),
        (QPalette.ColorRole.AlternateBase, CARD),
        (QPalette.ColorRole.Text, TEXT),
        (QPalette.ColorRole.Button, CARD_HOVER),
        (QPalette.ColorRole.ButtonText, TEXT),
        (QPalette.ColorRole.Highlight, ACCENT),
        (QPalette.ColorRole.HighlightedText, "#ffffff"),
        (QPalette.ColorRole.ToolTipBase, CARD_HOVER),
        (QPalette.ColorRole.ToolTipText, TEXT),
        (QPalette.ColorRole.PlaceholderText, TEXT_DIM),
        (QPalette.ColorRole.Link, ACCENT),
    ):
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(TEXT_DIM))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(TEXT_DIM))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(TEXT_DIM))
    app.setPalette(palette)
    font = QFont(app.font())
    font.setPointSizeF(max(font.pointSizeF(), 10))
    app.setFont(font)
    app.setStyleSheet(_stylesheet())
