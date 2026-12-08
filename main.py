"""FrameConvert: convert MP4 videos into animated WebP files or JPEG sequences."""

from __future__ import annotations

import signal
import sys
from pathlib import Path

# Allow ``python path/to/main.py`` from any working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.main_window import MainWindow  # noqa: E402
from ui.theme import apply_theme, icon  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("FrameConvert")
    app.setOrganizationName("FrameConvert")
    app.setWindowIcon(icon("logo"))
    apply_theme(app)

    window = MainWindow()
    window.show()

    # A file passed on the command line is opened right away.
    args = [arg for arg in sys.argv[1:] if not arg.startswith("-")]
    if args:
        QTimer.singleShot(200, lambda: window.load_video(Path(args[0])))

    # Let Ctrl+C in the terminal close the window cleanly.
    signal.signal(signal.SIGINT, lambda *_: window.close())
    heartbeat = QTimer()
    heartbeat.start(250)
    heartbeat.timeout.connect(lambda: None)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
