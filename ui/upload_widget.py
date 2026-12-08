"""Drag-and-drop area and the selected video's details."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from core.video_info import VideoInfo
from ui.theme import icon
from ui.widgets import label, repolish
from utils.file_utils import format_bytes, format_duration
from utils.validators import SUPPORTED_EXTENSIONS

FILE_FILTER = "MP4 videos (" + " ".join(f"*{ext}" for ext in sorted(SUPPORTED_EXTENSIONS)) + ");;All files (*)"


def first_local_file(event: QDragEnterEvent | QDropEvent) -> Path | None:
    mime = event.mimeData()
    if not mime.hasUrls():
        return None
    for url in mime.urls():
        if url.isLocalFile():
            return Path(url.toLocalFile())
    return None


class _DropZone(QFrame):
    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("DropZone")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(170)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(6)
        art = QLabel()
        art.setPixmap(icon("upload").pixmap(QSize(44, 44)))
        art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(art)
        self.title = label("Drop an MP4 video here", "DropTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title)
        self.subtitle = label("or click to browse · H.264 and H.265 supported", "Hint")
        self.subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.subtitle)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        repolish(self)

    def show_loading(self, name: str) -> None:
        self.title.setText("Reading video…")
        self.subtitle.setText(name)

    def reset_text(self) -> None:
        self.title.setText("Drop an MP4 video here")
        self.subtitle.setText("or click to browse · H.264 and H.265 supported")


class _InfoCard(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.thumb = QLabel()
        self.thumb.setFixedSize(112, 63)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setStyleSheet("background:#0a0a0c; border-radius:6px;")
        top.addWidget(self.thumb)
        names = QVBoxLayout()
        names.setSpacing(3)
        self.name = label("", "ValueLabel")
        self.name.setWordWrap(True)
        self.name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path = label("", "Hint")
        self.path.setWordWrap(True)
        names.addWidget(self.name)
        names.addWidget(self.path)
        names.addStretch()
        top.addLayout(names, 1)
        layout.addLayout(top)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        self.fields: dict[str, QLabel] = {}
        for index, key in enumerate(("Duration", "Resolution", "Frame rate", "File size", "Codec", "Audio")):
            row, col = divmod(index, 2)
            grid.addWidget(label(key, "FieldLabel"), row, col * 2)
            value = label("", "ValueLabel")
            self.fields[key] = value
            grid.addWidget(value, row, col * 2 + 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        layout.addLayout(grid)

        self.notice = label("", "Warning", wrap=True)
        self.notice.hide()
        layout.addWidget(self.notice)

        buttons = QHBoxLayout()
        self.replace_button = QPushButton("Replace…")
        self.remove_button = QPushButton("Remove")
        self.remove_button.setObjectName("Danger")
        for button in (self.replace_button, self.remove_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        buttons.addWidget(self.replace_button)
        buttons.addWidget(self.remove_button)
        buttons.addStretch()
        layout.addLayout(buttons)

    def set_video(self, info: VideoInfo) -> None:
        self.name.setText(info.path.name)
        self.path.setText(str(info.path.parent))
        self.path.setToolTip(str(info.path))
        fps = f"{info.fps:.3f}".rstrip("0").rstrip(".") + " fps" if info.fps else "unknown"
        if info.is_variable_frame_rate:
            fps += " (variable)"
        self.fields["Duration"].setText(format_duration(info.duration))
        self.fields["Resolution"].setText(f"{info.width} × {info.height}")
        self.fields["Frame rate"].setText(fps)
        self.fields["File size"].setText(format_bytes(info.file_size))
        self.fields["Codec"].setText(info.codec.upper())
        self.fields["Audio"].setText("Yes (removed)" if info.has_audio else "None")
        notes = []
        if info.is_hdr:
            notes.append(
                "HDR video: FrameConvert converts colors directly without tone mapping, "
                "so bright HDR highlights may look flat or washed out."
            )
        self.notice.setText("\n".join(notes))
        self.notice.setVisible(bool(notes))
        self.thumb.clear()
        self.thumb.setText("…")

    def set_thumbnail(self, pixmap: QPixmap) -> None:
        self.thumb.setPixmap(
            pixmap.scaled(self.thumb.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )


class UploadWidget(QWidget):
    """Emits ``file_chosen`` for browsed or dropped files and ``remove_requested``."""

    file_chosen = Signal(Path)
    remove_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._last_dir = str(Path.home())
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self.drop_zone = _DropZone()
        self.info_card = _InfoCard()
        self._stack.addWidget(self.drop_zone)
        self._stack.addWidget(self.info_card)
        self.drop_zone.clicked.connect(self.browse)
        self.info_card.replace_button.clicked.connect(self.browse)
        self.info_card.remove_button.clicked.connect(self.remove_requested)

    def browse(self) -> None:
        if not self.isEnabled():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose an MP4 video", self._last_dir, FILE_FILTER)
        if path:
            self._last_dir = str(Path(path).parent)
            self.file_chosen.emit(Path(path))

    def show_loading(self, path: Path) -> None:
        self._stack.setCurrentWidget(self.drop_zone)
        self.drop_zone.show_loading(path.name)

    def show_video(self, info: VideoInfo) -> None:
        self._last_dir = str(info.path.parent)
        self.info_card.set_video(info)
        self._stack.setCurrentWidget(self.info_card)

    def set_thumbnail(self, pixmap: QPixmap) -> None:
        self.info_card.set_thumbnail(pixmap)

    def clear(self) -> None:
        self.drop_zone.reset_text()
        self._stack.setCurrentWidget(self.drop_zone)

    # -- drag and drop ------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.isEnabled() and first_local_file(event):
            event.acceptProposedAction()
            self.drop_zone.set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.drop_zone.set_drag_active(False)

    def dropEvent(self, event: QDropEvent) -> None:
        self.drop_zone.set_drag_active(False)
        path = first_local_file(event)
        if path:
            event.acceptProposedAction()
            self.file_chosen.emit(path)
