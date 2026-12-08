"""Application preferences (output folder, FFmpeg location, encoder choice)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from core.ffmpeg_manager import FFmpegError, detect_ffmpeg, set_custom_directory
from core.options import WebPBackend
from ui.widgets import Card, label
from utils.file_utils import default_output_dir, sanitize_filename_part


@dataclass
class AppPreferences:
    use_source_folder: bool = False
    output_dir: str = ""
    ffmpeg_dir: str = ""
    webp_backend: WebPBackend = WebPBackend.AUTO
    jpeg_prefix: str = "frame_"
    open_folder_after: bool = False

    @classmethod
    def load(cls, settings: QSettings) -> AppPreferences:
        def as_bool(value: object, default: bool) -> bool:
            if value is None:
                return default
            return value in (True, "true", "1", 1)

        try:
            backend = WebPBackend(settings.value("prefs/webp_backend", WebPBackend.AUTO.value))
        except ValueError:
            backend = WebPBackend.AUTO
        return cls(
            use_source_folder=as_bool(settings.value("prefs/use_source_folder"), False),
            output_dir=str(settings.value("prefs/output_dir", "") or ""),
            ffmpeg_dir=str(settings.value("prefs/ffmpeg_dir", "") or ""),
            webp_backend=backend,
            jpeg_prefix=str(settings.value("prefs/jpeg_prefix", "frame_") or "frame_"),
            open_folder_after=as_bool(settings.value("prefs/open_folder_after"), False),
        )

    def save(self, settings: QSettings) -> None:
        settings.setValue("prefs/use_source_folder", self.use_source_folder)
        settings.setValue("prefs/output_dir", self.output_dir)
        settings.setValue("prefs/ffmpeg_dir", self.ffmpeg_dir)
        settings.setValue("prefs/webp_backend", self.webp_backend.value)
        settings.setValue("prefs/jpeg_prefix", self.jpeg_prefix)
        settings.setValue("prefs/open_folder_after", self.open_folder_after)

    def default_output_dir(self, video_path: Path | None) -> Path:
        if self.use_source_folder and video_path:
            return video_path.parent
        return Path(self.output_dir).expanduser() if self.output_dir else default_output_dir()


class SettingsDialog(QDialog):
    def __init__(self, prefs: AppPreferences, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(560)
        self._prefs = prefs
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)
        layout.addWidget(label("Settings", "AppName"))

        # Output location
        output = Card("Default save location")
        self.same_folder = QRadioButton("Same folder as the source video")
        self.custom_folder = QRadioButton("This folder:")
        group = QButtonGroup(self)
        group.addButton(self.same_folder)
        group.addButton(self.custom_folder)
        output.body.addWidget(self.same_folder)
        row = QHBoxLayout()
        row.addWidget(self.custom_folder)
        self.folder_edit = QLineEdit(prefs.output_dir or str(default_output_dir()))
        row.addWidget(self.folder_edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_output)
        row.addWidget(browse)
        output.body.addLayout(row)
        (self.same_folder if prefs.use_source_folder else self.custom_folder).setChecked(True)
        self.open_after = QCheckBox("Open the output folder after each conversion")
        self.open_after.setChecked(prefs.open_folder_after)
        output.body.addWidget(self.open_after)
        layout.addWidget(output)

        # Files
        files = Card("JPEG file names")
        row = QHBoxLayout()
        row.addWidget(label("Prefix", "FieldLabel"))
        self.prefix_edit = QLineEdit(prefs.jpeg_prefix)
        self.prefix_edit.setMaxLength(40)
        row.addWidget(self.prefix_edit, 1)
        self.prefix_preview = label("", "Hint")
        row.addWidget(self.prefix_preview)
        files.body.addLayout(row)
        self.prefix_edit.textChanged.connect(self._update_prefix_preview)
        self._update_prefix_preview()
        layout.addWidget(files)

        # FFmpeg
        engine = Card("FFmpeg")
        row = QHBoxLayout()
        row.addWidget(label("Folder", "FieldLabel"))
        self.ffmpeg_edit = QLineEdit(prefs.ffmpeg_dir)
        self.ffmpeg_edit.setPlaceholderText("Automatic (PATH and common install locations)")
        row.addWidget(self.ffmpeg_edit, 1)
        browse_ffmpeg = QPushButton("Browse…")
        browse_ffmpeg.clicked.connect(self._browse_ffmpeg)
        row.addWidget(browse_ffmpeg)
        check = QPushButton("Check")
        check.clicked.connect(self._refresh_status)
        row.addWidget(check)
        engine.body.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(label("Animated WebP encoder", "FieldLabel"))
        row.addStretch()
        self.backend_combo = QComboBox()
        self.backend_combo.addItem("Automatic", WebPBackend.AUTO)
        self.backend_combo.addItem("FFmpeg libwebp", WebPBackend.FFMPEG)
        self.backend_combo.addItem("Pillow libwebp", WebPBackend.PILLOW)
        self.backend_combo.setCurrentIndex(max(0, self.backend_combo.findData(prefs.webp_backend)))
        row.addWidget(self.backend_combo)
        engine.body.addLayout(row)
        self.status = label("", "Hint", wrap=True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        engine.body.addWidget(self.status)
        layout.addWidget(engine)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("Primary")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        self._refresh_status()

    def _update_prefix_preview(self) -> None:
        prefix = sanitize_filename_part(self.prefix_edit.text()) or "frame_"
        self.prefix_preview.setText(f"→ {prefix}0001.jpg")

    def _browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Default save location", self.folder_edit.text())
        if folder:
            self.folder_edit.setText(folder)
            self.custom_folder.setChecked(True)

    def _browse_ffmpeg(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder containing ffmpeg and ffprobe", self.ffmpeg_edit.text())
        if folder:
            self.ffmpeg_edit.setText(folder)
            self._refresh_status()

    def _refresh_status(self) -> None:
        set_custom_directory(self.ffmpeg_edit.text().strip() or None)
        try:
            info = detect_ffmpeg()
        except FFmpegError as exc:
            self.status.setText(f"⚠ {exc}")
            self.status.setObjectName("Error")
        else:
            webp = (
                "FFmpeg's libwebp encoder is available."
                if info.has_libwebp_anim
                else "This FFmpeg build has no libwebp encoder; Automatic mode uses Pillow's libwebp instead."
            )
            self.status.setText(f"FFmpeg {info.version}\n{info.ffmpeg}\n{info.ffprobe}\n{webp}")
            self.status.setObjectName("Hint")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def preferences(self) -> AppPreferences:
        return AppPreferences(
            use_source_folder=self.same_folder.isChecked(),
            output_dir=self.folder_edit.text().strip(),
            ffmpeg_dir=self.ffmpeg_edit.text().strip(),
            webp_backend=self.backend_combo.currentData(),
            jpeg_prefix=sanitize_filename_part(self.prefix_edit.text()) or "frame_",
            open_folder_after=self.open_after.isChecked(),
        )

    def reject(self) -> None:
        set_custom_directory(self._prefs.ffmpeg_dir or None)  # Undo a trial "Check"
        super().reject()
