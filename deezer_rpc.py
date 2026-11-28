import asyncio
import ctypes
import json
import os
import sys
import time
import winreg
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import requests
from pypresence import Presence
from pypresence.types import ActivityType, StatusDisplayType
from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as MediaManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
)

# ---------------------------------------------------------------------------
# Developer Setting: Bake your public Discord Application ID here once.
# End users will never be asked for an ID.
# ---------------------------------------------------------------------------
DEFAULT_CLIENT_ID = "1576168053329109064"

APP_NAME = "DeezerRPC"
MUTEX_NAME = "DeezerRPC_SingleInstance_Mutex"
IPC_SERVER_NAME = "DeezerRPC_SingleInstance_IPC"
CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
CONFIG_PATH = CONFIG_DIR / "config.json"
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"

BROWSER_HINTS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc")

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #1e1f22;
    color: #f2f3f5;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QGroupBox {
    background-color: #2b2d31;
    border: 1px solid #383a40;
    border-radius: 8px;
    margin-top: 12px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #b5bac1;
}
QComboBox, QSpinBox {
    background-color: #1e1f22;
    border: 1px solid #3f4147;
    border-radius: 6px;
    padding: 6px 8px;
    color: #f2f3f5;
}
QComboBox:focus, QSpinBox:focus {
    border: 1px solid #a238ff;
}
QPushButton {
    background-color: #a238ff;
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #b35cff;
}
QPushButton#secondaryBtn {
    background-color: #383a40;
    color: #dbdee1;
}
QPushButton#secondaryBtn:hover {
    background-color: #4e5058;
}
QCheckBox {
    spacing: 8px;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #5c5e66;
    background-color: #1e1f22;
}
QCheckBox::indicator:checked {
    background-color: #a238ff;
    border: 1px solid #a238ff;
}
"""


# ---------------------------------------------------------------------------
# Configuration & Windows Startup Registry Sync
# ---------------------------------------------------------------------------
@dataclass
class AppConfig:
    enabled: bool = True
    show_time_bar: bool = True
    show_cover_art: bool = True
    show_deezer_button: bool = True
    hide_when_paused: bool = True
    detect_browsers: bool = False
    status_display: str = "name"  # "name", "details", "state"
    poll_interval: int = 2
    start_with_windows: bool = True


def is_windows_autostart_enabled() -> bool:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ)
        winreg.QueryValueEx(key, APP_NAME)
        winreg.CloseKey(key)
        return True
    except OSError:
        return False


def set_windows_autostart(enable: bool) -> None:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE)
        if enable:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}" --minimized'
            else:
                pythonw = Path(sys.executable).with_name("pythonw.exe")
                exe = str(pythonw) if pythonw.exists() else sys.executable
                cmd = f'"{exe}" "{Path(__file__).resolve()}" --minimized'
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
    except OSError:
        pass


def load_config() -> AppConfig:
    cfg = AppConfig()
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            valid = {k: v for k, v in data.items() if k in AppConfig.__dataclass_fields__}
            cfg = AppConfig(**valid)
        except Exception:
            pass
    # Always mirror actual Windows Registry startup state (set by installer or user)
    cfg.start_with_windows = is_windows_autostart_enabled()
    return cfg


def save_config(cfg: AppConfig) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")


def create_tray_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    painter.setBrush(QColor("#a238ff"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)

    painter.setBrush(QColor("#ffffff"))
    for x, y, w, h in ((16, 36, 8, 14), (28, 22, 8, 28), (40, 28, 8, 22)):
        painter.drawRoundedRect(x, y, w, h, 3, 3)

    painter.end()
    return QIcon(pixmap)


# ---------------------------------------------------------------------------
# Track Detection (Windows SMTC) & Metadata Enrichment (Deezer Public API)
# ---------------------------------------------------------------------------
@dataclass
class TrackInfo:
    title: str
    artist: str
    album: str
    is_playing: bool
    position_sec: float
    duration_sec: float
    cover_url: str = ""
    track_url: str = ""
    source_app: str = ""


def _timespan_to_seconds(ts) -> float:
    if ts is None:
        return 0.0
    if hasattr(ts, "total_seconds"):
        return float(ts.total_seconds())
    if hasattr(ts, "duration"):
        return float(ts.duration) / 10_000_000.0
    return 0.0


def _clamp_rpc_text(text: str, fallback: str = "Unknown") -> str:
    cleaned = (text or "").strip() or fallback
    if len(cleaned) < 2:
        cleaned = f"{cleaned} "
    return cleaned[:125] + "..." if len(cleaned) > 128 else cleaned


class DeezerMetadataCache:
    def __init__(self) -> None:
        self._cache: dict[tuple[str, str], dict] = {}
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": "DeezerRPC/1.0"})

    def lookup(self, title: str, artist: str) -> dict:
        key = (artist.strip().lower(), title.strip().lower())
        if key in self._cache:
            return self._cache[key]

        result = {"cover_url": "", "track_url": "", "album": "", "duration": 0}
        for q in (f'artist:"{artist}" track:"{title}"', f"{artist} {title}"):
            try:
                resp = self._session.get(
                    f"https://api.deezer.com/search?q={quote(q)}&limit=1",
                    timeout=5,
                )
                if resp.status_code == 200:
                    items = resp.json().get("data", [])
                    if items:
                        item = items[0]
                        album = item.get("album") or {}
                        result = {
                            "cover_url": album.get("cover_big")
                            or album.get("cover_medium")
                            or "",
                            "track_url": item.get("link") or "",
                            "album": album.get("title") or "",
                            "duration": int(item.get("duration") or 0),
                        }
                        break
            except Exception:
                continue

        self._cache[key] = result
        return result


async def fetch_smtc_deezer_session(detect_browsers: bool) -> Optional[TrackInfo]:
    manager = await MediaManager.request_async()
    sessions = manager.get_sessions()
    if not sessions:
        return None

    chosen = None
    fallback_browser = None

    for session in sessions:
        app_id = (session.source_app_user_model_id or "").lower()
        playback = session.get_playback_info()
        status = playback.playback_status if playback else None
        is_active = status in (PlaybackStatus.PLAYING, PlaybackStatus.PAUSED)

        if "deezer" in app_id:
            if status == PlaybackStatus.PLAYING:
                chosen = session
                break
            if chosen is None:
                chosen = session
        elif detect_browsers and is_active and any(b in app_id for b in BROWSER_HINTS):
            if status == PlaybackStatus.PLAYING and fallback_browser is None:
                fallback_browser = session

    target = chosen or fallback_browser
    if target is None:
        return None

    props = await target.try_get_media_properties_async()
    if not props or not props.title:
        return None

    playback = target.get_playback_info()
    is_playing = bool(playback and playback.playback_status == PlaybackStatus.PLAYING)

    timeline = target.get_timeline_properties()
    pos_sec = _timespan_to_seconds(timeline.position) if timeline else 0.0
    end_sec = _timespan_to_seconds(timeline.end_time) if timeline else 0.0

    if is_playing and timeline and timeline.last_updated_time:
        try:
            last_upd = timeline.last_updated_time
            if isinstance(last_upd, datetime) and last_upd.year > 2000:
                if last_upd.tzinfo is None:
                    last_upd = last_upd.replace(tzinfo=timezone.utc)
                delta = (datetime.now(timezone.utc) - last_upd).total_seconds()
                if 0 < delta < 3600:
                    pos_sec += delta
        except Exception:
            pass

    if end_sec > 0:
        pos_sec = max(0.0, min(pos_sec, end_sec))

    return TrackInfo(
        title=props.title.strip(),
        artist=(props.artist or "Unknown Artist").strip(),
        album=(props.album_title or "").strip(),
        is_playing=is_playing,
        position_sec=pos_sec,
        duration_sec=end_sec,
        source_app=target.source_app_user_model_id or "Deezer",
    )


# ---------------------------------------------------------------------------
# Background Worker (Polls SMTC + Drives Discord RPC)
# ---------------------------------------------------------------------------
class RPCWorker(QObject):
    status_changed = Signal(str, str)
    track_changed = Signal(object, bytes)

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self._running = True
        self._force_refresh = True
        self._rpc: Optional[Presence] = None
        self._meta_cache = DeezerMetadataCache()
        self._cover_bytes_cache: dict[str, bytes] = {}
        self._last_signature: Optional[tuple] = None
        self._last_start_epoch: Optional[float] = None
        self._presence_active: bool = False

    def update_config(self, new_config: AppConfig) -> None:
        self.config = new_config
        self._force_refresh = True

    def stop(self) -> None:
        self._running = False

    def _disconnect_rpc(self) -> None:
        if self._rpc is not None:
            try:
                self._rpc.clear()
            except Exception:
                pass
            try:
                self._rpc.close()
            except Exception:
                pass
        self._rpc = None
        self._presence_active = False
        self._last_signature = None

    def _ensure_rpc_connected(self, rpc_loop: asyncio.AbstractEventLoop) -> bool:
        cid = DEFAULT_CLIENT_ID.strip()
        if not cid or not cid.isdigit():
            self.status_changed.emit("Invalid built-in Client ID", "#f0b232")
            return False

        if self._rpc is not None:
            return True

        try:
            rpc = Presence(cid, loop=rpc_loop)
            rpc.connect()
            self._rpc = rpc
            self.status_changed.emit("Connected to Discord", "#23a55a")
            return True
        except Exception:
            self.status_changed.emit("Waiting for Discord client...", "#f23f43")
            return False

    def _download_cover_bytes(self, url: str) -> bytes:
        if not url:
            return b""
        if url in self._cover_bytes_cache:
            return self._cover_bytes_cache[url]
        try:
            r = requests.get(url, timeout=4)
            if r.status_code == 200:
                self._cover_bytes_cache[url] = r.content
                return r.content
        except Exception:
            pass
        return b""

    def run(self) -> None:
        smtc_loop = asyncio.new_event_loop()
        rpc_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(smtc_loop)

        while self._running:
            cfg = self.config

            if not cfg.enabled:
                if self._presence_active and self._rpc:
                    try:
                        self._rpc.clear()
                    except Exception:
                        pass
                    self._presence_active = False
                    self._last_signature = None
                self.status_changed.emit("Paused by user", "#949ba4")
                self._sleep_interruptible(max(1, cfg.poll_interval))
                continue

            try:
                track = smtc_loop.run_until_complete(
                    fetch_smtc_deezer_session(cfg.detect_browsers)
                )
            except Exception:
                track = None

            cover_bytes = b""
            if track is not None:
                meta = self._meta_cache.lookup(track.title, track.artist)
                track.cover_url = meta["cover_url"]
                track.track_url = meta["track_url"]
                if not track.album and meta["album"]:
                    track.album = meta["album"]
                if track.duration_sec <= 0 and meta["duration"] > 0:
                    track.duration_sec = float(meta["duration"])
                cover_bytes = self._download_cover_bytes(track.cover_url)

            self.track_changed.emit(track, cover_bytes)

            if not self._ensure_rpc_connected(rpc_loop):
                self._sleep_interruptible(max(2, cfg.poll_interval))
                continue

            should_clear = track is None or (not track.is_playing and cfg.hide_when_paused)

            if should_clear:
                if self._presence_active:
                    try:
                        self._rpc.clear()
                    except Exception:
                        self._disconnect_rpc()
                    self._presence_active = False
                    self._last_signature = None
                    self._last_start_epoch = None
            else:
                self._sync_presence(track, cfg)

            self._force_refresh = False
            self._sleep_interruptible(max(1, cfg.poll_interval))

        self._disconnect_rpc()
        smtc_loop.close()
        rpc_loop.close()

    def _sync_presence(self, track: TrackInfo, cfg: AppConfig) -> None:
        now = time.time()
        start_epoch = now - track.position_sec
        end_epoch = start_epoch + track.duration_sec if track.duration_sec > 0 else 0.0

        sig = (track.title, track.artist, track.album, track.is_playing, track.cover_url)
        drifted = (
            self._last_start_epoch is not None
            and track.is_playing
            and abs(start_epoch - self._last_start_epoch) > 3.0
        )

        if not self._force_refresh and sig == self._last_signature and not drifted:
            return

        display_map = {
            "name": StatusDisplayType.NAME,
            "details": StatusDisplayType.DETAILS,
            "state": StatusDisplayType.STATE,
        }

        kwargs = {
            "activity_type": ActivityType.LISTENING,
            "status_display_type": display_map.get(
                cfg.status_display, StatusDisplayType.NAME
            ),
            "details": _clamp_rpc_text(track.title, "Unknown Track"),
            "state": _clamp_rpc_text(
                track.artist if track.is_playing else f"{track.artist} (Paused)",
                "Unknown Artist",
            ),
        }

        if cfg.show_cover_art and track.cover_url:
            kwargs["large_image"] = track.cover_url
            if track.album:
                kwargs["large_text"] = _clamp_rpc_text(track.album)

        if cfg.show_time_bar and track.is_playing and end_epoch > start_epoch:
            kwargs["start"] = int(start_epoch * 1000)
            kwargs["end"] = int(end_epoch * 1000)

        if cfg.show_deezer_button and track.track_url:
            kwargs["buttons"] = [{"label": "Listen on Deezer", "url": track.track_url}]

        try:
            self._rpc.update(**kwargs)
            self._presence_active = True
            self._last_signature = sig
            self._last_start_epoch = start_epoch
            self.status_changed.emit("Connected to Discord", "#23a55a")
        except Exception:
            self._disconnect_rpc()
            self.status_changed.emit("Disconnected — reconnecting...", "#f23f43")

    def _sleep_interruptible(self, seconds: int) -> None:
        end_at = time.monotonic() + seconds
        while self._running and not self._force_refresh and time.monotonic() < end_at:
            time.sleep(0.2)


# ---------------------------------------------------------------------------
# Settings & Now Playing GUI Window (Zero-Config)
# ---------------------------------------------------------------------------
class SettingsWindow(QMainWindow):
    config_saved = Signal(AppConfig)

    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self.setWindowTitle("DeezerRPC")
        self.setWindowIcon(create_tray_icon())
        self.setFixedWidth(440)
        self._build_ui()
        self._load_values_into_ui(config)

    def _build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # --- Now Playing Card ---
        status_group = QGroupBox("Now Playing")
        status_row = QHBoxLayout(status_group)
        status_row.setSpacing(12)

        self.cover_label = QLabel("♪")
        self.cover_label.setFixedSize(68, 68)
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_label.setStyleSheet(
            "background-color: #1e1f22; border-radius: 6px; color: #72767d; font-size: 22px;"
        )
        status_row.addWidget(self.cover_label)

        info_col = QVBoxLayout()
        info_col.setSpacing(3)
        self.song_label = QLabel("No Deezer playback detected")
        self.song_label.setStyleSheet("font-weight: 700; font-size: 14px;")
        self.artist_label = QLabel("Open Deezer and play a track")
        self.artist_label.setStyleSheet("color: #b5bac1;")
        self.discord_status = QLabel("● Connecting to Discord...")
        self.discord_status.setStyleSheet("color: #949ba4; font-size: 12px;")

        info_col.addWidget(self.song_label)
        info_col.addWidget(self.artist_label)
        info_col.addWidget(self.discord_status)
        status_row.addLayout(info_col, 1)
        layout.addWidget(status_group)

        # --- Display Preferences ---
        rpc_group = QGroupBox("Display Format")
        rpc_form = QFormLayout(rpc_group)
        rpc_form.setSpacing(10)

        self.display_combo = QComboBox()
        self.display_combo.addItem('App Name ("Listening to Deezer")', "name")
        self.display_combo.addItem("Song Title", "details")
        self.display_combo.addItem("Artist Name", "state")
        rpc_form.addRow("Status Line:", self.display_combo)

        self.poll_spin = QSpinBox()
        self.poll_spin.setRange(1, 15)
        self.poll_spin.setSuffix(" sec")
        rpc_form.addRow("Update Speed:", self.poll_spin)
        layout.addWidget(rpc_group)

        # --- Toggles ---
        opts_group = QGroupBox("Settings")
        opts_layout = QVBoxLayout(opts_group)
        opts_layout.setSpacing(8)

        self.chk_enabled = QCheckBox("Enable Discord Rich Presence")
        self.chk_time_bar = QCheckBox("Show live progress / time bar")
        self.chk_cover = QCheckBox("Show album cover artwork")
        self.chk_button = QCheckBox('Show "Listen on Deezer" button')
        self.chk_hide_paused = QCheckBox("Clear status when music is paused")
        self.chk_browsers = QCheckBox("Also detect Deezer playing in web browsers")
        self.chk_autostart = QCheckBox("Start automatically when Windows starts")

        for cb in (
            self.chk_enabled,
            self.chk_time_bar,
            self.chk_cover,
            self.chk_button,
            self.chk_hide_paused,
            self.chk_browsers,
            self.chk_autostart,
        ):
            opts_layout.addWidget(cb)

        layout.addWidget(opts_group)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: #383a40;")
        layout.addWidget(line)

        btn_row = QHBoxLayout()
        self.hide_btn = QPushButton("Hide to Tray")
        self.hide_btn.setObjectName("secondaryBtn")
        self.hide_btn.clicked.connect(self.hide)

        self.save_btn = QPushButton("Save & Apply")
        self.save_btn.clicked.connect(self._on_save)

        btn_row.addWidget(self.hide_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)

        self.setCentralWidget(root)

    def _load_values_into_ui(self, cfg: AppConfig) -> None:
        idx = self.display_combo.findData(cfg.status_display)
        if idx >= 0:
            self.display_combo.setCurrentIndex(idx)
        self.poll_spin.setValue(cfg.poll_interval)
        self.chk_enabled.setChecked(cfg.enabled)
        self.chk_time_bar.setChecked(cfg.show_time_bar)
        self.chk_cover.setChecked(cfg.show_cover_art)
        self.chk_button.setChecked(cfg.show_deezer_button)
        self.chk_hide_paused.setChecked(cfg.hide_when_paused)
        self.chk_browsers.setChecked(cfg.detect_browsers)
        self.chk_autostart.setChecked(cfg.start_with_windows)

    def _on_save(self) -> None:
        new_cfg = AppConfig(
            enabled=self.chk_enabled.isChecked(),
            show_time_bar=self.chk_time_bar.isChecked(),
            show_cover_art=self.chk_cover.isChecked(),
            show_deezer_button=self.chk_button.isChecked(),
            hide_when_paused=self.chk_hide_paused.isChecked(),
            detect_browsers=self.chk_browsers.isChecked(),
            status_display=self.display_combo.currentData(),
            poll_interval=self.poll_spin.value(),
            start_with_windows=self.chk_autostart.isChecked(),
        )
        save_config(new_cfg)
        set_windows_autostart(new_cfg.start_with_windows)
        self.config = new_cfg
        self.config_saved.emit(new_cfg)

    def set_discord_status(self, text: str, color: str) -> None:
        self.discord_status.setText(f"● {text}")
        self.discord_status.setStyleSheet(f"color: {color}; font-size: 12px;")

    def set_track_display(self, track: Optional[TrackInfo], cover_bytes: bytes) -> None:
        if track is None:
            self.song_label.setText("No Deezer playback detected")
            self.artist_label.setText("Open Deezer and play a track")
            self.cover_label.setPixmap(QPixmap())
            self.cover_label.setText("♪")
            return

        state_suffix = "" if track.is_playing else " (Paused)"
        self.song_label.setText(track.title)
        self.artist_label.setText(f"{track.artist}{state_suffix}")

        if cover_bytes:
            pm = QPixmap()
            if pm.loadFromData(cover_bytes):
                self.cover_label.setText("")
                self.cover_label.setPixmap(
                    pm.scaled(
                        68,
                        68,
                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                return

        self.cover_label.setPixmap(QPixmap())
        self.cover_label.setText("♪")

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()


# ---------------------------------------------------------------------------
# System Tray Controller & Single-Instance Entrypoint
# ---------------------------------------------------------------------------
class DeezerTrayApp:
    def __init__(self, start_minimized: bool) -> None:
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)
        self.app.setStyleSheet(DARK_STYLESHEET)

        # Single-instance check: if already running, bring existing window forward & exit
        probe = QLocalSocket()
        probe.connectToServer(IPC_SERVER_NAME)
        if probe.waitForConnected(250):
            if not start_minimized:
                probe.write(b"SHOW")
                probe.flush()
                probe.waitForBytesWritten(250)
            probe.disconnectFromServer()
            sys.exit(0)

        # Named Windows mutex lets Inno Setup detect a running instance on upgrade/uninstall
        self._mutex = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)

        # IPC listener so Start Menu clicks open this existing instance
        QLocalServer.removeServer(IPC_SERVER_NAME)
        self._ipc_server = QLocalServer()
        self._ipc_server.newConnection.connect(self._on_ipc_message)
        self._ipc_server.listen(IPC_SERVER_NAME)

        self.config = load_config()
        self.icon = create_tray_icon()

        self.window = SettingsWindow(self.config)
        self.window.config_saved.connect(self._apply_config)

        self.thread = QThread()
        self.worker = RPCWorker(self.config)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.status_changed.connect(self.window.set_discord_status)
        self.worker.track_changed.connect(self._on_track_update)

        self.tray = QSystemTrayIcon(self.icon, self.app)
        self.tray.setToolTip("DeezerRPC")
        self.tray.activated.connect(self._on_tray_clicked)

        menu = QMenu()
        open_act = QAction("Open Settings", menu)
        open_act.triggered.connect(self._show_settings)

        self.toggle_act = QAction(
            "Disable RPC" if self.config.enabled else "Enable RPC", menu
        )
        self.toggle_act.triggered.connect(self._toggle_rpc)

        quit_act = QAction("Quit", menu)
        quit_act.triggered.connect(self._quit)

        menu.addAction(open_act)
        menu.addAction(self.toggle_act)
        menu.addSeparator()
        menu.addAction(quit_act)
        self.tray.setContextMenu(menu)
        self.tray.show()

        self.thread.start()

        # Silent in tray on Windows boot; show window when opened manually from Start Menu
        if not start_minimized:
            self._show_settings()

    def _on_ipc_message(self) -> None:
        conn = self._ipc_server.nextPendingConnection()
        if conn:
            conn.waitForReadyRead(200)
            if conn.readAll().data() == b"SHOW":
                self._show_settings()
            conn.close()

    def _on_tray_clicked(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self.window.isVisible():
                self.window.hide()
            else:
                self._show_settings()

    def _show_settings(self) -> None:
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _toggle_rpc(self) -> None:
        self.config.enabled = not self.config.enabled
        save_config(self.config)
        self.window.chk_enabled.setChecked(self.config.enabled)
        self._apply_config(self.config)

    def _apply_config(self, cfg: AppConfig) -> None:
        self.config = cfg
        self.toggle_act.setText("Disable RPC" if cfg.enabled else "Enable RPC")
        self.worker.update_config(cfg)

    def _on_track_update(self, track: Optional[TrackInfo], cover_bytes: bytes) -> None:
        self.window.set_track_display(track, cover_bytes)
        if track:
            prefix = "Playing" if track.is_playing else "Paused"
            self.tray.setToolTip(f"Deezer RPC — {prefix}: {track.title} - {track.artist}")
        else:
            self.tray.setToolTip("DeezerRPC — Idle")

    def _quit(self) -> None:
        self.worker.stop()
        self.thread.quit()
        self.thread.wait(3000)
        self._ipc_server.close()
        self.tray.hide()
        self.app.quit()

    def run(self) -> int:
        return self.app.exec()


if __name__ == "__main__":
    minimized = "--minimized" in sys.argv
    sys.exit(DeezerTrayApp(start_minimized=minimized).run())