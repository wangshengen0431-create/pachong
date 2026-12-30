import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from config import DATA_DIR, DB_PATH


class TrackerDB:
    """SQLite 存储层：支持视频主表 UPSERT 去重 + 历史快照追踪。"""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS videos (
                bvid TEXT PRIMARY KEY,
                aid INTEGER,
                mid INTEGER NOT NULL,
                owner_name TEXT,
                title TEXT NOT NULL,
                pubdate INTEGER,
                pubdate_str TEXT,
                duration INTEGER,
                tname TEXT,
                view INTEGER DEFAULT 0,
                like_cnt INTEGER DEFAULT 0,
                coin INTEGER DEFAULT 0,
                favorite INTEGER DEFAULT 0,
                share INTEGER DEFAULT 0,
                danmaku INTEGER DEFAULT 0,
                reply INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bvid TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                view INTEGER DEFAULT 0,
                like_cnt INTEGER DEFAULT 0,
                coin INTEGER DEFAULT 0,
                favorite INTEGER DEFAULT 0,
                share INTEGER DEFAULT 0,
                danmaku INTEGER DEFAULT 0,
                reply INTEGER DEFAULT 0,
                FOREIGN KEY (bvid) REFERENCES videos(bvid)
            );

            CREATE INDEX IF NOT EXISTS idx_videos_mid_pub
                ON videos(mid, pubdate DESC);
            CREATE INDEX IF NOT EXISTS idx_snapshots_bvid_time
                ON snapshots(bvid, captured_at DESC);
            """
        )
        self.conn.commit()

    def save_video_and_snapshot(self, video: dict[str, Any], captured_at: str | None = None) -> None:
        """写入或更新视频主表，同时追加一条时间快照。"""
        now_str = captured_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO videos (
                    bvid, aid, mid, owner_name, title, pubdate, pubdate_str,
                    duration, tname, view, like_cnt, coin, favorite, share,
                    danmaku, reply, updated_at
                ) VALUES (
                    :bvid, :aid, :mid, :owner_name, :title, :pubdate, :pubdate_str,
                    :duration, :tname, :view, :like_cnt, :coin, :favorite, :share,
                    :danmaku, :reply, :updated_at
                )
                ON CONFLICT(bvid) DO UPDATE SET
                    owner_name = excluded.owner_name,
                    title = excluded.title,
                    tname = excluded.tname,
                    view = excluded.view,
                    like_cnt = excluded.like_cnt,
                    coin = excluded.coin,
                    favorite = excluded.favorite,
                    share = excluded.share,
                    danmaku = excluded.danmaku,
                    reply = excluded.reply,
                    updated_at = excluded.updated_at
                """,
                {**video, "updated_at": now_str},
            )
            self.conn.execute(
                """
                INSERT INTO snapshots (
                    bvid, captured_at, view, like_cnt, coin, favorite,
                    share, danmaku, reply
                ) VALUES (
                    :bvid, :captured_at, :view, :like_cnt, :coin, :favorite,
                    :share, :danmaku, :reply
                )
                """,
                {
                    "bvid": video["bvid"],
                    "captured_at": now_str,
                    "view": video["view"],
                    "like_cnt": video["like_cnt"],
                    "coin": video["coin"],
                    "favorite": video["favorite"],
                    "share": video["share"],
                    "danmaku": video["danmaku"],
                    "reply": video["reply"],
                },
            )

    def get_videos_by_mid(self, mid: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM videos WHERE mid = ? ORDER BY pubdate DESC",
            (mid,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_stats_summary(self, mid: int) -> dict[str, Any]:
        row = self.conn.execute(
            """
            SELECT
                COUNT(*) AS video_count,
                COALESCE(SUM(view), 0) AS total_view,
                COALESCE(SUM(like_cnt), 0) AS total_like,
                COALESCE(SUM(coin), 0) AS total_coin,
                COALESCE(SUM(favorite), 0) AS total_favorite,
                (SELECT COUNT(*) FROM snapshots s
                 JOIN videos v ON s.bvid = v.bvid
                 WHERE v.mid = ?) AS snapshot_count
            FROM videos
            WHERE mid = ?
            """,
            (mid, mid),
        ).fetchone()
        return dict(row) if row else {}

    def close(self) -> None:
        self.conn.close()
