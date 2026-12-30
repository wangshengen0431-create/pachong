import asyncio
import csv
import io
import json
import os
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import qrcode
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from auth import load_cookies_dict
from config import AUTH_FILE, DATA_DIR, DEFAULT_HEADERS, DEFAULT_LIMIT, DEFAULT_MID, LOCAL_AUTH_FILE
from db import TrackerDB
from fetcher import crawl_up_videos
from visualizer import generate_up_dashboard

QR_GEN_API = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
QR_POLL_API = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"

DARK_QSS = """
QMainWindow, QDialog {
    background-color: #0F172A;
    color: #F8FAFC;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
}
QWidget {
    color: #F8FAFC;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
}
QFrame#Card {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 10px;
}
QFrame#TopBar {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 10px;
}
QLineEdit, QSpinBox {
    background-color: #0F172A;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 6px 10px;
    color: #F8FAFC;
    font-size: 13px;
}
QLineEdit:focus, QSpinBox:focus {
    border: 1px solid #38BDF8;
}
QPushButton {
    background-color: #334155;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 7px 14px;
    color: #F8FAFC;
    font-size: 13px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #475569;
}
QPushButton:disabled {
    background-color: #1E293B;
    color: #64748B;
    border-color: #334155;
}
QPushButton#PrimaryBtn {
    background-color: #0284C7;
    border: 1px solid #38BDF8;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0369A1;
}
QPushButton#AccentBtn {
    background-color: #B45309;
    border: 1px solid #F59E0B;
    color: #FFFFFF;
}
QPushButton#AccentBtn:hover {
    background-color: #92400E;
}
QTabWidget::pane {
    border: 1px solid #334155;
    border-radius: 8px;
    background-color: #1E293B;
}
QTabBar::tab {
    background-color: #0F172A;
    color: #94A3B8;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    border: 1px solid #334155;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1E293B;
    color: #38BDF8;
    border-bottom-color: #1E293B;
}
QTableWidget {
    background-color: #1E293B;
    alternate-background-color: #172033;
    gridline-color: #334155;
    border: none;
    selection-background-color: #0369A1;
    selection-color: #FFFFFF;
    font-size: 12.5px;
}
QHeaderView::section {
    background-color: #0F172A;
    color: #CBD5E1;
    padding: 7px;
    border: none;
    border-right: 1px solid #334155;
    border-bottom: 1px solid #334155;
    font-weight: 600;
}
QProgressBar {
    background-color: #0F172A;
    border: 1px solid #334155;
    border-radius: 5px;
    text-align: center;
    color: #F8FAFC;
    height: 18px;
    font-size: 11px;
}
QProgressBar::chunk {
    background-color: #38BDF8;
    border-radius: 4px;
}
QTextEdit {
    background-color: #0B1120;
    border: none;
    color: #E2E8F0;
    font-family: "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px;
    padding: 8px;
}
"""


def fmt_duration(sec: int) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class NumericItem(QTableWidgetItem):
    """支持按真实数值排序的表格单元格。"""

    def __init__(self, display_text: str, sort_value: float) -> None:
        super().__init__(display_text)
        self.sort_value = sort_value
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, NumericItem):
            return self.sort_value < other.sort_value
        return super().__lt__(other)


