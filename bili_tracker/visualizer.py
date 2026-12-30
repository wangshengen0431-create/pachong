from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

from config import DATA_DIR
from db import TrackerDB


def find_chinese_font() -> str:
    for path in (
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
    ):
        if Path(path).exists():
            return path
    raise FileNotFoundError("未找到可用的 Windows 中文字体。")


def _short_title(title: str, max_len: int = 14) -> str:
    return title if len(title) <= max_len else title[: max_len - 1] + "…"


def generate_up_dashboard(db: TrackerDB, mid: int) -> Path:
    """从 SQLite 读取指定 UP 主的视频数据，生成四宫格量化分析看板。"""
    videos = db.get_videos_by_mid(mid)
    if not videos:
        raise ValueError(f"数据库中未找到 UID={mid} 的视频记录，无法生成看板。")

    summary = db.get_stats_summary(mid)
    owner_name = videos[0].get("owner_name") or f"UID_{mid}"
    font_prop = font_manager.FontProperties(fname=find_chinese_font())
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(16, 10), dpi=160)
    fig.patch.set_facecolor("#0F172A")
    fig.suptitle(
        f"UP主「{owner_name}」(UID: {mid}) 投稿数据追踪看板 — 共 {summary['video_count']} 条视频 | 累计播放 {summary['total_view']:,}",
        fontproperties=font_prop,
        fontsize=15.5,
        fontweight="bold",
        color="#F8FAFC",
        y=0.97,
    )

    for ax in axes.flat:
        ax.set_facecolor("#1E293B")
        ax.tick_params(colors="#CBD5E1", labelsize=9)
        for spine in ax.spines.values():
            spine.set_color("#334155")

    # 1. 播放量 Top 10 横向柱状图
    ax1 = axes[0, 0]
    top_views = sorted(videos, key=lambda x: x["view"], reverse=True)[:10][::-1]
    t_labels = [_short_title(v["title"]) for v in top_views]
    t_vals = [v["view"] for v in top_views]
    bar_colors = ["#38BDF8"] * (len(t_vals) - 1) + ["#F59E0B"] if t_vals else []
    ax1.barh(t_labels, t_vals, color=bar_colors, height=0.62)
    max_v = max(t_vals) if t_vals else 1
    for i, val in enumerate(t_vals):
        ax1.text(val + max_v * 0.02, i, f"{val:,}", va="center", fontsize=8.5, color="#F8FAFC")
    ax1.set_title("视频播放量排行（Top 10，金色为最高）", fontproperties=font_prop, color="#F8FAFC", fontsize=12, pad=10)
    ax1.set_xlabel("播放量", fontproperties=font_prop, color="#94A3B8")
    ax1.set_xlim(0, max_v * 1.18)
    for lbl in ax1.get_yticklabels():
        lbl.set_fontproperties(font_prop)
    ax1.grid(True, axis="x", linestyle="--", alpha=0.2, color="#64748B")

    # 2. 各视频三连构成对比（按发布时间从旧到新，最多展示最近 10 条）
    ax2 = axes[0, 1]
    recent = videos[:10][::-1]
    r_labels = [_short_title(v["title"], 9) for v in recent]
    likes = [v["like_cnt"] for v in recent]
    coins = [v["coin"] for v in recent]
    favs = [v["favorite"] for v in recent]
    xs = range(len(recent))
    ax2.bar(xs, likes, label="点赞", color="#F43F5E", width=0.55)
    ax2.bar(xs, coins, bottom=likes, label="投币", color="#F59E0B", width=0.55)
    bottom2 = [a + b for a, b in zip(likes, coins)]
    ax2.bar(xs, favs, bottom=bottom2, label="收藏", color="#10B981", width=0.55)
    ax2.set_xticks(list(xs))
    ax2.set_xticklabels(r_labels, rotation=28, ha="right", fontproperties=font_prop, fontsize=8.5)
    ax2.set_title("近期视频三连互动堆叠对比（按发布时间）", fontproperties=font_prop, color="#F8FAFC", fontsize=12, pad=10)
    ax2.set_ylabel("三连总数", fontproperties=font_prop, color="#94A3B8")
    ax2.legend(prop=font_prop, facecolor="#0F172A", edgecolor="#334155", labelcolor="#F8FAFC")
    ax2.grid(True, axis="y", linestyle="--", alpha=0.2, color="#64748B")

    # 3. 互动转化率分析（三连率 = (赞+币+藏)/播放）
    ax3 = axes[1, 0]
    eng_items: list[tuple[str, float]] = []
    for v in recent:
        vw = v["view"] or 1
        rate = (v["like_cnt"] + v["coin"] + v["favorite"]) / vw * 100
        eng_items.append((_short_title(v["title"], 10), round(rate, 2)))
    e_labels = [x[0] for x in eng_items]
    e_vals = [x[1] for x in eng_items]
    ax3.plot(range(len(e_vals)), e_vals, marker="o", color="#A78BFA", linewidth=2.2, markersize=7)
    ax3.fill_between(range(len(e_vals)), e_vals, color="#A78BFA", alpha=0.2)
    max_e = max(e_vals) if e_vals else 10
    for i, val in enumerate(e_vals):
        ax3.text(i, val + max_e * 0.04, f"{val:.1f}%", ha="center", fontsize=8.5, color="#E9D5FF")
    ax3.set_xticks(range(len(e_labels)))
    ax3.set_xticklabels(e_labels, rotation=28, ha="right", fontproperties=font_prop, fontsize=8.5)
    ax3.set_title("三连转化率趋势（(赞+币+藏) / 播放）", fontproperties=font_prop, color="#F8FAFC", fontsize=12, pad=10)
    ax3.set_ylabel("转化率 (%)", fontproperties=font_prop, color="#94A3B8")
    ax3.set_ylim(0, max_e * 1.25)
    ax3.grid(True, linestyle="--", alpha=0.2, color="#64748B")

    # 4. 视频时长 vs 播放量分布（气泡大小=三连总数）
    ax4 = axes[1, 1]
    durs_min = [v["duration"] / 60.0 for v in videos]
    views_all = [v["view"] for v in videos]
    sanlian = [max(1, v["like_cnt"] + v["coin"] + v["favorite"]) for v in videos]
    max_sl = max(sanlian) if sanlian else 1
    sizes = [60 + (s / max_sl) * 320 for s in sanlian]
    scatter = ax4.scatter(
        durs_min,
        views_all,
        s=sizes,
        c=sanlian,
        cmap="YlOrRd",
        alpha=0.85,
        edgecolors="#F8FAFC",
        linewidth=0.8,
    )
    for v, x, y in zip(videos, durs_min, views_all):
        ax4.annotate(
            _short_title(v["title"], 8),
            (x, y),
            xytext=(5, 5),
            textcoords="offset points",
            fontsize=8,
            color="#E2E8F0",
            fontproperties=font_prop,
        )
    ax4.set_title("视频时长 vs 播放量（气泡大小 = 三连数）", fontproperties=font_prop, color="#F8FAFC", fontsize=12, pad=10)
    ax4.set_xlabel("视频时长（分钟）", fontproperties=font_prop, color="#94A3B8")
    ax4.set_ylabel("播放量", fontproperties=font_prop, color="#94A3B8")
    ax4.set_ylim(0, max(views_all) * 1.22 if views_all else 10)
    ax4.grid(True, linestyle="--", alpha=0.2, color="#64748B")

    plt.tight_layout(rect=[0, 0, 1, 0.94])
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DATA_DIR / f"dashboard_{mid}.png"
    plt.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_path
