"""Small reusable widgets used across the interface."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from utils.file_utils import format_duration
from utils.validators import ValidationError, parse_time


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after a dynamic property changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class Card(QFrame):
    """Rounded container with an optional small-caps section title."""

    def __init__(self, title: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 16)
        self.body.setSpacing(10)
        if title:
            self.body.addWidget(label(title.upper(), "SectionTitle"))


class SegmentedControl(QFrame):
    """Mutually exclusive buttons drawn as one control."""

    changed = Signal(int)

    def __init__(self, options: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Segmented")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(3)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for index, text in enumerate(options):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._group.addButton(button, index)
            layout.addWidget(button, 1)
        self._group.button(0).setChecked(True)
        self._group.idToggled.connect(self._on_toggled)

    def _on_toggled(self, index: int, checked: bool) -> None:
        if checked:
            self.changed.emit(index)

    def index(self) -> int:
        return self._group.checkedId()

    def set_index(self, index: int) -> None:
        self._group.button(index).setChecked(True)


class SliderField(QWidget):
    """Label, live value readout and a slider in one row group."""

    valueChanged = Signal(int)

    def __init__(
        self,
        title: str,
        minimum: int,
        maximum: int,
        value: int,
        hint_low: str = "",
        hint_high: str = "",
        suffix: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._suffix = suffix
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(label(title, "FieldLabel"))
        top.addStretch()
        self.value_label = label("", "ValueLabel")
        top.addWidget(self.value_label)
        layout.addLayout(top)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(minimum, maximum)
        self.slider.setValue(value)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.valueChanged.connect(self._on_change)
        layout.addWidget(self.slider)
        if hint_low or hint_high:
            hints = QHBoxLayout()
            hints.addWidget(label(hint_low, "Hint"))
            hints.addStretch()
            hints.addWidget(label(hint_high, "Hint"))
            layout.addLayout(hints)
        self._on_change(value)

    def _on_change(self, value: int) -> None:
        self.value_label.setText(f"{value}{self._suffix}")
        self.valueChanged.emit(value)

    def value(self) -> int:
        return self.slider.value()

    def setValue(self, value: int) -> None:
        self.slider.setValue(value)


class TimeEdit(QLineEdit):
    """Time entry accepting ``m:ss.mmm``, ``h:mm:ss`` or plain seconds."""

    timeChanged = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._seconds = 0.0
        self.setPlaceholderText("0:00.000")
        self.editingFinished.connect(self._commit)
        self.textEdited.connect(self._validate_live)

    def _validate_live(self, text: str) -> None:
        try:
            parse_time(text)
            invalid = False
        except ValidationError:
            invalid = True
        self.setProperty("invalid", invalid)
        repolish(self)

    def _commit(self) -> None:
        try:
            seconds = parse_time(self.text())
        except ValidationError:
            self.set_seconds(self._seconds)  # Revert to the last valid value
            return
        changed = abs(seconds - self._seconds) > 1e-6
        self.set_seconds(seconds)
        if changed:
            self.timeChanged.emit()

    def seconds(self) -> float:
        return self._seconds

    def set_seconds(self, seconds: float) -> None:
        self._seconds = max(0.0, seconds)
        self.setText(format_duration(self._seconds))
        self.setProperty("invalid", False)
        repolish(self)


class StatTile(QFrame):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StatTile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 10)
        layout.setSpacing(2)
        self.title = label(title, "StatLabel")
        self.value = label("—", "StatValue")
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.title)
        layout.addWidget(self.value)

    def set_value(self, text: str, tooltip: str = "") -> None:
        self.value.setText(text)
        self.setToolTip(tooltip)