class TrackerWorker(QThread):
    """后台采集 + SQLite 入库 + 可视化看板线程，避免阻塞 UI。"""

    log_signal = Signal(str)
    progress_signal = Signal(int, str)
    finished_signal = Signal(dict)
    error_signal = Signal(str)

    def __init__(self, mid: int, limit: int) -> None:
        super().__init__()
        self.mid = mid
        self.limit = limit

    def run(self) -> None:
        try:
            self.progress_signal.emit(10, "正在初始化 Wbi 签名并拉取投稿列表...")
            self.log_signal.emit(f"开始追踪 UP 主 UID={self.mid}（上限 {self.limit} 条）...")

            videos, total_count, elapsed = asyncio.run(crawl_up_videos(self.mid, limit=self.limit))
            if not videos:
                raise RuntimeError(f"UID={self.mid} 未采集到公开视频（接口总计 {total_count} 条）。")

            owner_name = videos[0].get("owner_name") or f"UID_{self.mid}"
            self.progress_signal.emit(60, f"已采集 {len(videos)}/{total_count} 条，正在写入 SQLite...")
            self.log_signal.emit(
                f"采集完成：UP 主「{owner_name}」，成功 {len(videos)}/{total_count} 条，耗时 {elapsed:.2f}s"
            )

            batch_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            db = TrackerDB()
            try:
                for v in videos:
                    db.save_video_and_snapshot(v, captured_at=batch_time)
                stored_videos = db.get_videos_by_mid(self.mid)
                summary = db.get_stats_summary(self.mid)

                self.progress_signal.emit(80, "正在绘制四宫格可视化数据看板...")
                dash_path = generate_up_dashboard(db, self.mid)
                self.log_signal.emit(f"可视化看板已生成：{dash_path}")
            finally:
                db.close()

            self.progress_signal.emit(100, "采集与分析全部完成！")
            self.finished_signal.emit(
                {
                    "mid": self.mid,
                    "owner_name": owner_name,
                    "videos": stored_videos,
                    "summary": summary,
                    "dashboard_path": str(dash_path),
                    "elapsed": elapsed,
                }
            )
        except Exception as e:
            self.error_signal.emit(f"{type(e).__name__}: {e}")


