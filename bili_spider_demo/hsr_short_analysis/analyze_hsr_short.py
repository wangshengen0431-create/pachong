import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from pathlib import Path

import jieba
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import requests
from matplotlib import font_manager
from wordcloud import WordCloud

BVID = "BV1twgSzhEo8"
VIEW_API = "https://api.bilibili.com/x/web-interface/view"
TAGS_API = "https://api.bilibili.com/x/tag/archive/tags"
REPLY_API = "https://api.bilibili.com/x/v2/reply"
DANMAKU_API = "https://comment.bilibili.com/{cid}.xml"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": f"https://www.bilibili.com/video/{BVID}/",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# 崩铁 3.4 / 翁法罗斯专有名词，避免 jieba 切碎
CUSTOM_WORDS = [
    "白厄", "卡厄斯兰那", "昔涟", "翁法罗斯", "纳努克", "毁灭", "星神",
    "来古士", "阿格莱雅", "万敌", "遐蝶", "风堇", "赛飞儿", "那刻夏",
    "提宝", "开拓者", "火种", "永劫回归", "耀斑", "逐火", "黄金裔",
    "黑潮", "盗火行者", "铁墓", "大黑塔", "星期日", "米哈游", "神佑",
    "救世主", "太阳", "毁伤", "三千万", "三千万转", "三千三百万", "轮回",
    "凯文", "明天见", "爱上雷神", "绝灭大君", "焚风", "烩面", "二手电脑",
    "终末主", "光翼展开", "燃起来了", "太帅了", "泪目", "破防", "刀子",
    "神回", "封神", "崩坏", "星穹铁道", "星铁", "崩铁", "神曲", "好听",
]

STOPWORDS = {
    "的", "了", "是", "我", "你", "他", "她", "它", "们", "在", "和", "与",
    "也", "都", "就", "这", "那", "有", "没", "不", "很", "太", "真", "好",
    "啊", "呀", "吗", "呢", "吧", "哦", "噢", "嗯", "哈", "哈哈", "哈哈哈",
    "哈哈哈哈", "呜", "呜呜", "呜呜呜", "呜呜呜呜", "啊啊", "啊啊啊",
    "啊啊啊啊", "草", "卧槽", "wc", "666", "6666", "一个", "什么", "怎么",
    "这个", "那个", "不是", "还是", "就是", "但是", "因为", "所以", "如果",
    "可以", "已经", "真的", "感觉", "一下", "一点", "这么", "那么", "这里",
    "那里", "自己", "我们", "你们", "他们", "现在", "时候", "知道", "觉得",
    "起来", "出来", "过来", "下去", "上去", "一样", "一直", "还有", "没有",
    "不要", "不能", "不会", "看着", "看到", "看见", "听着", "听到", "开始",
    "居然", "竟然", "居然", "果然", "原来", "其实", "应该", "可能", "好像",
    "简直", "完全", "彻底", "直接", "突然", "终于", "最后", "第一", "一次",
    "为了", "对着", "关于", "把", "被", "让", "给", "从", "向", "往", "到",
    "着", "过", "得", "地", "而", "且", "或", "但", "却", "又", "再", "才",
    "只", "更", "最", "比", "还", "都", "全", "每", "各", "某", "几", "多",
    "少", "大", "小", "上", "下", "中", "里", "外", "前", "后", "左", "右",
    "人", "个", "种", "次", "遍", "声", "句", "条", "张", "只", "位",
}

MODE_MAP = {
    1: "滚动弹幕",
    2: "滚动弹幕",
    3: "滚动弹幕",
    4: "底部弹幕",
    5: "顶部弹幕",
    6: "逆向弹幕",
    7: "高级弹幕",
}


def find_chinese_font() -> str:
    """查找 Windows 系统中文字体路径。"""
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    raise FileNotFoundError("未找到可用的 Windows 中文字体文件。")


def fmt_sec(sec: float) -> str:
    sec_i = max(0, int(sec))
    m, s = divmod(sec_i, 60)
    return f"{m:02d}:{s:02d}"


def load_auth_cookies(session: requests.Session, auth_path: Path) -> bool:
    if not auth_path.exists():
        return False
    state = json.loads(auth_path.read_text(encoding="utf-8"))
    has_sessdata = False
    for c in state.get("cookies", []):
        domain = c.get("domain", "")
        if "bilibili.com" in domain:
            session.cookies.set(
                c["name"],
                c["value"],
                domain=domain.lstrip("."),
                path=c.get("path", "/"),
            )
            if c["name"] == "SESSDATA":
                has_sessdata = True
    return has_sessdata


