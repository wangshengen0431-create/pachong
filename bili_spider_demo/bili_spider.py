import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

TARGET_URL = "https://b23.tv/YRN3IPb"
VIEW_API = "https://api.bilibili.com/x/web-interface/view"
DANMAKU_API = "https://comment.bilibili.com/{cid}.xml"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def resolve_bvid(session: requests.Session, url_or_bvid: str) -> tuple[str, str]:
    """支持直接传入 BV 号或短链/视频链接，跟随重定向并用正则提取 BV 号。"""
    direct_match = re.fullmatch(r"BV[0-9A-Za-z]{10}", url_or_bvid.strip())
    if direct_match:
        bvid = direct_match.group(0)
        return f"https://www.bilibili.com/video/{bvid}/", bvid

    resp = session.get(url_or_bvid, allow_redirects=True, timeout=15)
    resp.raise_for_status()
    final_url = resp.url
    match = re.search(r"(BV[0-9A-Za-z]{10})", final_url)
    if not match:
        if "/opus/" in final_url or "/read/" in final_url:
            raise ValueError(
                f"该链接指向的是 B 站专栏/动态页面（非视频页），没有 BV 号和弹幕：{final_url}"
            )
        raise ValueError(f"未能从重定向链接中提取 BV 号：{final_url}")
    return final_url, match.group(1)


def fetch_video_info(session: requests.Session, bvid: str) -> dict:
    """请求 B 站公开 view 接口获取视频详情与分 P 目录。"""
    resp = session.get(
        VIEW_API,
        params={"bvid": bvid},
        headers={"Referer": f"https://www.bilibili.com/video/{bvid}/"},
        timeout=15,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != 0:
        raise RuntimeError(
            f"B 站接口返回异常：code={payload.get('code')}, message={payload.get('message')}"
        )

    data = payload["data"]
    stat = data.get("stat", {})
    owner = data.get("owner", {})
    pages = [
        {
            "page": p.get("page"),
            "title": p.get("part"),
            "duration": p.get("duration"),
            "cid": p.get("cid"),
        }
        for p in data.get("pages", [])
    ]

    return {
        "bvid": data.get("bvid", bvid),
        "aid": data.get("aid"),
        "title": data.get("title"),
        "owner": {
            "mid": owner.get("mid"),
            "name": owner.get("name"),
        },
        "stats": {
            "view": stat.get("view"),
            "like": stat.get("like"),
            "coin": stat.get("coin"),
            "favorite": stat.get("favorite"),
            "danmaku": stat.get("danmaku"),
            "reply": stat.get("reply"),
            "share": stat.get("share"),
        },
        "total_pages": len(pages),
        "pages": pages,
    }


def fetch_danmaku(session: requests.Session, cid: int, bvid: str) -> list[str]:
    """根据 cid 请求 XML 弹幕并解析纯文本列表。"""
    url = DANMAKU_API.format(cid=cid)
    resp = session.get(
        url,
        headers={"Referer": f"https://www.bilibili.com/video/{bvid}/"},
        timeout=15,
    )
    resp.raise_for_status()
    # 显式指定 utf-8 编码防止中文乱码
    resp.encoding = "utf-8"
    xml_text = resp.text

    root = ET.fromstring(xml_text)
    danmaku_list = []
    for d in root.findall("d"):
        if d.text:
            text = d.text.strip()
            if text:
                danmaku_list.append(text)
    return danmaku_list


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else TARGET_URL
    out_dir = Path(__file__).resolve().parent
    session = requests.Session()
    session.headers.update(HEADERS)

    try:
        print(f"[1/3] 正在解析链接：{target}")
        final_url, bvid = resolve_bvid(session, target)
        print(f"      重定向目标：{final_url}")
        print(f"      提取到 BV 号：{bvid}")

        print(f"[2/3] 正在请求视频信息接口（bvid={bvid}）...")
        video_info = fetch_video_info(session, bvid)
        video_info_path = out_dir / "video_info.json"
        video_info_path.write_text(
            json.dumps(video_info, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"      视频标题：{video_info['title']}")
        print(f"      UP 主：{video_info['owner']['name']}")
        print(f"      总分 P 数：{video_info['total_pages']}")
        print(f"      已保存：{video_info_path}")

        if not video_info["pages"]:
            raise RuntimeError("未获取到任何分 P 信息，无法拉取弹幕。")

        first_cid = video_info["pages"][0]["cid"]
        print(f"[3/3] 正在获取第 1 P 弹幕（cid={first_cid}）...")
        danmaku_list = fetch_danmaku(session, first_cid, bvid)
        danmaku_path = out_dir / "danmaku.txt"
        danmaku_path.write_text("\n".join(danmaku_list) + "\n", encoding="utf-8")
        print(f"      共解析到 {len(danmaku_list)} 条弹幕")
        print(f"      已保存：{danmaku_path}")

        print("\n=== 运行完成 ===")
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else "Unknown"
        print(f"\n[HTTP 错误] 状态码：{status}，详情：{e}", file=sys.stderr)
        if status == 412:
            print(
                "提示：触发了 B 站 412 风控拦截，可能需要补充 Cookie（如 buvid3）或降低请求频率。",
                file=sys.stderr,
            )
        sys.exit(1)
    except Exception as e:
        print(f"\n[运行失败] {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
