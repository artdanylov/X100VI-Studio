"""X100VI Studio — unified single-executable launcher for Live View & Gallery.

Supports:
    X100VI_Studio.exe              -> opens the mode launcher dialog
    X100VI_Studio.exe --liveview   -> opens Live View, Shoot & Automation directly
    X100VI_Studio.exe --gallery    -> opens Wireless Gallery & Importer directly
    X100VI_Studio.exe --no-auto    -> skips auto-connect & startup update check
"""

from __future__ import annotations

import faulthandler
import sys

from PySide6 import QtCore, QtGui, QtWidgets

import updater
from app_common import APP_DIR
from ui_widgets import ACCENT, ACCENT_LIGHT, BG_CARD, BG_CARD_ALT, STYLESHEET, apply_dark_titlebar


class ModeLauncherDialog(QtWidgets.QDialog):
    """Compact dark studio launcher to pick Live View or Gallery."""

    def __init__(self) -> None:
        super().__init__()
        self.selected_mode: str = ""
        self.setWindowTitle(f"X100VI Studio v{updater.APP_VERSION}")
        self.setFixedSize(480, 345)
        self.setStyleSheet(
            STYLESHEET
            + f"""
            QPushButton#modeBtn {{
                text-align: left;
                padding: 16px 18px;
                border-radius: 14px;
                background: {BG_CARD};
                border: 1px solid transparent;
                font-size: 13.5px;
                font-weight: 700;
            }}
            QPushButton#modeBtn:hover {{
                border-color: {ACCENT};
                background: {BG_CARD_ALT};
            }}
            """
        )
        apply_dark_titlebar(self)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(12)

        top_row = QtWidgets.QHBoxLayout()
        top_row.setSpacing(8)
        hdr = QtWidgets.QLabel("X100VI Studio")
        hdr.setObjectName("brand")
        hdr.setStyleSheet("font-size: 16pt; font-weight: 700;")
        badge = QtWidgets.QLabel("X100VI")
        badge.setObjectName("brandSub")
        top_row.addWidget(hdr)
        top_row.addWidget(badge)
        top_row.addStretch(1)
        root.addLayout(top_row)

        sub = QtWidgets.QLabel("Choose workspace mode to connect to your FUJIFILM X100VI")
        sub.setObjectName("muted")
        root.addWidget(sub)
        root.addSpacing(6)

        b_lv = QtWidgets.QPushButton(
            "Live View & Shoot\n"
            "Touch AF · Movie REC · Exposure Dials · Film Simulations"
        )
        b_lv.setObjectName("modeBtn")
        b_lv.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        b_lv.clicked.connect(lambda: self._pick("liveview"))

        b_gal = QtWidgets.QPushButton(
            "Gallery & SD Import\n"
            "Browse SD Card · 0–5★ Ratings · Full-Res & Preview Sync"
        )
        b_gal.setObjectName("modeBtn")
        b_gal.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        b_gal.clicked.connect(lambda: self._pick("gallery"))

        root.addWidget(b_lv)
        root.addWidget(b_gal)
        root.addStretch(1)

        foot = QtWidgets.QLabel(
            f"v{updater.APP_VERSION} · by Artem Danylov · "
            f"<a href='https://www.artdanylov.com' style='color:{ACCENT_LIGHT}; text-decoration:none;'>www.artdanylov.com</a> · "
            f"<a href='https://artdanylov.com/donate' style='color:{ACCENT_LIGHT}; text-decoration:none;'>Buy me a coffee</a>"
        )
        foot.setObjectName("muted")
        foot.setOpenExternalLinks(True)
        foot.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        root.addWidget(foot)

    def _pick(self, mode: str) -> None:
        self.selected_mode = mode
        self.accept()


def main() -> int:
    try:
        faulthandler.enable((APP_DIR / "crash_studio.log").open("a", encoding="utf-8"))
    except OSError:
        pass

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("X100VI Studio")
    app.setFont(QtGui.QFont("Segoe UI", 9))

    args = {a.lower() for a in sys.argv[1:]}
    if "--liveview" in args or "--shoot" in args:
        mode = "liveview"
    elif "--gallery" in args:
        mode = "gallery"
    else:
        dlg = ModeLauncherDialog()
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted or not dlg.selected_mode:
            return 0
        mode = dlg.selected_mode

    if mode == "gallery":
        from x100vi_gallery import GalleryWindow

        win = GalleryWindow()
    else:
        from x100vi_liveview import LiveViewWindow

        win = LiveViewWindow()

    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
