import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

TARGET_URL = "https://b23.tv/YRN3IPb"
REPLY_API = "https://api.bilibili.com/x/v2/reply"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def resolve_opus_url(session: requests.Session, url: str) -> tuple[str, str, str]:
    """跟随短链重定向，提取 Opus ID 并返回页面 HTML。"""
    resp = session.get(url, allow_redirects=True, timeout=15)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    final_url = resp.url
    match = re.search(r"/opus/(\d+)", final_url)
    if not match:
        raise ValueError(f"未能从重定向链接中提取 Opus ID：{final_url}")
    return final_url, match.group(1), resp.text


def extract_initial_state(html: str) -> dict:
    """从页面 HTML 中提取 window.__INITIAL_STATE__ JSON。"""
    match = re.search(
        r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\});\s*\(function",
        html,
        re.S,
    )
    if not match:
        raise RuntimeError("未能从页面中提取 window.__INITIAL_STATE__ 数据。")
    return json.loads(match.group(1))


def parse_paragraphs(paragraphs: list[dict]) -> tuple[list[dict], list[str], list[str]]:
    """解析正文段落，返回结构化列表、Markdown 行列表以及图片 URL 列表。"""
    parsed = []
    md_lines = []
    images = []

    for p in paragraphs:
        ptype = p.get("para_type")
        if ptype == 1:  # 普通文本段落
            nodes = (p.get("text") or {}).get("nodes") or []
            parts = []
            for node in nodes:
                ntype = node.get("type")
                if ntype == "TEXT_NODE_TYPE_WORD":
                    words = (node.get("word") or {}).get("words", "")
                    parts.append(words)
                elif ntype == "TEXT_NODE_TYPE_RICH":
                    rich = node.get("rich") or {}
                    parts.append(rich.get("text", ""))
                elif ntype == "TEXT_NODE_TYPE_EMOJI":
                    emoji = node.get("emoji") or {}
                    parts.append(emoji.get("text", ""))
            text = "".join(parts).strip()
            if text:
                parsed.append({"type": "text", "content": text})
                md_lines.append(text)
                md_lines.append("")
        elif ptype == 2:  # 图片段落
            pics = (p.get("pic") or {}).get("pics") or []
            for pic in pics:
                img_url = pic.get("url", "")
                if img_url:
                    images.append(img_url)
                    parsed.append({"type": "image", "url": img_url})
                    md_lines.append(f"![图片]({img_url})")
                    md_lines.append("")
        elif ptype == 4:  # 引用块
            nodes = (p.get("text") or {}).get("nodes") or []
            text = "".join(
                (n.get("word") or {}).get("words", "") for n in nodes
            ).strip()
            if text:
                parsed.append({"type": "quote", "content": text})
                md_lines.append(f"> {text}")
                md_lines.append("")
        elif ptype == 5:  # 列表项
            lst = p.get("list") or {}
            for item in lst.get("items") or []:
                nodes = item.get("nodes") or []
                text = "".join(
                    (n.get("word") or {}).get("words", "") for n in nodes
                ).strip()
                if text:
                    parsed.append({"type": "list_item", "content": text})
                    md_lines.append(f"- {text}")
            md_lines.append("")

    return parsed, md_lines, images


def parse_opus_detail(state: dict, opus_id: str, final_url: str) -> tuple[dict, list[str]]:
    """解析专栏标题、作者、互动数据与正文内容。"""
    detail = state.get("detail") or {}
    basic = detail.get("basic") or {}
    modules = detail.get("modules") or []

    title = ""
    author = {}
    stats = {}
    paragraphs_raw = []

    for mod in modules:
        mtype = mod.get("module_type")
        if mtype == "MODULE_TYPE_TITLE":
            title = (mod.get("module_title") or {}).get("text", "")
        elif mtype == "MODULE_TYPE_AUTHOR":
            a = mod.get("module_author") or {}
            author = {
                "mid": a.get("mid"),
                "name": a.get("name"),
                "pub_time": a.get("pub_time"),
                "pub_ts": a.get("pub_ts"),
            }
        elif mtype == "MODULE_TYPE_STAT":
            st = mod.get("module_stat") or {}
            stats = {
                "like": (st.get("like") or {}).get("count", 0),
                "coin": (st.get("coin") or {}).get("count", 0),
                "favorite": (st.get("favorite") or {}).get("count", 0),
                "comment": (st.get("comment") or {}).get("count", 0),
                "forward": (st.get("forward") or {}).get("count", 0),
            }
        elif mtype == "MODULE_TYPE_CONTENT":
            paragraphs_raw = (mod.get("module_content") or {}).get("paragraphs") or []

    parsed_paras, md_lines, images = parse_paragraphs(paragraphs_raw)

    opus_info = {
        "opus_id": opus_id,
        "cv_id": basic.get("rid_str"),
        "comment_type": basic.get("comment_type"),
        "comment_oid": basic.get("comment_id_str"),
        "url": final_url,
        "title": title,
        "author": author,
        "stats": stats,
        "image_count": len(images),
        "images": images,
        "paragraphs": parsed_paras,
    }
    return opus_info, md_lines


