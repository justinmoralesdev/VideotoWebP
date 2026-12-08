"""Live conversion progress with a cancel button."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QPushButton, QVBoxLayout, QWidget

from core.converter_base import ConversionProgress
from ui.widgets import Card, label
from utils.file_utils import format_elapsed


class ProgressWidget(Card):
    cancel_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(None, parent)
        top = QHBoxLayout()
        self.status = label("Starting…", "ValueLabel")
        top.addWidget(self.status)
        top.addStretch()
        self.percent = label("0%", "ValueLabel")
        top.addWidget(self.percent)
        self.body.addLayout(top)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.body.addWidget(self.bar)

        bottom = QHBoxLayout()
        bottom.setSpacing(18)
        self.frames = label("Frames 0 / 0", "Hint")
        self.elapsed = label("Elapsed 0.0 s", "Hint")
        self.speed = label("Speed —", "Hint")
        for widget in (self.frames, self.elapsed, self.speed):
            bottom.addWidget(widget)
        bottom.addStretch()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self._on_cancel)
        bottom.addWidget(self.cancel_button)
        self.body.addLayout(bottom)

    def start(self, expected_frames: int) -> None:
        self.status.setText("Starting FFmpeg…")
        self.percent.setText("0%")
        self.bar.setValue(0)
        self.frames.setText(f"Frames 0 / ~{expected_frames}")
        self.elapsed.setText("Elapsed 0.0 s")
        self.speed.setText("Speed —")
        self.cancel_button.setEnabled(True)
        self.cancel_button.setText("Cancel")

    def update_progress(self, progress: ConversionProgress) -> None:
        fraction = progress.fraction
        self.status.setText(progress.status + "…")
        self.percent.setText(f"{fraction * 100:.0f}%")
        self.bar.setValue(round(fraction * 1000))
        self.frames.setText(f"Frames {progress.frames_done} / ~{progress.frames_expected}")
        self.elapsed.setText(f"Elapsed {format_elapsed(progress.elapsed)}")
        speed = progress.speed
        self.speed.setText(f"Speed {speed:.2f}× real time" if speed else "Speed —")

    def _on_cancel(self) -> None:
        self.cancel_button.setEnabled(False)
        self.cancel_button.setText("Cancelling…")
        self.status.setText("Cancelling…")
        self.cancel_requested.emit()