class QRPollWorker(QThread):
    """使用 B 站官方 Web 二维码接口完成客户端内原生扫码登录（无需浏览器）。"""

    qr_ready = Signal(bytes, str)
    status_changed = Signal(str)
    login_success = Signal(str)
    login_failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0) as client:
                r = client.get(QR_GEN_API)
                r.raise_for_status()
                payload = r.json()
                if payload.get("code") != 0:
                    raise RuntimeError(f"二维码获取失败：{payload}")

                qr_url = payload["data"]["url"]
                qrcode_key = payload["data"]["qrcode_key"]

                img = qrcode.make(qr_url)
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                self.qr_ready.emit(buf.getvalue(), "请使用 B 站手机 App 扫码登录")

                start = time.time()
                while not self._stop and (time.time() - start) < 180:
                    time.sleep(2)
                    pr = client.get(QR_POLL_API, params={"qrcode_key": qrcode_key})
                    pr.raise_for_status()
                    pdata = pr.json().get("data") or {}
                    code = pdata.get("code")

                    if code == 86101:
                        self.status_changed.emit("等待手机 B 站扫码...")
                    elif code == 86090:
                        self.status_changed.emit("已扫码，请在手机上点击确认登录...")
                    elif code == 86038:
                        self.login_failed.emit("二维码已失效，请重新打开扫码窗口。")
                        return
                    elif code == 0:
                        # 额外访问一次主站补齐 buvid3 等风控 Cookie
                        client.get("https://www.bilibili.com/")
                        cookies_list = [
                            {
                                "name": c.name,
                                "value": c.value,
                                "domain": c.domain or ".bilibili.com",
                                "path": c.path or "/",
                            }
                            for c in client.cookies.jar
                        ]
                        LOCAL_AUTH_FILE.write_text(
                            json.dumps({"cookies": cookies_list}, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        self.login_success.emit(str(LOCAL_AUTH_FILE))
                        return
                if not self._stop:
                    self.login_failed.emit("扫码超时，请重试。")
        except Exception as e:
            self.login_failed.emit(f"{type(e).__name__}: {e}")


class QRLoginDialog(QDialog):
    """内置 B 站扫码登录弹窗。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("扫码登录 B 站")
        self.setFixedSize(340, 410)
        self.saved_path = ""

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(14)

        title = QLabel("手机 B 站扫码登录")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #38BDF8;")
        layout.addWidget(title)

        self.qr_label = QLabel("正在生成二维码...")
        self.qr_label.setFixedSize(240, 240)
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setStyleSheet("background-color: #FFFFFF; color: #0F172A; border-radius: 10px;")
        layout.addWidget(self.qr_label, alignment=Qt.AlignmentFlag.AlignCenter)

        self.status_label = QLabel("连接 B 站登录接口中...")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #CBD5E1; font-size: 12.5px;")
        layout.addWidget(self.status_label)

        close_btn = QPushButton("取消")
        close_btn.clicked.connect(self.reject)
        layout.addWidget(close_btn)

        self.worker = QRPollWorker()
        self.worker.qr_ready.connect(self._on_qr_ready)
        self.worker.status_changed.connect(self.status_label.setText)
        self.worker.login_success.connect(self._on_success)
        self.worker.login_failed.connect(self._on_failed)
        self.worker.start()

    def _on_qr_ready(self, png_bytes: bytes, msg: str) -> None:
        img = QImage.fromData(png_bytes)
        pix = QPixmap.fromImage(img).scaled(
            224, 224, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        self.qr_label.setPixmap(pix)
        self.status_label.setText(msg)

    def _on_success(self, path: str) -> None:
        self.saved_path = path
        self.accept()

    def _on_failed(self, err: str) -> None:
        self.status_label.setStyleSheet("color: #F87171; font-size: 12.5px;")
        self.status_label.setText(err)

    def closeEvent(self, event) -> None:
        self.worker.stop()
        self.worker.wait(1500)
        super().closeEvent(event)


class BiliTrackerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("BiliTracker — B站 UP 主数据分析桌面客户端")
        self.resize(1240, 820)

        self.current_videos: list[dict[str, Any]] = []
        self.current_mid: int = DEFAULT_MID
        self.current_dash_path: str = ""
        self.worker: TrackerWorker | None = None

        self._build_ui()
        self._refresh_login_badge()
        self._load_cached_data(DEFAULT_MID)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # 1. 顶部控制栏
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(14, 10, 14, 10)
        top_layout.setSpacing(10)

        top_layout.addWidget(QLabel("UP主 UID:"))
        self.mid_input = QLineEdit(str(DEFAULT_MID))
        self.mid_input.setPlaceholderText("输入 B 站 UP 主数字 UID")
        self.mid_input.setFixedWidth(150)
        top_layout.addWidget(self.mid_input)

        top_layout.addWidget(QLabel("采集条数:"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 100)
        self.limit_spin.setValue(DEFAULT_LIMIT)
        self.limit_spin.setFixedWidth(72)
        top_layout.addWidget(self.limit_spin)

        self.start_btn = QPushButton("开始采集分析")
        self.start_btn.setObjectName("PrimaryBtn")
        self.start_btn.clicked.connect(self.start_crawl)
        top_layout.addWidget(self.start_btn)

        self.login_btn = QPushButton("扫码登录 B 站")
        self.login_btn.setObjectName("AccentBtn")
        self.login_btn.clicked.connect(self.open_qr_login)
        top_layout.addWidget(self.login_btn)

        self.login_badge = QLabel()
        self.login_badge.setStyleSheet("padding: 4px 10px; border-radius: 10px; font-size: 12px; font-weight: 600;")
        top_layout.addWidget(self.login_badge)

        top_layout.addStretch()

        self.export_btn = QPushButton("导出 CSV")
        self.export_btn.clicked.connect(self.export_csv_dialog)
        top_layout.addWidget(self.export_btn)

        self.open_dir_btn = QPushButton("打开数据目录")
        self.open_dir_btn.clicked.connect(self.open_data_dir)
        top_layout.addWidget(self.open_dir_btn)

        root.addWidget(top_bar)

        # 2. KPI 指标卡片行
        kpi_layout = QHBoxLayout()
        kpi_layout.setSpacing(12)
        self.kpi_owner = self._make_kpi_card("当前追踪 UP 主", "—", "#38BDF8")
        self.kpi_views = self._make_kpi_card("累计播放量", "0", "#F59E0B")
        self.kpi_sanlian = self._make_kpi_card("累计三连（赞/币/藏）", "0 / 0 / 0", "#F43F5E")
        self.kpi_rate = self._make_kpi_card("整体三连转化率", "0.00%", "#10B981")
        for card, _ in (self.kpi_owner, self.kpi_views, self.kpi_sanlian, self.kpi_rate):
            kpi_layout.addWidget(card)
        root.addLayout(kpi_layout)

        # 3. 进度条
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setFormat("就绪 — 输入 UP 主 UID 点击「开始采集分析」")
        root.addWidget(self.progress)

        # 4. 主内容多标签页
        self.tabs = QTabWidget()

        # Tab 1: 视频数据表
        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels(
            ["BV号", "视频标题", "发布时间", "时长", "播放量", "点赞", "投币", "收藏", "评论", "三连率(%)"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.cellDoubleClicked.connect(self._on_table_double_click)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (0, 2, 3, 4, 5, 6, 7, 8, 9):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.tabs.addTab(self.table, "视频数据明细（双击可打开视频）")

        # Tab 2: 可视化看板
        dash_tab = QWidget()
        dash_layout = QVBoxLayout(dash_tab)
        dash_layout.setContentsMargins(10, 10, 10, 10)
        self.dash_scroll = QScrollArea()
        self.dash_scroll.setWidgetResizable(True)
        self.dash_scroll.setStyleSheet("border: none; background-color: #0F172A;")
        self.dash_label = QLabel("尚无可展示看板，请先点击「开始采集分析」。")
        self.dash_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dash_label.setStyleSheet("color: #94A3B8; font-size: 14px;")
        self.dash_scroll.setWidget(self.dash_label)
        dash_layout.addWidget(self.dash_scroll)
        self.tabs.addTab(dash_tab, "四宫格量化看板")

        # Tab 3: 运行日志
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.tabs.addTab(self.log_box, "运行日志")

        root.addWidget(self.tabs, stretch=1)

    def _make_kpi_card(self, title: str, value: str, accent: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(4)
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
        v_lbl = QLabel(value)
        v_lbl.setStyleSheet(f"color: {accent}; font-size: 18px; font-weight: bold;")
        lay.addWidget(t_lbl)
        lay.addWidget(v_lbl)
        return card, v_lbl

    def _append_log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.append(f"[{ts}] {msg}")

    def _refresh_login_badge(self) -> None:
        # 优先检测程序同目录 auth.json，其次兼容旧路径
        auth_file = LOCAL_AUTH_FILE if LOCAL_AUTH_FILE.exists() else AUTH_FILE
        cookies = load_cookies_dict(auth_file)
        if "SESSDATA" in cookies:
            self.login_badge.setText(f"已登录 ({len(cookies)} Cookies)")
            self.login_badge.setStyleSheet(
                "background-color: #064E3B; color: #6EE7B7; border: 1px solid #10B981; "
                "padding: 4px 10px; border-radius: 10px; font-size: 12px; font-weight: 600;"
            )
        else:
            self.login_badge.setText("未登录（建议扫码）")
            self.login_badge.setStyleSheet(
                "background-color: #451A03; color: #FCD34D; border: 1px solid #F59E0B; "
                "padding: 4px 10px; border-radius: 10px; font-size: 12px; font-weight: 600;"
            )

    def _load_cached_data(self, mid: int) -> None:
        try:
            db = TrackerDB()
            videos = db.get_videos_by_mid(mid)
            summary = db.get_stats_summary(mid)
            db.close()
            if videos:
                owner = videos[0].get("owner_name") or f"UID_{mid}"
                dash = DATA_DIR / f"dashboard_{mid}.png"
                self._render_results(mid, owner, videos, summary, str(dash) if dash.exists() else "")
                self._append_log(f"已自动加载本地 SQLite 历史数据：UP 主「{owner}」（{len(videos)} 条视频）。")
        except Exception as e:
            self._append_log(f"加载缓存数据提示：{e}")

    def _render_results(
        self,
        mid: int,
        owner_name: str,
        videos: list[dict[str, Any]],
        summary: dict[str, Any],
        dash_path: str,
    ) -> None:
        self.current_mid = mid
        self.current_videos = videos
        self.current_dash_path = dash_path

        total_view = summary.get("total_view", 0)
        total_like = summary.get("total_like", 0)
        total_coin = summary.get("total_coin", 0)
        total_fav = summary.get("total_favorite", 0)
        rate = (total_like + total_coin + total_fav) / total_view * 100 if total_view else 0.0

        self.kpi_owner[1].setText(f"{owner_name}（{len(videos)} 条）")
        self.kpi_views[1].setText(f"{total_view:,}")
        self.kpi_sanlian[1].setText(f"{total_like:,} / {total_coin:,} / {total_fav:,}")
        self.kpi_rate[1].setText(f"{rate:.2f}%")

        # 填充表格
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(videos))
        for row, v in enumerate(videos):
            vw = v["view"] or 1
            sl_rate = (v["like_cnt"] + v["coin"] + v["favorite"]) / vw * 100
            self.table.setItem(row, 0, QTableWidgetItem(v["bvid"]))
            self.table.setItem(row, 1, QTableWidgetItem(v["title"]))
            self.table.setItem(row, 2, QTableWidgetItem(v.get("pubdate_str", "")))
            self.table.setItem(row, 3, NumericItem(fmt_duration(v["duration"]), v["duration"]))
            self.table.setItem(row, 4, NumericItem(f"{v['view']:,}", v["view"]))
            self.table.setItem(row, 5, NumericItem(f"{v['like_cnt']:,}", v["like_cnt"]))
            self.table.setItem(row, 6, NumericItem(f"{v['coin']:,}", v["coin"]))
            self.table.setItem(row, 7, NumericItem(f"{v['favorite']:,}", v["favorite"]))
            self.table.setItem(row, 8, NumericItem(f"{v['reply']:,}", v["reply"]))
            self.table.setItem(row, 9, NumericItem(f"{sl_rate:.2f}%", sl_rate))
        self.table.setSortingEnabled(True)

        # 加载看板图
        if dash_path and Path(dash_path).exists():
            pix = QPixmap(dash_path)
            if not pix.isNull():
                scaled = pix.scaledToWidth(1140, Qt.TransformationMode.SmoothTransformation)
                self.dash_label.setPixmap(scaled)

    def start_crawl(self) -> None:
        mid_text = self.mid_input.text().strip()
        if not mid_text.isdigit():
            QMessageBox.warning(self, "输入错误", "请输入纯数字的 B 站 UP 主 UID！")
            return

        mid = int(mid_text)
        limit = self.limit_spin.value()
        self.start_btn.setEnabled(False)
        self.progress.setValue(5)
        self.progress.setFormat("启动后台采集线程...")

        self.worker = TrackerWorker(mid, limit)
        self.worker.log_signal.connect(self._append_log)
        self.worker.progress_signal.connect(self._on_progress)
        self.worker.finished_signal.connect(self._on_finished)
        self.worker.error_signal.connect(self._on_error)
        self.worker.start()

    def _on_progress(self, val: int, text: str) -> None:
        self.progress.setValue(val)
        self.progress.setFormat(f"{val}% — {text}")

    def _on_finished(self, res: dict) -> None:
        self.start_btn.setEnabled(True)
        self._render_results(
            res["mid"],
            res["owner_name"],
            res["videos"],
            res["summary"],
            res["dashboard_path"],
        )
        self.tabs.setCurrentIndex(1)  # 自动切到四宫格看板展示视觉效果

    def _on_error(self, err: str) -> None:
        self.start_btn.setEnabled(True)
        self.progress.setValue(0)
        self.progress.setFormat("采集失败，请查看日志")
        self._append_log(f"[错误] {err}")
        QMessageBox.critical(self, "采集失败", err)

    def open_qr_login(self) -> None:
        dlg = QRLoginDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._append_log(f"扫码登录成功！Cookie 已保存到：{dlg.saved_path}")
            self._refresh_login_badge()
            QMessageBox.information(self, "登录成功", "B 站登录态已保存，现在可以直接采集任意 UP 主数据！")

    def _on_table_double_click(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item:
            webbrowser.open(f"https://www.bilibili.com/video/{item.text()}/")

    def export_csv_dialog(self) -> None:
        if not self.current_videos:
            QMessageBox.information(self, "提示", "当前没有可导出的视频数据，请先采集。")
            return
        default_name = str(DATA_DIR / f"videos_{self.current_mid}.csv")
        path, _ = QFileDialog.getSaveFileName(self, "导出 CSV 报表", default_name, "CSV 文件 (*.csv)")
        if not path:
            return
        fields = [
            "bvid", "title", "owner_name", "tname", "pubdate_str", "duration",
            "view", "like_cnt", "coin", "favorite", "share", "danmaku", "reply", "updated_at",
        ]
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(self.current_videos)
        self._append_log(f"已导出 CSV：{path}")
        QMessageBox.information(self, "导出成功", f"报表已保存到：\n{path}")

    def open_data_dir(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(DATA_DIR))


def main() -> None:
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(DARK_QSS)
    win = BiliTrackerWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