def load_auth_cookies(session: requests.Session, auth_path: Path) -> bool:
    """从 Playwright 保存的 auth.json 中加载 B 站登录 Cookie。"""
    if not auth_path.exists():
        return False
    state = json.loads(auth_path.read_text(encoding="utf-8"))
    loaded = 0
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
            loaded += 1
            if c["name"] == "SESSDATA":
                has_sessdata = True
    print(f"[登录态] 已从 {auth_path.name} 加载 {loaded} 个 Cookie（SESSDATA={'有' if has_sessdata else '无'}）")
    return has_sessdata


def fetch_comments(
    session: requests.Session,
    comment_type: int,
    oid: str,
    opus_id: str,
    max_pages: int = 5,
) -> list[dict]:
    """请求公开评论区接口，提取评论列表。"""
    comments = []
    for pn in range(1, max_pages + 1):
        resp = session.get(
            REPLY_API,
            params={"type": comment_type, "oid": oid, "pn": pn, "ps": 20, "sort": 2},
            headers={"Referer": f"https://www.bilibili.com/opus/{opus_id}"},
            timeout=15,
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("code") != 0:
            print(
                f"      [提示] 评论接口第 {pn} 页返回 code={payload.get('code')}: {payload.get('message')}"
            )
            break

        replies = (payload.get("data") or {}).get("replies") or []
        if not replies:
            break

        for rep in replies:
            ctime = rep.get("ctime", 0)
            time_str = (
                datetime.fromtimestamp(ctime).strftime("%Y-%m-%d %H:%M:%S")
                if ctime
                else ""
            )
            comments.append(
                {
                    "rpid": rep.get("rpid"),
                    "user": (rep.get("member") or {}).get("uname", ""),
                    "like": rep.get("like", 0),
                    "time": time_str,
                    "message": (rep.get("content") or {}).get("message", "").strip(),
                }
            )
        if len(replies) < 20:
            break
        time.sleep(1)
    return comments


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else TARGET_URL
    out_dir = Path(__file__).resolve().parent
    session = requests.Session()
    session.headers.update(HEADERS)

    auth_path = out_dir / "auth.json"
    if not load_auth_cookies(session, auth_path):
        print("[提示] 未检测到 auth.json，当前以未登录状态抓取（可先运行 login_bili.py 扫码保存登录态）。")

    try:
        print(f"[1/3] 正在解析短链并获取专栏页面：{target}")
        final_url, opus_id, html = resolve_opus_url(session, target)
        print(f"      重定向目标：{final_url}")
        print(f"      提取到 Opus ID：{opus_id}")

        print("[2/3] 正在解析专栏正文与互动数据...")
        state = extract_initial_state(html)
        opus_info, md_lines = parse_opus_detail(state, opus_id, final_url)

        print(
            f"[3/3] 正在获取评论区数据（type={opus_info['comment_type']}, oid={opus_info['comment_oid']}）..."
        )
        comments = []
        if opus_info.get("comment_type") and opus_info.get("comment_oid"):
            comments = fetch_comments(
                session,
                opus_info["comment_type"],
                opus_info["comment_oid"],
                opus_id,
            )
        opus_info["fetched_comments_count"] = len(comments)
        opus_info["comments"] = comments

        # 保存 opus_info.json
        json_path = out_dir / "opus_info.json"
        json_path.write_text(
            json.dumps(opus_info, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # 保存 article.md
        md_header = [
            f"# {opus_info['title']}",
            "",
            f"- **作者**：{opus_info['author'].get('name')}（mid: {opus_info['author'].get('mid')}）",
            f"- **发布时间**：{opus_info['author'].get('pub_time')}",
            f"- **互动数据**：点赞 {opus_info['stats'].get('like', 0)} | 投币 {opus_info['stats'].get('coin', 0)} | 收藏 {opus_info['stats'].get('favorite', 0)} | 评论 {opus_info['stats'].get('comment', 0)} | 转发 {opus_info['stats'].get('forward', 0)}",
            f"- **原文链接**：https://www.bilibili.com/opus/{opus_id}",
            "",
            "---",
            "",
        ]
        md_path = out_dir / "article.md"
        md_path.write_text("\n".join(md_header + md_lines), encoding="utf-8")

        # 保存 comments.txt
        comment_lines = [
            f"[{c['time']}] {c['user']} (赞 {c['like']}): {c['message']}"
            for c in comments
        ]
        comments_path = out_dir / "comments.txt"
        comments_path.write_text(
            "\n".join(comment_lines) + ("\n" if comment_lines else ""),
            encoding="utf-8",
        )

        print(f"      专栏标题：{opus_info['title']}")
        print(f"      作者：{opus_info['author'].get('name')}")
        print(
            f"      正文段落数：{len(opus_info['paragraphs'])}（含图片 {opus_info['image_count']} 张）"
        )
        print(f"      已抓取评论：{len(comments)} 条（总评论数：{opus_info['stats'].get('comment', 0)}）")
        print(f"      已保存：{json_path}")
        print(f"      已保存：{md_path}")
        print(f"      已保存：{comments_path}")
        print("\n=== 运行完成 ===")
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else "Unknown"
        print(f"\n[HTTP 错误] 状态码：{status}，详情：{e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"\n[运行失败] {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