def fetch_video_and_tags(session: requests.Session) -> tuple[dict, list[str]]:
    resp = session.get(VIEW_API, params={"bvid": BVID}, timeout=15)
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != 0:
        raise RuntimeError(f"view 接口异常: {payload}")
    data = payload["data"]

    tags = []
    try:
        t_resp = session.get(TAGS_API, params={"aid": data["aid"]}, timeout=15)
        if t_resp.ok:
            t_json = t_resp.json()
            if t_json.get("code") == 0:
                tags = [t["tag_name"] for t in (t_json.get("data") or [])]
    except Exception:
        pass
    return data, tags


def fetch_top_comments(session: requests.Session, aid: int, top_n: int = 5) -> list[dict]:
    resp = session.get(
        REPLY_API,
        params={"type": 1, "oid": aid, "pn": 1, "ps": 20, "sort": 2},
        timeout=15,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != 0:
        raise RuntimeError(f"reply 接口异常: {payload}")

    data = payload.get("data") or {}
    replies = data.get("replies") or []

    # 按点赞数降序取主要热门评论 Top 5
    replies_sorted = sorted(replies, key=lambda x: x.get("like", 0), reverse=True)
    result = []
    for rep in replies_sorted[:top_n]:
        ctime = rep.get("ctime", 0)
        result.append(
            {
                "rpid": rep.get("rpid"),
                "user": (rep.get("member") or {}).get("uname", ""),
                "level": ((rep.get("member") or {}).get("level_info") or {}).get("current_level"),
                "like": rep.get("like", 0),
                "rcount": rep.get("rcount", 0),
                "time": datetime.fromtimestamp(ctime).strftime("%Y-%m-%d %H:%M:%S") if ctime else "",
                "message": (rep.get("content") or {}).get("message", "").strip(),
            }
        )
    return result


def fetch_and_parse_danmaku(session: requests.Session, cid: int) -> list[dict]:
    resp = session.get(DANMAKU_API.format(cid=cid), timeout=20)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    root = ET.fromstring(resp.text)

    items = []
    for d in root.findall("d"):
        text = (d.text or "").strip()
        if not text:
            continue
        p_raw = d.attrib.get("p", "")
        parts = p_raw.split(",")
        try:
            vtime = float(parts[0]) if len(parts) > 0 else 0.0
            mode = int(parts[1]) if len(parts) > 1 else 1
            fsize = int(parts[2]) if len(parts) > 2 else 25
            color_int = int(parts[3]) if len(parts) > 3 else 16777215
            send_ts = int(parts[4]) if len(parts) > 4 else 0
        except ValueError:
            vtime, mode, fsize, color_int, send_ts = 0.0, 1, 25, 16777215, 0

        color_hex = f"#{color_int:06X}"
        items.append(
            {
                "time": vtime,
                "mode": MODE_MAP.get(mode, f"其他({mode})"),
                "font_size": fsize,
                "color": color_hex,
                "send_ts": send_ts,
                "text": text,
            }
        )
    return items


def analyze_danmaku(danmaku_items: list[dict], duration: int) -> dict:
    for w in CUSTOM_WORDS:
        jieba.add_word(w)

    word_counter = Counter()
    exact_counter = Counter()
    mode_counter = Counter()
    color_counter = Counter()
    lengths = []

    bin_size = 15  # 每 15 秒统计一次弹幕密度
    num_bins = (duration // bin_size) + 1
    timeline_counts = [0] * num_bins
    timeline_texts = [[] for _ in range(num_bins)]

    for item in danmaku_items:
        txt = item["text"]
        exact_counter[txt] += 1
        mode_counter[item["mode"]] += 1
        color_counter[item["color"]] += 1
        lengths.append(len(txt))

        idx = min(int(item["time"] // bin_size), num_bins - 1)
        if idx >= 0:
            timeline_counts[idx] += 1
            timeline_texts[idx].append(txt)

        # 清洗非中英文数字字符再分词
        cleaned = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]+", " ", txt)
        for token in jieba.lcut(cleaned):
            tok = token.strip()
            if len(tok) < 2:
                continue
            if tok.lower() in STOPWORDS or tok.isdigit():
                continue
            word_counter[tok] += 1

    # 找出 Top 5 高能时间段
    indexed_bins = sorted(
        enumerate(timeline_counts), key=lambda x: x[1], reverse=True
    )
    peak_moments = []
    for idx, cnt in indexed_bins[:5]:
        start_s = idx * bin_size
        end_s = min((idx + 1) * bin_size, duration)
        top_sample = [t for t, _ in Counter(timeline_texts[idx]).most_common(3)]
        peak_moments.append(
            {
                "range": f"{fmt_sec(start_s)} - {fmt_sec(end_s)}",
                "start_sec": start_s,
                "count": cnt,
                "sample_danmaku": top_sample,
            }
        )

    white_cnt = color_counter.get("#FFFFFF", 0)
    total = len(danmaku_items) or 1
    colored_cnt = total - white_cnt

    return {
        "total_xml_danmaku": len(danmaku_items),
        "avg_length": round(sum(lengths) / total, 2),
        "mode_distribution": dict(mode_counter.most_common()),
        "color_stats": {
            "white_count": white_cnt,
            "white_ratio": round(white_cnt / total * 100, 2),
            "colored_count": colored_cnt,
            "colored_ratio": round(colored_cnt / total * 100, 2),
            "top_colors": [
                {"color": c, "count": n, "ratio": round(n / total * 100, 2)}
                for c, n in color_counter.most_common(6)
            ],
        },
        "top_exact_danmaku": [
            {"text": t, "count": n} for t, n in exact_counter.most_common(15)
        ],
        "top_keywords": [
            {"word": w, "count": n} for w, n in word_counter.most_common(30)
        ],
        "timeline": {
            "bin_size_sec": bin_size,
            "counts": timeline_counts,
            "peak_moments": peak_moments,
        },
        "_word_counter": word_counter,
    }


def generate_wordcloud(word_counter: Counter, font_path: str, out_path: Path) -> None:
    wc = WordCloud(
        font_path=font_path,
        width=1600,
        height=900,
        background_color="#0D1117",
        colormap="YlOrRd",
        max_words=150,
        min_font_size=14,
        max_font_size=160,
        prefer_horizontal=0.85,
        random_state=42,
        margin=4,
    )
    wc.generate_from_frequencies(dict(word_counter.most_common(200)))
    wc.to_file(str(out_path))


def generate_dashboard(
    video_info: dict,
    dm_analysis: dict,
    font_path: str,
    out_path: Path,
) -> None:
    font_prop = font_manager.FontProperties(fname=font_path)
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(16, 10), dpi=160)
    fig.patch.set_facecolor("#0D1117")
    fig.suptitle(
        f"{video_info['title']} — 量化数据看板",
        fontproperties=font_prop,
        fontsize=17,
        fontweight="bold",
        color="#F8FAFC",
        y=0.97,
    )

    for ax in axes.flat:
        ax.set_facecolor("#161B22")
        ax.tick_params(colors="#CBD5E1", labelsize=9)
        for spine in ax.spines.values():
            spine.set_color("#30363D")

    # 1. 弹幕高能时间轴曲线
    ax1 = axes[0, 0]
    counts = dm_analysis["timeline"]["counts"]
    bin_size = dm_analysis["timeline"]["bin_size_sec"]
    xs = [i * bin_size / 60.0 for i in range(len(counts))]
    ax1.fill_between(xs, counts, color="#F59E0B", alpha=0.25)
    ax1.plot(xs, counts, color="#FBBF24", linewidth=2)
    for p in dm_analysis["timeline"]["peak_moments"][:3]:
        px = p["start_sec"] / 60.0
        py = p["count"]
        ax1.scatter([px], [py], color="#EF4444", s=45, zorder=5)
        ax1.annotate(
            f"{p['range']} ({py}条)",
            xy=(px, py),
            xytext=(0, 8),
            textcoords="offset points",
            ha="center",
            fontsize=8,
            color="#FCA5A5",
            fontproperties=font_prop,
        )
    ax1.set_title("第1P 弹幕高能时间轴（每15秒密度）", fontproperties=font_prop, color="#F8FAFC", fontsize=12, pad=10)
    ax1.set_xlabel("视频进度（分钟）", fontproperties=font_prop, color="#94A3B8")
    ax1.set_ylabel("弹幕数", fontproperties=font_prop, color="#94A3B8")
    ax1.set_ylim(0, max(counts) * 1.2)
    ax1.grid(True, linestyle="--", alpha=0.2, color="#64748B")

    # 2. 核心互动数据对比（万）
    ax2 = axes[0, 1]
    st = video_info["stats"]
    labels = ["点赞", "投币", "收藏", "弹幕", "转发", "评论"]
    vals = [
        st["like"] / 1e4,
        st["coin"] / 1e4,
        st["favorite"] / 1e4,
        st["danmaku"] / 1e4,
        st["share"] / 1e4,
        st["reply"] / 1e4,
    ]
    colors = ["#F43F5E", "#F59E0B", "#EAB308", "#38BDF8", "#34D399", "#A78BFA"]
    bars = ax2.bar(labels, vals, color=colors, width=0.58)
    for bar, v in zip(bars, vals):
        ax2.text(
            bar.get_x() + bar.get_width() / 2,
            v + max(vals) * 0.02,
            f"{v:.1f}万",
            ha="center",
            va="bottom",
            fontsize=9,
            color="#F8FAFC",
            fontproperties=font_prop,
        )
    ax2.set_title(
        f"核心互动数据（总播放 {st['view']/1e4:.1f} 万 | 最高全站第 {st['his_rank']}）",
        fontproperties=font_prop,
        color="#F8FAFC",
        fontsize=12,
        pad=10,
    )
    ax2.set_ylabel("数量（万）", fontproperties=font_prop, color="#94A3B8")
    ax2.set_ylim(0, max(vals) * 1.18)
    for lbl in ax2.get_xticklabels():
        lbl.set_fontproperties(font_prop)
    ax2.grid(True, axis="y", linestyle="--", alpha=0.2, color="#64748B")

    # 3. 高频弹幕关键词 Top 15
    ax3 = axes[1, 0]
    top_kw = dm_analysis["top_keywords"][:15][::-1]
    kw_labels = [k["word"] for k in top_kw]
    kw_vals = [k["count"] for k in top_kw]
    ax3.barh(kw_labels, kw_vals, color="#FB923C", height=0.65)
    for i, v in enumerate(kw_vals):
        ax3.text(v + max(kw_vals) * 0.015, i, str(v), va="center", fontsize=8.5, color="#F8FAFC")
    ax3.set_title("弹幕高频关键词 Top 15", fontproperties=font_prop, color="#F8FAFC", fontsize=12, pad=10)
    ax3.set_xlabel("出现频次", fontproperties=font_prop, color="#94A3B8")
    ax3.set_xlim(0, max(kw_vals) * 1.15)
    for lbl in ax3.get_yticklabels():
        lbl.set_fontproperties(font_prop)
    ax3.grid(True, axis="x", linestyle="--", alpha=0.2, color="#64748B")

    # 4. 弹幕模式与颜色占比
    ax4 = axes[1, 1]
    modes = dm_analysis["mode_distribution"]
    m_labels = list(modes.keys())
    m_vals = list(modes.values())
    pie_colors = ["#38BDF8", "#F59E0B", "#F43F5E", "#A78BFA", "#34D399"][: len(m_labels)]
    wedges, texts, autotexts = ax4.pie(
        m_vals,
        labels=m_labels,
        autopct="%1.1f%%",
        startangle=140,
        colors=pie_colors,
        textprops={"color": "#F8FAFC", "fontproperties": font_prop, "fontsize": 9.5},
        pctdistance=0.75,
    )
    for at in autotexts:
        at.set_color("#0D1117")
        at.set_fontweight("bold")
    cs = dm_analysis["color_stats"]
    ax4.set_title(
        f"弹幕模式分布（彩色弹幕占比 {cs['colored_ratio']}% | 均长 {dm_analysis['avg_length']} 字）",
        fontproperties=font_prop,
        color="#F8FAFC",
        fontsize=12,
        pad=10,
    )

    plt.tight_layout(rect=[0, 0, 1, 0.94])
    plt.savefig(str(out_path), facecolor=fig.get_facecolor())
    plt.close(fig)


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    auth_path = out_dir.parent / "bili_spider_demo" / "auth.json"

    session = requests.Session()
    session.headers.update(HEADERS)
    logged_in = load_auth_cookies(session, auth_path)
    print(f"[初始化] 登录态加载：{'已加载 auth.json (SESSDATA=有)' if logged_in else '未登录模式'}")

    print(f"[1/4] 正在获取视频详情与标签（{BVID}）...")
    raw_video, tags = fetch_video_and_tags(session)
    stat = raw_video["stat"]
    view = stat["view"] or 1
    like = stat["like"] or 1
    total_duration = raw_video["duration"]
    pages = raw_video.get("pages") or []
    p1_duration = pages[0]["duration"] if pages else total_duration

    derived_metrics = {
        "like_rate_pct": round(stat["like"] / view * 100, 2),
        "coin_rate_pct": round(stat["coin"] / view * 100, 2),
        "favorite_rate_pct": round(stat["favorite"] / view * 100, 2),
        "share_rate_pct": round(stat["share"] / view * 100, 2),
        "engagement_rate_pct": round(
            (stat["like"] + stat["coin"] + stat["favorite"] + stat["share"] + stat["reply"]) / view * 100,
            2,
        ),
        "coin_to_like_ratio_pct": round(stat["coin"] / like * 100, 2),
        "favorite_to_like_ratio_pct": round(stat["favorite"] / like * 100, 2),
        "danmaku_per_minute_p1": round(stat["danmaku"] / (p1_duration / 60.0), 1),
    }

    video_info = {
        "bvid": raw_video["bvid"],
        "aid": raw_video["aid"],
        "cid": raw_video["cid"],
        "title": raw_video["title"],
        "owner": {
            "mid": raw_video["owner"]["mid"],
            "name": raw_video["owner"]["name"],
        },
        "pubdate": datetime.fromtimestamp(raw_video["pubdate"]).strftime("%Y-%m-%d %H:%M:%S"),
        "total_pages": len(pages),
        "pages": [
            {"page": p["page"], "title": p["part"], "duration_str": fmt_sec(p["duration"]), "cid": p["cid"]}
            for p in pages
        ],
        "p1_duration_sec": p1_duration,
        "p1_duration_str": fmt_sec(p1_duration),
        "total_duration_str": fmt_sec(total_duration),
        "desc": raw_video.get("desc", ""),
        "tags": tags,
        "stats": {
            "view": stat["view"],
            "like": stat["like"],
            "coin": stat["coin"],
            "favorite": stat["favorite"],
            "share": stat["share"],
            "danmaku": stat["danmaku"],
            "reply": stat["reply"],
            "his_rank": stat.get("his_rank", 0),
        },
        "derived_metrics": derived_metrics,
    }

    print("[2/4] 正在抓取主要热门评论 Top 5...")
    top_comments = fetch_top_comments(session, raw_video["aid"], top_n=5)

    print(f"[3/4] 正在抓取并解析 XML 弹幕池（cid={raw_video['cid']}）...")
    danmaku_items = fetch_and_parse_danmaku(session, raw_video["cid"])
    dm_analysis = analyze_danmaku(danmaku_items, p1_duration)
    word_counter = dm_analysis.pop("_word_counter")

    print("[4/4] 正在生成弹幕词云图与量化数据看板...")
    font_path = find_chinese_font()
    wc_path = out_dir / "danmaku_wordcloud.png"
    dash_path = out_dir / "danmaku_dashboard.png"
    generate_wordcloud(word_counter, font_path, wc_path)
    generate_dashboard(video_info, dm_analysis, font_path, dash_path)

    # 保存原始弹幕与结构化 JSON
    dm_txt_path = out_dir / "danmaku.txt"
    dm_txt_path.write_text(
        "\n".join(item["text"] for item in danmaku_items) + "\n",
        encoding="utf-8",
    )

    result = {
        "video_info": video_info,
        "top_5_comments": top_comments,
        "danmaku_analysis": dm_analysis,
    }
    json_path = out_dir / "video_analysis.json"
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n=== 全部完成 ===")
    print(f"标题：{video_info['title']}")
    print(f"播放：{stat['view']:,} | 赞：{stat['like']:,} | 币：{stat['coin']:,} | 藏：{stat['favorite']:,}")
    print(f"投币/点赞比：{derived_metrics['coin_to_like_ratio_pct']}% | 互动率：{derived_metrics['engagement_rate_pct']}%")
    print(f"XML 弹幕池解析：{len(danmaku_items)} 条 | 热门评论：{len(top_comments)} 条")
    print(f"输出目录：{out_dir}")


if __name__ == "__main__":
    main()
