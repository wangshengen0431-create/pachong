import argparse
import asyncio
import csv
import sys
from datetime import datetime
from pathlib import Path

from config import DATA_DIR, DEFAULT_LIMIT, DEFAULT_MID
from db import TrackerDB
from fetcher import crawl_up_videos
from visualizer import generate_up_dashboard


def export_csv(videos: list[dict], mid: int) -> Path:
    """导出 UTF-8-SIG 编码 CSV（Windows Excel 直接双击打开无中文乱码）。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = DATA_DIR / f"videos_{mid}.csv"
    fields = [
        "bvid", "title", "owner_name", "tname", "pubdate_str", "duration",
        "view", "like_cnt", "coin", "favorite", "share", "danmaku", "reply",
        "updated_at",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(videos)
    return csv_path


async def run_tracker(mid: int, limit: int, make_plot: bool = True) -> None:
    print(f"=== 启动 B 站 UP 主数据追踪器（UID={mid}, 上限={limit}）===")
    print("[1/4] 正在异步并发采集投稿列表与详情...")
    videos, total_count, elapsed = await crawl_up_videos(mid, limit=limit)

    if not videos:
        print(f"[提示] UID={mid} 未采集到公开视频（接口总计 {total_count} 条）。")
        return

    owner_name = videos[0]["owner_name"]
    print(f"      UP 主：{owner_name} | 成功采集 {len(videos)}/{total_count} 条，耗时 {elapsed:.2f}s")

    print("[2/4] 正在写入 SQLite（主表 UPSERT 去重 + 追加历史快照）...")
    batch_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db = TrackerDB()
    try:
        for v in videos:
            db.save_video_and_snapshot(v, captured_at=batch_time)

        summary = db.get_stats_summary(mid)
        stored_videos = db.get_videos_by_mid(mid)

        print(
            f"      入库完成：主表 {summary['video_count']} 条 | 历史快照累计 {summary['snapshot_count']} 条"
        )
        print(
            f"      汇总数据：总播放 {summary['total_view']:,} | 总点赞 {summary['total_like']:,} "
            f"| 总投币 {summary['total_coin']:,} | 总收藏 {summary['total_favorite']:,}"
        )

        print("[3/4] 正在导出 Excel 友好型 CSV 报表...")
        csv_path = export_csv(stored_videos, mid)
        print(f"      已导出：{csv_path}")

        if make_plot:
            print("[4/4] 正在生成四宫格可视化数据看板...")
            dash_path = generate_up_dashboard(db, mid)
            print(f"      已生成：{dash_path}")
        else:
            print("[4/4] 已跳过绘图（--no-plot）。")
    finally:
        db.close()

    print("\n=== 本次追踪任务圆满完成 ===")


def main() -> None:
    parser = argparse.ArgumentParser(description="B 站 UP 主数据追踪器（异步并发 + SQLite + 可视化）")
    parser.add_argument("--mid", type=int, default=DEFAULT_MID, help=f"UP 主 UID（默认 {DEFAULT_MID}）")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help=f"最多采集最新视频条数（默认 {DEFAULT_LIMIT}）")
    parser.add_argument("--no-plot", action="store_true", help="仅抓取入库，不生成图表")
    args = parser.parse_args()

    try:
        asyncio.run(run_tracker(args.mid, args.limit, make_plot=not args.no_plot))
    except Exception as e:
        print(f"\n[运行失败] {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
