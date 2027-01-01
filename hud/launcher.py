"""Smart-Class Always-On-Top Lecturer HUD Desktop Overlay (Windows & Linux).

Pure native PySide6 Widgets implementation (no QtWebEngine/Chromium overhead),
working reliably on Windows (including Anaconda) and Linux.

Usage:
    python hud/launcher.py --url http://127.0.0.1:8000 --session DEMO26
    python hud/launcher.py --uri "smartclass-hud://open?url=http://127.0.0.1:8000&session=DEMO26"
"""

from __future__ import annotations

import argparse
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlencode, urlparse
import urllib.request

# Ensure project root is on sys.path when invoked via protocol handler
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# Point Qt explicitly to PySide6's own plugins so Anaconda/Qt5 conflicts don't break startup
import PySide6 as _PySide6

_PYSIDE_PLUGINS = Path(_PySide6.__file__).resolve().parent / "plugins"
if _PYSIDE_PLUGINS.is_dir():
    os.environ["QT_PLUGIN_PATH"] = str(_PYSIDE_PLUGINS)
    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(_PYSIDE_PLUGINS / "platforms")

from PySide6.QtCore import QByteArray, QPoint, Qt, QTimer
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)


class SmartClassClient:
    """Lightweight session-authenticated HTTP client for Smart-Class REST API."""

    def __init__(self, base_url: str, session_code: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.session_code = session_code.strip().upper()
        self.cookies = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies)
        )

    def login(self, username: str, password: str) -> bool:
        login_url = f"{self.base_url}/accounts/login/"
        try:
            with self.opener.open(login_url, timeout=5) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            m = re.search(
                r'name=["\']csrfmiddlewaretoken["\']\s+value=["\']([^"\']+)["\']',
                html,
            )
            csrf = m.group(1) if m else ""
            data = urlencode(
                {
                    "csrfmiddlewaretoken": csrf,
                    "username": username,
                    "password": password,
                    "next": f"/lecturer/sessions/{self.session_code}/",
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                login_url,
                data=data,
                headers={"Referer": login_url},
                method="POST",
            )
            with self.opener.open(req, timeout=5) as resp:
                return "/accounts/login" not in resp.geturl()
        except Exception:
            return False

    def get_live_state(self) -> dict | None:
        url = f"{self.base_url}/api/v1/sessions/{self.session_code}/live-state/"
        try:
            with self.opener.open(url, timeout=4) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None

    def post_json(self, path: str, payload: dict | None = None) -> dict | None:
        url = f"{self.base_url}{path}"
        body = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self.opener.open(req, timeout=4) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None

    def moderate_comment(self, comment_id: int, action: str) -> None:
        self.post_json(f"/api/v1/comments/{comment_id}/moderate/", {"action": action})

    def launch_preset_poll(self, preset: str) -> None:
        titles = {
            "UNDERSTANDING": "How well do you understand this topic?",
            "PACE": "How is the lecture pace?",
            "ABCD": "Select your answer (A / B / C / D)",
            "YESNO": "Quick Yes / No Check",
        }
        self.post_json(
            f"/api/v1/sessions/{self.session_code}/polls/",
            {"question": titles.get(preset, preset), "preset_type": preset},
        )

    def activate_poll(self, poll_id: int) -> None:
        self.post_json(f"/api/v1/polls/{poll_id}/launch/")

    def close_poll(self, poll_id: int) -> None:
        self.post_json(f"/api/v1/polls/{poll_id}/close/")


class LoginDialog(QDialog):
    """Compact lecturer sign-in dialog shown once on HUD startup."""

    def __init__(self, client: SmartClassClient) -> None:
        super().__init__()
        self.client = client
        self.setWindowTitle(f"Smart-Class HUD Login — {client.session_code}")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setFixedWidth(320)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.user_input = QLineEdit("lecturer")
        self.pass_input = QLineEdit("smartclass2026")
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Username:", self.user_input)
        form.addRow("Password:", self.pass_input)
        layout.addLayout(form)

        self.error_lbl = QLabel("")
        self.error_lbl.setStyleSheet("color: #dc2626; font-size: 12px;")
        layout.addWidget(self.error_lbl)

        btn = QPushButton("Sign In & Open HUD")
        btn.clicked.connect(self._try_login)
        layout.addWidget(btn)

    def _try_login(self) -> None:
        ok = self.client.login(
            self.user_input.text().strip(), self.pass_input.text()
        )
        if ok:
            self.accept()
        else:
            self.error_lbl.setText("Login failed. Check credentials or server.")


class DraggableButton(QPushButton):
    """Button that drags its parent window when moved, or emits clicked on tap."""

    def __init__(self, text: str, parent_window: QWidget) -> None:
        super().__init__(text)
        self._win = parent_window
        self._drag_start: QPoint | None = None
        self._win_start: QPoint | None = None
        self._moved = False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.globalPosition().toPoint()
            self._win_start = self._win.pos()
            self._moved = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_start is not None and self._win_start is not None:
            delta = event.globalPosition().toPoint() - self._drag_start
            if abs(delta.x()) > 4 or abs(delta.y()) > 4:
                self._moved = True
                target = self._win_start + delta
                screen = QApplication.screenAt(event.globalPosition().toPoint()) or QApplication.primaryScreen()
                if screen is not None:
                    geo = screen.geometry()
                    max_x = geo.right() - self._win.width() + 1
                    max_y = geo.bottom() - self._win.height() + 1
                    target.setX(max(geo.left(), min(target.x(), max_x)))
                    target.setY(max(geo.top(), min(target.y(), max_y)))
                self._win.move(target)
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        was_drag = self._moved
        self._drag_start = None
        self._win_start = None
        self._moved = False
        if was_drag:
            self.setDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)


