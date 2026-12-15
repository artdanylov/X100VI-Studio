"""Launcher / compatibility entrypoint for X100VI Live View & Gallery apps."""

from __future__ import annotations

import sys

from PySide6 import QtCore, QtWidgets  # re-exported for tests

from x100vi_gallery import GalleryWindow
from x100vi_liveview import LiveViewWindow

X100VIRemoteWindow = LiveViewWindow


def main() -> int:
    if "--gallery" in sys.argv:
        from x100vi_gallery import main as gallery_main

        return gallery_main()
    from x100vi_liveview import main as lv_main

    return lv_main()


if __name__ == "__main__":
    raise SystemExit(main())
