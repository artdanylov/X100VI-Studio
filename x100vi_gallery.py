"""FUJIFILM X100VI Gallery — dedicated SD card browser, downloader & manager."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from app_common import BaseCameraWindow, button, hbox, label, run_app
from fuji_ptpip import PtpObjectInfo
from ui_widgets import ACCENT_LIGHT, BG_WELL, FG_MUTED, OK, Card, ToggleSwitch
from workers import DownloadThread, GalleryLoaderThread


class GalleryWindow(BaseCameraWindow):
    _default_target = "gallery"
    _mode_chip_name = "GALLERY"
    _window_title = "X100VI Studio — Gallery"
    _brand_sub = "GALLERY & IMPORT"
    _EXTRA_PERSIST = (("gallery/full_res", "chk_full_res"),)

    def __init__(self) -> None:
        self._gallery_thread: GalleryLoaderThread | None = None
        self._dl_thread: DownloadThread | None = None
        self._gallery_items: dict[int, tuple[PtpObjectInfo, bytes]] = {}
        self._current_preview_pix: QtGui.QPixmap | None = None
        super().__init__()
        self.lbl_fps.setText("Gallery: idle")

    def _add_mode_tabs(self, tabs: QtWidgets.QTabWidget) -> None:
        tabs.addTab(self._build_gallery_tab(), "Gallery")

    @staticmethod
    def _load_local_pixmap(path: Path) -> QtGui.QPixmap:
        reader = QtGui.QImageReader(str(path))
        reader.setAutoTransform(True)
        img = reader.read()
        return QtGui.QPixmap.fromImage(img) if not img.isNull() else QtGui.QPixmap()

    def _build_gallery_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(tab)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        self.btn_gal_load = button("↻ Load", "Read SD card contents", "primary")
        self.combo_gal_filter = QtWidgets.QComboBox()
        self.combo_gal_filter.setToolTip("Filter by file format")
        self.combo_gal_filter.addItems(["All types", "JPEG", "RAW (.RAF)", "Video (.MOV)"])
        self.combo_gal_filter.currentIndexChanged.connect(self._apply_gallery_filter)

        self.combo_gal_rating = QtWidgets.QComboBox()
        self.combo_gal_rating.setToolTip("Filter by camera star rating")
        self.combo_gal_rating.addItems(["All ratings", "★ 1+", "★★ 2+", "★★★ 3+", "★★★★ 4+", "★★★★★ 5", "☆ Unrated"])
        self.combo_gal_rating.currentIndexChanged.connect(self._apply_gallery_filter)

        self.combo_gal_date = QtWidgets.QComboBox()
        self.combo_gal_date.setToolTip("Filter by capture date")
        self.combo_gal_date.addItem("All dates", "")
        self.combo_gal_date.setMinimumWidth(115)
        self.combo_gal_date.currentIndexChanged.connect(self._apply_gallery_filter)

        self.chk_only_new = ToggleSwitch("New only")
        self.chk_only_new.setToolTip("Show only files not yet in the downloads folder")
        self.chk_only_new.toggled.connect(self._apply_gallery_filter)

        self.edit_gal_search = QtWidgets.QLineEdit()
        self.edit_gal_search.setPlaceholderText("Filter filename…")
        self.edit_gal_search.setClearButtonEnabled(True)
        self.edit_gal_search.setMaximumWidth(145)
        self.edit_gal_search.textChanged.connect(self._apply_gallery_filter)

        self.btn_gal_dl = button("Download", "Download selected files")
        self.btn_gal_dl_all = button("Visible", "Download all visible files")
        self.btn_gal_sync = button("Sync new", "Download every visible file not yet in the downloads folder")
        self.btn_gal_del = button("Delete", "Delete selected files from the SD card", "danger")
        self.btn_gal_stop = button("Stop", "Stop current transfer")
        self.chk_full_res = ToggleSwitch("Full res")
        self.chk_full_res.setChecked(True)
        self.chk_full_res.setToolTip("Unchecked: fast ~600 KB JPEG preview")
        self.btn_open_dl = button("Open folder", "Open downloads folder")

        dock = QtWidgets.QFrame()
        dock.setObjectName("dockBar")
        dock_lay = hbox(
            self.btn_gal_load,
            self.combo_gal_filter,
            self.combo_gal_rating,
            self.combo_gal_date,
            self.chk_only_new,
            self.edit_gal_search,
            6,
            self.btn_gal_dl,
            self.btn_gal_dl_all,
            self.btn_gal_sync,
            self.btn_gal_stop,
            self.chk_full_res,
            None,
            self.btn_gal_del,
            self.btn_open_dl,
            spacing=8,
        )
        dock_lay.setContentsMargins(10, 8, 10, 8)
        dock.setLayout(dock_lay)
        v.addWidget(dock)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.gal_list = QtWidgets.QListWidget()
        self.gal_list.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.gal_list.setIconSize(QtCore.QSize(176, 128))
        self.gal_list.setGridSize(QtCore.QSize(196, 174))
        self.gal_list.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.gal_list.setMovement(QtWidgets.QListView.Movement.Static)
        self.gal_list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.gal_list.setWordWrap(True)
        self.gal_list.setSpacing(4)
        split.addWidget(self.gal_list)

        side = Card("Selected")
        side.setMinimumWidth(440)
        self.gal_preview = QtWidgets.QLabel("Select an image")
        self.gal_preview.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.gal_preview.setMinimumSize(420, 360)
        self.gal_preview.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )
        self.gal_preview.setStyleSheet(f"background:{BG_WELL}; border-radius:12px; color:{FG_MUTED};")
        self.gal_meta = label("No selection", "muted")
        self.gal_meta.setWordWrap(True)
        self.gal_meta.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)

        rate_track = QtWidgets.QFrame()
        rate_track.setObjectName("segTrack")
        rate_pill = QtWidgets.QHBoxLayout(rate_track)
        rate_pill.setContentsMargins(3, 3, 3, 3)
        rate_pill.setSpacing(2)
        self.rating_btns: list[QtWidgets.QPushButton] = []
        for stars in range(0, 6):
            txt = "☆" if stars == 0 else f"{stars}★"
            b = button(txt, f"Set camera rating to {stars} star(s) (0x9058)", "segAccent", checkable=True)
            b.clicked.connect(lambda _c=False, s=stars: self.set_selected_rating_async(s))
            self.rating_btns.append(b)
            rate_pill.addWidget(b)
        rate_row = hbox(label("Rating", "muted"), rate_track, None, spacing=8)

        self.dl_progress = QtWidgets.QProgressBar()
        self.dl_label = label("", "muted")
        self.btn_open_file = button("Open downloaded file")
        self.btn_open_file.setEnabled(False)
        self.btn_edit_recipe = button("🎞 Open in Recipe Studio (USB RAW)…", "Open downloaded .RAF in Fuji Recipe Studio")
        self.btn_edit_recipe.setVisible(False)
        self.btn_edit_recipe.clicked.connect(self._open_selected_in_recipe_studio)
        side.body.addWidget(self.gal_preview, 1)
        side.body.addWidget(self.gal_meta)
        side.body.addLayout(rate_row)
        side.body.addWidget(self.dl_progress)
        side.body.addWidget(self.dl_label)
        side.body.addWidget(self.btn_open_file)
        side.body.addWidget(self.btn_edit_recipe)
        split.addWidget(side)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 4)
        split.setSizes([720, 560])
        split.splitterMoved.connect(lambda _pos, _idx: self._update_preview_pixmap())
        v.addWidget(split, 1)

        self.btn_gal_load.clicked.connect(self.load_gallery_async)
        self.btn_gal_dl.clicked.connect(self.download_selected_async)
        self.btn_gal_dl_all.clicked.connect(lambda: self._start_batch_download(self._visible_handles()))
        self.btn_gal_sync.clicked.connect(self.sync_new_async)
        self.btn_gal_del.clicked.connect(self.delete_selected_async)
        self.btn_gal_stop.clicked.connect(self._stop_mode_workers)
        self.btn_open_dl.clicked.connect(self.open_downloads_folder)
        self.btn_open_file.clicked.connect(self._open_selected_file)
        self.gal_list.currentItemChanged.connect(self.on_gallery_item_selected)
        self.gal_list.itemDoubleClicked.connect(self._on_gallery_double_click)
        return tab

    # ------------------------------------------------------------ hooks
    def _is_mode_active(self) -> bool:
        return bool(self._gallery_items) or bool(self._gallery_thread and self._gallery_thread.isRunning())

    def _is_busy_for_keepalive(self) -> bool:
        busy = (self._dl_thread and self._dl_thread.isRunning()) or (self._gallery_thread and self._gallery_thread.isRunning())
        return bool(busy or self._tasks)

    def _on_ptp_connected(self, _target: str) -> None:
        self.tabs.setCurrentIndex(0)
        self.load_gallery_async()

    def _stop_mode_workers(self) -> None:
        for t in (self._gallery_thread, self._dl_thread):
            if t is not None and t.isRunning():
                t.stop()
                t.wait(3000)

    # ------------------------------------------------------------ gallery
    def load_gallery_async(self) -> None:
        if not self._ptp_ready():
            return
        self._stop_mode_workers()
        self.gal_list.clear()
        self._gallery_items.clear()
        self.combo_gal_date.blockSignals(True)
        self.combo_gal_date.clear()
        self.combo_gal_date.addItem("All dates", "")
        self.combo_gal_date.blockSignals(False)
        self.status("Loading gallery…")
        t = GalleryLoaderThread(self.ptp)
        t.log_signal.connect(self.append_log)
        t.item_signal.connect(self._on_gallery_item)
        t.finished_signal.connect(self._on_gallery_loaded)
        self._gallery_thread = t
        self._refresh_chips()
        t.start()

    def _on_gallery_loaded(self, n: int, tot: int) -> None:
        self._rebuild_date_combo()
        vis = len(self._visible_handles())
        self.status(f"Gallery: {n} of {tot} items loaded ({vis} shown)")
        self.lbl_fps.setText(f"Gallery: {vis}/{n}")
        self._refresh_chips()
        self._check_ptp_alive()

    def _rebuild_date_combo(self) -> None:
        cur = str(self.combo_gal_date.currentData() or "")
        counts: dict[str, int] = {}
        for oi, _th in self._gallery_items.values():
            dt = oi.capture_date_iso
            if dt:
                counts[dt] = counts.get(dt, 0) + 1
        self.combo_gal_date.blockSignals(True)
        self.combo_gal_date.clear()
        self.combo_gal_date.addItem("All dates", "")
        for dt in sorted(counts, reverse=True):
            self.combo_gal_date.addItem(f"{dt} ({counts[dt]})", dt)
        idx = self.combo_gal_date.findData(cur)
        self.combo_gal_date.setCurrentIndex(idx if idx >= 0 else 0)
        self.combo_gal_date.blockSignals(False)

    @staticmethod
    def _format_item_caption(oi: PtpObjectInfo) -> str:
        kind = "RAW" if oi.is_raw else ("MOV" if oi.is_video else "JPG")
        stars = ("  " + "★" * oi.rating) if oi.rating > 0 else ""
        return f"{oi.filename}{stars}\n{kind} · {oi.compressed_size / 1048576:.1f} MB"

    def _matches_filter(self, oi: PtpObjectInfo) -> bool:
        f = self.combo_gal_filter.currentIndex()
        if f == 1 and (oi.is_raw or oi.is_video):
            return False
        if f == 2 and not oi.is_raw:
            return False
        if f == 3 and not oi.is_video:
            return False
        rf = self.combo_gal_rating.currentIndex()
        if 1 <= rf <= 5 and oi.rating < rf:
            return False
        if rf == 6 and oi.rating != 0:
            return False
        dt_filter = str(self.combo_gal_date.currentData() or "")
        if dt_filter and oi.capture_date_iso != dt_filter:
            return False
        if self.chk_only_new.isChecked() and (self._downloads_dir() / oi.filename).exists():
            return False
        q = self.edit_gal_search.text().strip().lower()
        if q and q not in oi.filename.lower():
            return False
        return True

    def _apply_gallery_filter(self, *_a: object) -> None:
        vis = 0
        for i in range(self.gal_list.count()):
            it = self.gal_list.item(i)
            entry = self._gallery_items.get(int(it.data(QtCore.Qt.ItemDataRole.UserRole)))
            hide = bool(entry) and not self._matches_filter(entry[0])
            it.setHidden(hide)
            if not hide:
                vis += 1
        if self._gallery_items:
            self.lbl_fps.setText(f"Gallery: {vis}/{len(self._gallery_items)}")

    def _visible_handles(self) -> list[int]:
        return [
            int(self.gal_list.item(i).data(QtCore.Qt.ItemDataRole.UserRole))
            for i in range(self.gal_list.count())
            if not self.gal_list.item(i).isHidden()
        ]

    def _on_gallery_item(self, oi: PtpObjectInfo, thumb: bytes) -> None:
        self._gallery_items[oi.handle] = (oi, thumb)
        item = QtWidgets.QListWidgetItem(self._format_item_caption(oi))
        item.setData(QtCore.Qt.ItemDataRole.UserRole, oi.handle)
        stars_tip = f"\nRating: {'★' * oi.rating}" if oi.rating else ""
        item.setToolTip(f"{oi.filename}\n{oi.date_created}\n{oi.img_width}x{oi.img_height}{stars_tip}")
        pix = QtGui.QPixmap()
        if thumb and pix.loadFromData(thumb, "JPG"):
            if oi.rotation_deg:
                pix = pix.transformed(QtGui.QTransform().rotate(oi.rotation_deg), QtCore.Qt.TransformationMode.SmoothTransformation)
            item.setIcon(QtGui.QIcon(pix))
        if (self._downloads_dir() / oi.filename).exists():
            item.setForeground(QtGui.QColor(OK))
        self.gal_list.addItem(item)
        item.setHidden(not self._matches_filter(oi))

    def _update_preview_pixmap(self) -> None:
        pix = self._current_preview_pix
        if pix is None or pix.isNull():
            return
        sz = self.gal_preview.size()
        if sz.width() <= 4 or sz.height() <= 4:
            return
        self.gal_preview.setPixmap(
            pix.scaled(
                sz,
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_preview_pixmap()

    def on_gallery_item_selected(self, current: QtWidgets.QListWidgetItem | None, _prev: object) -> None:
        if current is None:
            self._current_preview_pix = None
            self.gal_preview.clear()
            self.gal_preview.setText("Select an image")
            for b in self.rating_btns:
                b.setChecked(False)
            self.btn_edit_recipe.setVisible(False)
            return
        handle = int(current.data(QtCore.Qt.ItemDataRole.UserRole))
        entry = self._gallery_items.get(handle)
        if not entry:
            return
        oi, thumb = entry
        local = self._downloads_dir() / oi.filename
        pix = self._load_local_pixmap(local) if local.exists() and not oi.is_raw and not oi.is_video else QtGui.QPixmap()
        if pix.isNull() and thumb:
            pix.loadFromData(thumb, "JPG")
            if not pix.isNull() and oi.rotation_deg:
                pix = pix.transformed(QtGui.QTransform().rotate(oi.rotation_deg), QtCore.Qt.TransformationMode.SmoothTransformation)
        if not pix.isNull():
            self._current_preview_pix = pix
            self._update_preview_pixmap()
        else:
            self._current_preview_pix = None
            self.gal_preview.clear()
            self.gal_preview.setText("No preview (RAW / video)")
        stars_html = ("★" * oi.rating + "☆" * (5 - oi.rating)) if oi.rating else "Unrated (☆)"
        self.gal_meta.setText(
            f"<b>{oi.filename}</b><br>Rating: <span style='color:{ACCENT_LIGHT}'>{stars_html}</span><br>"
            f"Size: {oi.compressed_size / 1048576:.2f} MB<br>"
            f"Resolution: {oi.img_width} x {oi.img_height}<br>Date: {oi.date_created}<br>Handle: 0x{oi.handle:08X}"
            + (f"<br><span style='color:{OK}'>Downloaded</span>" if local.exists() else "")
        )
        for idx, b in enumerate(self.rating_btns):
            b.setChecked(idx == oi.rating)
            b.setEnabled(not oi.is_video)
        self.btn_open_file.setEnabled(local.exists())
        self.btn_edit_recipe.setVisible(oi.is_raw and local.exists())

    def _open_selected_in_recipe_studio(self) -> None:
        cur = self.gal_list.currentItem()
        if cur is None:
            return
        entry = self._gallery_items.get(int(cur.data(QtCore.Qt.ItemDataRole.UserRole)))
        if entry:
            local = self._downloads_dir() / entry[0].filename
            if local.exists():
                self.open_recipe_studio(initial_raf=local)

    def set_selected_rating_async(self, stars: int) -> None:
        items = self.gal_list.selectedItems() or ([self.gal_list.currentItem()] if self.gal_list.currentItem() else [])
        if not items or not self._ptp_ready():
            cur = self.gal_list.currentItem()
            if cur:
                self.on_gallery_item_selected(cur, None)
            return
        targets: list[QtWidgets.QListWidgetItem] = []
        handles: list[int] = []
        for it in items:
            h = int(it.data(QtCore.Qt.ItemDataRole.UserRole))
            entry = self._gallery_items.get(h)
            if entry and not entry[0].is_video:
                targets.append(it)
                handles.append(h)
        if not handles:
            self.status("Video files do not support star ratings on camera", 3000)
            return

        def work() -> list[int]:
            updated: list[int] = []
            for h in handles:
                self.ptp.set_object_rating(h, stars)
                updated.append(h)
            return updated

        def done(updated: object, err: str) -> None:
            ok_set = set(updated or [])  # type: ignore[call-overload]
            for it in targets:
                h = int(it.data(QtCore.Qt.ItemDataRole.UserRole))
                if h in ok_set and h in self._gallery_items:
                    oi, th = self._gallery_items[h]
                    oi.rating_override = stars
                    it.setText(self._format_item_caption(oi))
            if err:
                self.append_log(f"Rating error: {err}")
                self.status(f"Rating failed: {err}", 4000)
            else:
                lbl = "cleared (☆)" if stars == 0 else f"{stars}★"
                self.append_log(f"Rating -> {lbl} on {len(ok_set)} photo(s)")
                self.status(f"Rating set to {lbl} ({len(ok_set)} photo(s))", 3000)
            self._apply_gallery_filter()
            cur = self.gal_list.currentItem()
            if cur:
                self.on_gallery_item_selected(cur, None)

        self._run_task(work, done, "rating")

    def _open_selected_file(self) -> None:
        cur = self.gal_list.currentItem()
        if cur is None:
            return
        entry = self._gallery_items.get(int(cur.data(QtCore.Qt.ItemDataRole.UserRole)))
        if entry:
            local = self._downloads_dir() / entry[0].filename
            if local.exists():
                os.startfile(str(local))  # type: ignore[attr-defined]

    def _on_gallery_double_click(self, item: QtWidgets.QListWidgetItem) -> None:
        entry = self._gallery_items.get(int(item.data(QtCore.Qt.ItemDataRole.UserRole)))
        if entry and (self._downloads_dir() / entry[0].filename).exists():
            self._open_selected_file()
        else:
            self._start_batch_download([int(item.data(QtCore.Qt.ItemDataRole.UserRole))])

    def _start_batch_download(self, handles: list[int]) -> None:
        if not handles:
            self.status("Nothing to download", 3000)
            return
        if not self._ptp_ready():
            return
        if self._dl_thread and self._dl_thread.isRunning():
            self.status("Download already in progress", 3000)
            return
        if self._gallery_thread and self._gallery_thread.isRunning():
            self._gallery_thread.stop()
            self._gallery_thread.wait(3000)
        self.dl_progress.setValue(0)
        full = self.chk_full_res.isChecked()
        self.append_log(f"Downloading {len(handles)} file(s) (full_res={full}) -> {self._downloads_dir()}")
        t = DownloadThread(self.ptp, handles, self._downloads_dir(), full)
        t.progress_signal.connect(self._on_dl_progress)
        t.file_done_signal.connect(self._on_single_file_downloaded)
        t.done_signal.connect(self._on_download_done)
        self._dl_thread = t
        t.start()

    def _on_dl_progress(self, cur: int, tot: int, idx: int, n: int) -> None:
        self.dl_progress.setValue(int(cur * 100 / max(1, tot)))
        self.dl_label.setText(f"File {idx}/{n} · {cur / 1048576:.1f} / {tot / 1048576:.1f} MB")

    def download_selected_async(self) -> None:
        handles = [int(it.data(QtCore.Qt.ItemDataRole.UserRole)) for it in self.gal_list.selectedItems()]
        if not handles and self.gal_list.currentItem():
            handles = [int(self.gal_list.currentItem().data(QtCore.Qt.ItemDataRole.UserRole))]
        self._start_batch_download(handles)

    def sync_new_async(self) -> None:
        d = self._downloads_dir()
        new = [h for h in self._visible_handles() if h in self._gallery_items and not (d / self._gallery_items[h][0].filename).exists()]
        self.append_log(f"Sync: {len(new)} new file(s) to download")
        self._start_batch_download(new)

    def _on_single_file_downloaded(self, path_str: str) -> None:
        self.append_log(f"Saved: {path_str}")
        name = Path(path_str).name
        for i in range(self.gal_list.count()):
            it = self.gal_list.item(i)
            entry = self._gallery_items.get(int(it.data(QtCore.Qt.ItemDataRole.UserRole)))
            if entry and entry[0].filename == name:
                it.setForeground(QtGui.QColor(OK))
        pix = self._load_local_pixmap(Path(path_str))
        if not pix.isNull():
            self.gal_preview.setPixmap(
                pix.scaled(
                    self.gal_preview.size(),
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                    QtCore.Qt.TransformationMode.SmoothTransformation,
                )
            )

    def _on_download_done(self, count: int, err: str) -> None:
        if err:
            self.append_log(f"Download error after {count} file(s): {err}")
            self._check_ptp_alive()
            return
        self.dl_progress.setValue(100)
        self.dl_label.setText(f"Done: {count} file(s)")
        self.status(f"Downloaded {count} file(s)", 4000)
        cur = self.gal_list.currentItem()
        if cur:
            self.on_gallery_item_selected(cur, None)

    def delete_selected_async(self) -> None:
        items = self.gal_list.selectedItems() or ([self.gal_list.currentItem()] if self.gal_list.currentItem() else [])
        if not items or not self._ptp_ready():
            return
        names = [self._gallery_items.get(int(i.data(QtCore.Qt.ItemDataRole.UserRole)), (None,))[0] for i in items]
        label_txt = ", ".join(n.filename for n in names[:5] if n) + (" …" if len(names) > 5 else "")
        if (
            QtWidgets.QMessageBox.question(
                self, "Delete from SD card", f"Permanently delete {len(items)} file(s) from the camera?\n\n{label_txt}"
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return
        handles = [int(i.data(QtCore.Qt.ItemDataRole.UserRole)) for i in items]

        def work() -> list[int]:
            deleted: list[int] = []
            try:
                for h in handles:
                    self.ptp.delete_object(h)
                    deleted.append(h)
            except Exception as exc:
                self.append_log(f"Delete error: {exc}")
            return deleted

        def done(deleted: object, _err: str) -> None:
            gone = set(deleted or [])  # type: ignore[call-overload]
            for i in range(self.gal_list.count() - 1, -1, -1):
                h = int(self.gal_list.item(i).data(QtCore.Qt.ItemDataRole.UserRole))
                if h in gone:
                    self.gal_list.takeItem(i)
                    self._gallery_items.pop(h, None)
            self.append_log(f"Deleted {len(gone)} file(s) from SD card.")

        self._run_task(work, done, "delete")

    def open_downloads_folder(self) -> None:
        d = self._downloads_dir()
        d.mkdir(parents=True, exist_ok=True)
        os.startfile(str(d))  # type: ignore[attr-defined]


def main() -> int:
    return run_app(GalleryWindow, "X100VI Gallery", "crash_gallery.log")


if __name__ == "__main__":
    raise SystemExit(main())