def _strip_student_id(display_name: str) -> str:
    """Remove trailing '(student_id)' while preserving '(Lecturer)'."""
    text = str(display_name or "").strip()
    if text.endswith("(Lecturer)"):
        return text
    return re.sub(r"\s*\([^)]*\)\s*$", "", text).strip() or "Student"


def _format_author(comment: dict) -> str:
    """Format author name (without student ID) or anonymous badge for the HUD."""
    if comment.get("is_anonymous_to_peers"):
        return "🕵️ Anonymous"
    raw = comment.get("author_display") or comment.get("author") or "Student"
    return f"👤 {_strip_student_id(raw)}"


class LecturerHudWindow(QWidget):
    """Frameless, transparent, always-on-top Lecturer HUD overlay."""

    def __init__(self, client: SmartClassClient) -> None:
        super().__init__()
        self.client = client
        self.mode = "minimized"  # "minimized" | "quick" | "expanded"
        self.show_resolved = False
        self.prepared_folder_open = False
        self.expanded_comment_ids: set[int] = set()
        self.latest_state: dict = {}
        self.seen_question_ids: set[int] = set()
        self.initialized_seen = False
        self.unread_queue: list[dict] = []
        self.unread_suggestions: list[dict] = []
        self.current_quick: dict | None = None
        self._orb_anchor: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(6, 6, 6, 6)
        self.root_layout.setSpacing(8)

        # ── Minimized Pill Row (SC Orb + "?" Question Alert + "!" Suggestion Alert) ──
        self.pill_widget = QWidget()
        self.pill_widget.setStyleSheet("background: transparent;")
        self.pill_row = QHBoxLayout(self.pill_widget)
        self.pill_row.setContentsMargins(0, 0, 0, 0)
        self.pill_row.setSpacing(8)

        self.orb_btn = DraggableButton("SC", self)
        self.orb_btn.setFixedSize(54, 54)
        self.orb_btn.setToolTip("Drag to move • Click to expand Smart-Class HUD")
        self.orb_btn.setStyleSheet(
            "QPushButton { background: #0f172a; color: #f8fafc; border: 2px solid #38bdf8;"
            " border-radius: 27px; font-weight: 800; font-size: 14px; }"
            "QPushButton:hover { background: #1e293b; }"
        )
        self.orb_btn.clicked.connect(self._toggle_expanded)
        self.pill_row.addWidget(self.orb_btn)

        self.q_alert_btn = QPushButton("?")
        self.q_alert_btn.setFixedSize(48, 48)
        self.q_alert_btn.setToolTip("New student question! Click to open")
        self.q_alert_btn.setStyleSheet(
            "QPushButton { background: #f59e0b; color: #ffffff; border: 2px solid #fef3c7;"
            " border-radius: 24px; font-weight: 900; font-size: 20px; }"
            "QPushButton:hover { background: #ea580c; }"
        )
        self.q_alert_btn.clicked.connect(self._open_next_question)
        self.q_alert_btn.hide()
        self.pill_row.addWidget(self.q_alert_btn)

        self.s_alert_btn = QPushButton("!")
        self.s_alert_btn.setFixedSize(48, 48)
        self.s_alert_btn.setToolTip("New student suggestion! Click to open")
        self.s_alert_btn.setStyleSheet(
            "QPushButton { background: #0ea5e9; color: #ffffff; border: 2px solid #e0f2fe;"
            " border-radius: 24px; font-weight: 900; font-size: 20px; }"
            "QPushButton:hover { background: #0284c7; }"
        )
        self.s_alert_btn.clicked.connect(self._open_next_suggestion)
        self.s_alert_btn.hide()
        self.pill_row.addWidget(self.s_alert_btn)

        self.pill_row.addStretch()
        self.root_layout.addWidget(self.pill_widget)

        # ── 1-Click Question Quick Card ──
        self.quick_card = self._build_quick_card()
        self.quick_card.hide()
        self.root_layout.addWidget(self.quick_card)

        # ── Expanded HUD Panel ──
        self.panel = self._build_panel()
        self.panel.hide()
        self.root_layout.addWidget(self.panel)

        self.setFixedSize(self.sizeHint())

        # Live polling every 2 seconds
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll_live_state)
        self.timer.start(2000)
        self._poll_live_state()

    def _build_quick_card(self) -> QFrame:
        card = QFrame()
        card.setFixedWidth(340)
        card.setStyleSheet(
            "QFrame { background: rgba(15, 23, 42, 242); border: 2px solid #f59e0b;"
            " border-radius: 14px; color: #f8fafc; }"
            "QPushButton { background: #1e293b; color: #f8fafc; border: 1px solid #475569;"
            " border-radius: 6px; padding: 5px 8px; font-weight: 600; font-size: 12px; }"
            "QPushButton:hover { background: #334155; }"
        )
        lay = QVBoxLayout(card)
        hdr = QHBoxLayout()
        self.quick_title = QLabel("❓ New Student Question")
        self.quick_title.setStyleSheet("color: #fbbf24; font-weight: 700; border: none;")
        close_btn = QPushButton("×")
        close_btn.setFixedSize(26, 26)
        close_btn.clicked.connect(lambda: self._set_mode("minimized"))
        hdr.addWidget(self.quick_title)
        hdr.addStretch()
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        self.quick_body = QLabel("")
        self.quick_body.setWordWrap(True)
        self.quick_body.setStyleSheet("font-size: 15px; border: none; padding: 6px 0;")
        lay.addWidget(self.quick_body)

        self.quick_meta = QLabel("")
        self.quick_meta.setStyleSheet("font-size: 13px; color: #94a3b8; border: none;")
        lay.addWidget(self.quick_meta)

        btns = QHBoxLayout()
        res_btn = QPushButton("✓ Resolve")
        res_btn.clicked.connect(lambda: self._quick_moderate("resolve"))
        pin_btn = QPushButton("📌 Pin Example")
        pin_btn.clicked.connect(lambda: self._quick_moderate("pin"))
        btns.addWidget(res_btn)
        btns.addWidget(pin_btn)
        lay.addLayout(btns)
        return card

    def _build_panel(self) -> QFrame:
        panel = QFrame()
        panel.setFixedSize(420, 540)
        panel.setStyleSheet(
            "QFrame { background: #0f172a; border: 1px solid #475569;"
            " border-radius: 14px; color: #f8fafc; font-size: 14px; }"
            "QLabel { border: none; color: #f8fafc; background: transparent; font-size: 14px; }"
            "QPushButton { background: #1e293b; color: #f8fafc; border: 1px solid #475569;"
            " border-radius: 6px; padding: 6px 10px; font-weight: 600; font-size: 13px; }"
            "QPushButton:hover { background: #334155; }"
            "QTabWidget::pane { border: none; background: #0f172a; }"
            "QTabBar::tab { background: #0f172a; color: #94a3b8; padding: 8px 16px; font-weight: 700; font-size: 14px; }"
            "QTabBar::tab:selected { color: #38bdf8; border-bottom: 2px solid #38bdf8; }"
            "QScrollBar:vertical { background: #0f172a; width: 8px; border-radius: 4px; }"
            "QScrollBar::handle:vertical { background: #475569; border-radius: 4px; min-height: 24px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
        )
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(10, 10, 10, 10)

        # Header
        hdr = QHBoxLayout()
        code_lbl = QLabel(f"<b>Smart-Class HUD • {self.client.session_code}</b>")
        min_btn = QPushButton("−")
        min_btn.setFixedSize(26, 26)
        min_btn.setToolTip("Minimize HUD")
        min_btn.clicked.connect(lambda: self._set_mode("minimized"))
        quit_btn = QPushButton("×")
        quit_btn.setFixedSize(26, 26)
        quit_btn.setToolTip("Close HUD")
        quit_btn.clicked.connect(self.close)
        hdr.addWidget(code_lbl)
        hdr.addStretch()
        hdr.addWidget(min_btn)
        hdr.addWidget(quit_btn)
        lay.addLayout(hdr)

        # Tabs
        self.tabs = QTabWidget()

        # Tab 1: Q&A (Dark Blue + Scrollable + Author/Anonymous + Clickable Replies)
        qa_tab = QWidget()
        qa_tab.setStyleSheet("background: #0f172a;")
        qa_lay = QVBoxLayout(qa_tab)
        qa_top = QHBoxLayout()
        self.qa_summary = QLabel("Loading…")
        self.qa_summary.setStyleSheet("color: #94a3b8; font-size: 11px;")
        self.toggle_res_btn = QPushButton("Show Resolved")
        self.toggle_res_btn.clicked.connect(self._toggle_show_resolved)
        qa_top.addWidget(self.qa_summary)
        qa_top.addStretch()
        qa_top.addWidget(self.toggle_res_btn)
        qa_lay.addLayout(qa_top)

        self.qa_scroll = QScrollArea()
        self.qa_scroll.setWidgetResizable(True)
        self.qa_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.qa_scroll.setStyleSheet(
            "QScrollArea { border: none; background: #0f172a; }"
        )
        self.qa_scroll.viewport().setStyleSheet("background: #0f172a;")
        self.qa_container = QWidget()
        self.qa_container.setStyleSheet("background: #0f172a;")
        self.qa_list_layout = QVBoxLayout(self.qa_container)
        self.qa_list_layout.setContentsMargins(0, 0, 4, 0)
        self.qa_list_layout.setSpacing(8)
        self.qa_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.qa_scroll.setWidget(self.qa_container)
        qa_lay.addWidget(self.qa_scroll)
        self.tabs.addTab(qa_tab, "Q&A")

        # Tab 2: QR Code
        qr_tab = QWidget()
        qr_tab.setStyleSheet("background: #0f172a;")
        qr_lay = QVBoxLayout(qr_tab)
        qr_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_widget = QSvgWidget()
        self.qr_widget.setFixedSize(220, 220)
        self.qr_widget.setStyleSheet("background: #ffffff; border-radius: 10px; padding: 8px;")
        self.pin_lbl = QLabel("----")
        self.pin_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pin_lbl.setStyleSheet("font-size: 26px; font-weight: 900; color: #38bdf8; letter-spacing: 5px;")
        self.qr_stats_lbl = QLabel("Checked in: 0")
        self.qr_stats_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_stats_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        qr_lay.addWidget(self.qr_widget, alignment=Qt.AlignmentFlag.AlignCenter)
        qr_lay.addWidget(self.pin_lbl)
        qr_lay.addWidget(self.qr_stats_lbl)
        self.tabs.addTab(qr_tab, "QR Code")

        # Tab 3: Polls (Active Poll + Prepared Polls Folder + Quick Presets)
        polls_tab = QWidget()
        polls_tab.setStyleSheet("background: #0f172a;")
        polls_outer = QVBoxLayout(polls_tab)

        polls_scroll = QScrollArea()
        polls_scroll.setWidgetResizable(True)
        polls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        polls_scroll.setStyleSheet("QScrollArea { border: none; background: #0f172a; }")
        polls_scroll.viewport().setStyleSheet("background: #0f172a;")

        polls_inner = QWidget()
        polls_inner.setStyleSheet("background: #0f172a;")
        polls_lay = QVBoxLayout(polls_inner)
        polls_lay.setContentsMargins(0, 0, 4, 0)
        polls_lay.setSpacing(8)
        polls_lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.poll_box = QVBoxLayout()
        polls_lay.addLayout(self.poll_box)

        # Prepared Polls Collapsible Folder
        self.prepared_folder_btn = QPushButton("📁 Prepared Polls (0) ▸")
        self.prepared_folder_btn.setStyleSheet(
            "QPushButton { text-align: left; background: #1e293b; color: #38bdf8;"
            " border: 1px solid #38bdf8; border-radius: 8px; padding: 7px 10px; font-weight: 700; }"
            "QPushButton:hover { background: #334155; }"
        )
        self.prepared_folder_btn.clicked.connect(self._toggle_prepared_folder)
        self.prepared_folder_btn.hide()
        polls_lay.addWidget(self.prepared_folder_btn)

        self.prepared_container = QWidget()
        self.prepared_container.setStyleSheet("background: transparent;")
        self.prepared_layout = QVBoxLayout(self.prepared_container)
        self.prepared_layout.setContentsMargins(6, 0, 0, 0)
        self.prepared_layout.setSpacing(6)
        self.prepared_container.hide()
        polls_lay.addWidget(self.prepared_container)

        polls_lay.addWidget(QLabel("Quick Launch Preset:"))
        preset_row1 = QHBoxLayout()
        preset_row2 = QHBoxLayout()
        for label, key, row in [
            ("Understanding", "UNDERSTANDING", preset_row1),
            ("Pace", "PACE", preset_row1),
            ("A / B / C / D", "ABCD", preset_row2),
            ("Yes / No", "YESNO", preset_row2),
        ]:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=key: self._launch_poll(k))
            row.addWidget(b)
        polls_lay.addLayout(preset_row1)
        polls_lay.addLayout(preset_row2)
        polls_lay.addStretch()

        polls_scroll.setWidget(polls_inner)
        polls_outer.addWidget(polls_scroll)
        self.tabs.addTab(polls_tab, "Polls")

        lay.addWidget(self.tabs)
        return panel

    def _clamp_to_screen(self, x: int, y: int, w: int, h: int) -> QPoint:
        screen = QApplication.screenAt(QPoint(x + w // 2, y + h // 2)) or QApplication.primaryScreen()
        if screen is None:
            return QPoint(x, y)
        geo = screen.geometry()
        cx = max(geo.left(), min(x, geo.right() - w + 1))
        cy = max(geo.top(), min(y, geo.bottom() - h + 1))
        return QPoint(cx, cy)

    def _align_pill_row(self, align_right: bool) -> None:
        while self.pill_row.count():
            self.pill_row.takeAt(0)
        if align_right:
            self.pill_row.addStretch()
            self.pill_row.addWidget(self.s_alert_btn)
            self.pill_row.addWidget(self.q_alert_btn)
            self.pill_row.addWidget(self.orb_btn)
        else:
            self.pill_row.addWidget(self.orb_btn)
            self.pill_row.addWidget(self.q_alert_btn)
            self.pill_row.addWidget(self.s_alert_btn)
            self.pill_row.addStretch()

    def _set_mode(self, new_mode: str) -> None:
        # Remember the orb's global top-left before resizing/reordering
        orb_global = self.orb_btn.mapToGlobal(QPoint(0, 0))
        if self.mode == "minimized" and new_mode != "minimized":
            self._orb_anchor = orb_global

        self.mode = new_mode
        self.quick_card.setVisible(new_mode == "quick")
        self.panel.setVisible(new_mode == "expanded")

        screen = QApplication.screenAt(orb_global) or QApplication.primaryScreen()
        geo = screen.geometry() if screen else None

        # Decide whether expanded content opens ABOVE/BELOW and LEFT/RIGHT of the SC orb
        open_above = False
        open_left = False
        if new_mode != "minimized" and geo is not None:
            content_h = self.panel.height() if new_mode == "expanded" else self.quick_card.sizeHint().height()
            space_below = geo.bottom() - (orb_global.y() + self.orb_btn.height())
            if space_below < content_h + 16:
                open_above = True
            orb_center_x = orb_global.x() + self.orb_btn.width() // 2
            if orb_center_x > geo.left() + geo.width() // 2:
                open_left = True

        self._align_pill_row(align_right=open_left)

        # Reorder pill_widget vs content so content opens above when near bottom
        self.root_layout.removeWidget(self.pill_widget)
        self.root_layout.removeWidget(self.quick_card)
        self.root_layout.removeWidget(self.panel)
        if open_above:
            self.root_layout.addWidget(self.quick_card)
            self.root_layout.addWidget(self.panel)
            self.root_layout.addWidget(self.pill_widget)
        else:
            self.root_layout.addWidget(self.pill_widget)
            self.root_layout.addWidget(self.quick_card)
            self.root_layout.addWidget(self.panel)

        self.setFixedSize(self.sizeHint())
        w, h = self.width(), self.height()

        if new_mode == "minimized":
            anchor = self._orb_anchor or orb_global
            target_x = anchor.x() - 6
            target_y = anchor.y() - 6
            self._orb_anchor = None
        else:
            # Horizontal: if on right half, keep orb on right and open panel to the left
            if open_left:
                target_x = orb_global.x() + self.orb_btn.width() - w + 6
            else:
                target_x = orb_global.x() - 6
            # Vertical: keep orb anchored at bottom if opening above, or at top if opening below
            if open_above:
                target_y = orb_global.y() + self.orb_btn.height() - h + 6
            else:
                target_y = orb_global.y() - 6

        self.move(self._clamp_to_screen(target_x, target_y, w, h))

    def _toggle_expanded(self) -> None:
        self._set_mode("minimized" if self.mode == "expanded" else "expanded")

    def _toggle_show_resolved(self) -> None:
        self.show_resolved = not self.show_resolved
        self.toggle_res_btn.setText("Hide Resolved" if self.show_resolved else "Show Resolved")
        self._render_qa()

    def _toggle_prepared_folder(self) -> None:
        self.prepared_folder_open = not self.prepared_folder_open
        self._render_polls()

    def _toggle_comment_replies(self, comment_id: int) -> None:
        if comment_id in self.expanded_comment_ids:
            self.expanded_comment_ids.remove(comment_id)
        else:
            self.expanded_comment_ids.add(comment_id)
        self._render_qa()

    def _open_next_question(self) -> None:
        if not self.unread_queue:
            return
        self.current_quick = self.unread_queue.pop(0)
        self._update_alert_button()
        self.quick_title.setText("❓ New Student Question")
        self.quick_title.setStyleSheet("color: #fbbf24; font-weight: 700; border: none;")
        self.quick_body.setText(self.current_quick.get("body", ""))
        self.quick_meta.setText(
            f"{_format_author(self.current_quick)} • ▲ {self.current_quick.get('upvotes', 0)}"
        )
        self._set_mode("quick")

    def _open_next_suggestion(self) -> None:
        if not self.unread_suggestions:
            return
        self.current_quick = self.unread_suggestions.pop(0)
        self._update_alert_button()
        self.quick_title.setText("💡 New Student Suggestion")
        self.quick_title.setStyleSheet("color: #38bdf8; font-weight: 700; border: none;")
        self.quick_body.setText(self.current_quick.get("body", ""))
        self.quick_meta.setText(
            f"{_format_author(self.current_quick)} • ▲ {self.current_quick.get('upvotes', 0)}"
        )
        self._set_mode("quick")

    def _quick_moderate(self, action: str) -> None:
        if self.current_quick:
            self.client.moderate_comment(self.current_quick["id"], action)
            self.current_quick = None
        self._set_mode("minimized")
        self._poll_live_state()

    def _moderate(self, comment_id: int, action: str) -> None:
        self.client.moderate_comment(comment_id, action)
        self._poll_live_state()

    def _launch_poll(self, preset: str) -> None:
        self.client.launch_preset_poll(preset)
        self._poll_live_state()

    def _activate_prepared_poll(self, poll_id: int) -> None:
        self.client.activate_poll(poll_id)
        self._poll_live_state()

    def _close_poll(self, poll_id: int) -> None:
        self.client.close_poll(poll_id)
        self._poll_live_state()

    def _update_alert_button(self) -> None:
        orb_global = self.orb_btn.mapToGlobal(QPoint(0, 0))
        screen = QApplication.screenAt(orb_global) or QApplication.primaryScreen()
        geo = screen.geometry() if screen else None
        on_right_half = bool(
            geo is not None
            and (orb_global.x() + self.orb_btn.width() // 2) > (geo.left() + geo.width() // 2)
        )
        self._align_pill_row(align_right=on_right_half)

        q_count = len(self.unread_queue)
        if q_count > 0:
            self.q_alert_btn.setText(f"? {q_count}" if q_count > 1 else "?")
            self.q_alert_btn.show()
        else:
            self.q_alert_btn.hide()

        s_count = len(self.unread_suggestions)
        if s_count > 0:
            self.s_alert_btn.setText(f"! {s_count}" if s_count > 1 else "!")
            self.s_alert_btn.show()
        else:
            self.s_alert_btn.hide()

        self.setFixedSize(self.sizeHint())
        # Shift window so the SC orb stays pinned at its exact screen position
        new_orb_global = self.orb_btn.mapToGlobal(QPoint(0, 0))
        dx = orb_global.x() - new_orb_global.x()
        dy = orb_global.y() - new_orb_global.y()
        self.move(
            self._clamp_to_screen(self.x() + dx, self.y() + dy, self.width(), self.height())
        )

    def _poll_live_state(self) -> None:
        data = self.client.get_live_state()
        if not data:
            return
        self.latest_state = data

        comments = data.get("comments", [])
        if not self.initialized_seen:
            for c in comments:
                self.seen_question_ids.add(c["id"])
            self.initialized_seen = True
        else:
            added = False
            for c in comments:
                cid = c["id"]
                if cid not in self.seen_question_ids:
                    self.seen_question_ids.add(cid)
                    if not c.get("is_resolved") and not c.get("is_hidden"):
                        if c.get("category") == "QUESTION":
                            self.unread_queue.append(c)
                            added = True
                        elif c.get("category") == "SUGGESTION":
                            self.unread_suggestions.append(c)
                            added = True
            if added:
                self._update_alert_button()

        self._render_qa()
        self._render_qr()
        self._render_polls()

    def _render_qa(self) -> None:
        comments = self.latest_state.get("comments", [])
        open_count = sum(
            1 for c in comments if not c.get("is_resolved") and not c.get("is_hidden")
        )
        self.qa_summary.setText(f"{open_count} open • {len(comments)} total")

        while self.qa_list_layout.count():
            item = self.qa_list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        filtered = [
            c
            for c in comments
            if not c.get("is_hidden") and (self.show_resolved or not c.get("is_resolved"))
        ]
        filtered.sort(
            key=lambda c: (c.get("created_at", ""), c.get("id", 0)),
            reverse=True,
        )
        if not filtered:
            self.qa_list_layout.addWidget(QLabel("No open questions yet."))
            return

        for c in filtered:
            cid = c["id"]
            replies = c.get("replies") or []
            is_open = cid in self.expanded_comment_ids

            box = QFrame()
            border = "#a855f7" if c.get("is_pinned") else "#334155"
            box.setStyleSheet(
                f"QFrame {{ background: #1e293b; border: 1px solid {border}; border-radius: 8px; padding: 6px; }}"
            )
            bl = QVBoxLayout(box)
            bl.setSpacing(4)

            body = QLabel(c.get("body", ""))
            body.setWordWrap(True)
            body.setStyleSheet("font-size: 15px; color: #f8fafc;")

            pin_prefix = "📌 " if c.get("is_pinned") else ""
            meta = QLabel(
                f"{pin_prefix}{_format_author(c)} • ▲ {c.get('upvotes', 0)}"
            )
            meta.setWordWrap(True)
            meta.setStyleSheet("color: #94a3b8; font-size: 13px;")

            bl.addWidget(body)
            bl.addWidget(meta)

            # Action buttons row
            row = QHBoxLayout()
            r_btn = QPushButton("Reopen" if c.get("is_resolved") else "✓ Resolve")
            r_btn.clicked.connect(lambda _=False, i=cid: self._moderate(i, "resolve"))
            p_btn = QPushButton("Unpin" if c.get("is_pinned") else "📌 Pin")
            p_btn.clicked.connect(lambda _=False, i=cid: self._moderate(i, "pin"))
            h_btn = QPushButton("Hide")
            h_btn.clicked.connect(lambda _=False, i=cid: self._moderate(i, "hide"))
            row.addWidget(r_btn)
            row.addWidget(p_btn)
            row.addWidget(h_btn)
            bl.addLayout(row)

            # Clickable Comments / Replies toggle
            arrow = "▾" if is_open else "▸"
            rep_btn = QPushButton(f"💬 Comments ({len(replies)}) {arrow}")
            rep_btn.setStyleSheet(
                "QPushButton { text-align: left; background: #0f172a; color: #38bdf8;"
                " border: 1px solid #334155; border-radius: 6px; padding: 4px 8px; font-size: 11px; }"
                "QPushButton:hover { background: #1e293b; }"
            )
            rep_btn.clicked.connect(
                lambda _=False, i=cid: self._toggle_comment_replies(i)
            )
            bl.addWidget(rep_btn)

            if is_open:
                if not replies:
                    no_rep = QLabel("No comments yet.")
                    no_rep.setStyleSheet("color: #64748b; font-size: 11px; padding-left: 8px;")
                    bl.addWidget(no_rep)
                else:
                    for rep in replies:
                        rep_author = (
                            "🕵️ Anonymous"
                            if rep.get("public_author_display") == "Anonymous Peer"
                            else _strip_student_id(rep.get("author_display", "User"))
                        )
                        rep_lbl = QLabel(
                            f"<b>{rep_author}:</b> {rep.get('body', '')}"
                        )
                        rep_lbl.setWordWrap(True)
                        rep_lbl.setStyleSheet(
                            "background: #0f172a; color: #e2e8f0; font-size: 13px;"
                            " border-left: 2px solid #38bdf8; padding: 5px 8px; border-radius: 4px;"
                        )
                        bl.addWidget(rep_lbl)

            self.qa_list_layout.addWidget(box)

    def _render_qr(self) -> None:
        svg = self.latest_state.get("qr_svg")
        if svg:
            self.qr_widget.load(QByteArray(svg.encode("utf-8")))
        self.pin_lbl.setText(str(self.latest_state.get("pin") or "----"))
        checked = self.latest_state.get("checked_in_count", 0)
        enrolled = self.latest_state.get("enrolled_count", 0)
        secs = self.latest_state.get("seconds_remaining", 0)
        self.qr_stats_lbl.setText(
            f"Checked in: {checked} / {enrolled} • Refreshes in {secs}s"
        )

    def _render_polls(self) -> None:
        while self.poll_box.count():
            item = self.poll_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        poll = self.latest_state.get("active_poll")
        if not poll:
            self.poll_box.addWidget(QLabel("No active poll right now."))
        else:
            q_lbl = QLabel(f"<b>{poll.get('question', '')}</b>")
            q_lbl.setWordWrap(True)
            self.poll_box.addWidget(q_lbl)
            for opt in poll.get("options", []):
                pct = int(round(opt.get("percentage", 0)))
                self.poll_box.addWidget(
                    QLabel(f"{opt.get('label', '')} — {opt.get('vote_count', 0)} ({pct}%)")
                )
                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setValue(pct)
                bar.setTextVisible(False)
                bar.setFixedHeight(8)
                self.poll_box.addWidget(bar)

            close_btn = QPushButton("Close Poll")
            pid = poll["id"]
            close_btn.clicked.connect(lambda _=False, i=pid: self._close_poll(i))
            self.poll_box.addWidget(close_btn)

        # Prepared Polls Collapsible Folder
        prepared = self.latest_state.get("prepared_polls") or []
        while self.prepared_layout.count():
            item = self.prepared_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not prepared:
            self.prepared_folder_btn.hide()
            self.prepared_container.hide()
        else:
            arrow = "▾" if self.prepared_folder_open else "▸"
            self.prepared_folder_btn.setText(
                f"📁 Prepared Polls ({len(prepared)}) {arrow}"
            )
            self.prepared_folder_btn.show()
            self.prepared_container.setVisible(self.prepared_folder_open)

            if self.prepared_folder_open:
                for p in prepared:
                    card = QFrame()
                    card.setStyleSheet(
                        "QFrame { background: #1e293b; border: 1px solid #334155;"
                        " border-radius: 8px; padding: 6px; }"
                    )
                    cl = QHBoxLayout(card)
                    ql = QLabel(p.get("question", "Prepared Poll"))
                    ql.setWordWrap(True)
                    ql.setStyleSheet("font-size: 12px;")
                    launch_btn = QPushButton("▶ Launch")
                    launch_btn.setFixedWidth(82)
                    pid = p["id"]
                    launch_btn.clicked.connect(
                        lambda _=False, i=pid: self._activate_prepared_poll(i)
                    )
                    cl.addWidget(ql)
                    cl.addWidget(launch_btn)
                    self.prepared_layout.addWidget(card)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Launch the Smart-Class always-on-top Lecturer HUD."
    )
    parser.add_argument(
        "--uri",
        default="",
        help="Protocol URI, e.g. smartclass-hud://open?url=http://127.0.0.1:8000&session=ABC123",
    )
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000",
        help="Base URL of the Smart-Class server (default: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--session",
        default="",
        help="Lecture session code (e.g., ABC123)",
    )
    return parser.parse_args(argv)


def resolve_connection(args: argparse.Namespace) -> tuple[str, str]:
    base = args.url.rstrip("/")
    code = args.session.strip().upper()
    if args.uri:
        parsed = urlparse(args.uri)
        qs = parse_qs(parsed.query)
        if qs.get("url"):
            base = qs["url"][0].rstrip("/")
        if qs.get("session"):
            code = qs["session"][0].strip().upper()
    if not code:
        raise SystemExit("Error: --session or --uri with session=... is required.")
    return base, code


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    base_url, session_code = resolve_connection(args)

    app = QApplication(sys.argv)
    client = SmartClassClient(base_url, session_code)

    # Try default demo credentials silently first, otherwise prompt
    if not client.login("lecturer", "smartclass2026"):
        dlg = LoginDialog(client)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return 0

    win = LecturerHudWindow(client)
    win.move(40, 120)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
