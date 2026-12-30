import hashlib
import json
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from config import AUTH_FILE, DEFAULT_HEADERS, LOCAL_AUTH_FILE, REQUEST_TIMEOUT

NAV_API = "https://api.bilibili.com/x/web-interface/nav"

# B 站 Wbi 签名固定置换表（公开前端混淆逻辑）
MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]


def load_cookies_dict(auth_path: Path | None = None) -> dict[str, str]:
    """从 auth.json 中提取 B 站 Cookie 字典（优先读取程序同目录）。"""
    target = auth_path or (LOCAL_AUTH_FILE if LOCAL_AUTH_FILE.exists() else AUTH_FILE)
    if not target.exists():
        return {}
    state = json.loads(target.read_text(encoding="utf-8"))
    cookies: dict[str, str] = {}
    for c in state.get("cookies", []):
        if "bilibili.com" in c.get("domain", ""):
            cookies[c["name"]] = c["value"]
    return cookies


def _get_mixin_key(orig: str) -> str:
    """按固定置换表重排 img_key + sub_key，并截取前 32 位作为签名盐值。"""
    return "".join(orig[i] for i in MIXIN_KEY_ENC_TAB)[:32]


class WbiSigner:
    """B 站 Wbi 接口签名器：自动拉取密钥并对任意查询参数生成 wts 与 w_rid。"""

    def __init__(self, img_key: str, sub_key: str) -> None:
        self.img_key = img_key
        self.sub_key = sub_key
        self.mixin_key = _get_mixin_key(img_key + sub_key)

    @classmethod
    async def create(cls, client: httpx.AsyncClient) -> "WbiSigner":
        resp = await client.get(NAV_API, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
        wbi_img = (payload.get("data") or {}).get("wbi_img") or {}
        img_url = wbi_img.get("img_url", "")
        sub_url = wbi_img.get("sub_url", "")
        if not img_url or not sub_url:
            raise RuntimeError(f"未能从 nav 接口获取 Wbi 密钥：{payload}")

        img_key = img_url.rsplit("/", 1)[-1].split(".")[0]
        sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0]
        return cls(img_key, sub_key)

    def sign(self, params: dict[str, Any]) -> dict[str, Any]:
        """对请求参数字典进行 Wbi 签名，返回包含 wts 与 w_rid 的新字典。"""
        signed = dict(params)
        signed["wts"] = round(time.time())
        # 按 key 升序排序，并过滤 B 站规定不参与签名的特殊字符 !'()*
        filtered = {
            k: "".join(ch for ch in str(v) if ch not in "!'()*")
            for k, v in sorted(signed.items())
        }
        query = urllib.parse.urlencode(filtered)
        w_rid = hashlib.md5((query + self.mixin_key).encode("utf-8")).hexdigest()
        filtered["w_rid"] = w_rid
        return filtered


async def _self_test(mid: int) -> None:
    import asyncio

    cookies = load_cookies_dict()
    print(f"[自检] 已加载 Cookie 数：{len(cookies)}（SESSDATA={'有' if 'SESSDATA' in cookies else '无'}）")
    async with httpx.AsyncClient(headers=DEFAULT_HEADERS, cookies=cookies, http2=False) as client:
        signer = await WbiSigner.create(client)
        print(f"[自检] 获取到 mixin_key：{signer.mixin_key[:8]}...（共 {len(signer.mixin_key)} 位）")

        params = signer.sign({"mid": mid, "pn": 1, "ps": 5, "order": "pubdate"})
        resp = await client.get(
            "https://api.bilibili.com/x/space/wbi/arc/search",
            params=params,
            headers={"Referer": f"https://space.bilibili.com/{mid}/video"},
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
        print(f"[自检] 空间投稿接口返回 code={data.get('code')}, message={data.get('message')}")
        if data.get("code") == 0:
            page = data["data"]["page"]
            vlist = data["data"]["list"]["vlist"]
            print(f"[自检] UP 主 UID={mid} 共计公开视频 {page['count']} 条，最新 5 条预览：")
            for i, v in enumerate(vlist, 1):
                print(f"       {i}. [{v['bvid']}] {v['title']}（播放 {v['play']}）")


if __name__ == "__main__":
    import asyncio
    from config import DEFAULT_MID

    asyncio.run(_self_test(DEFAULT_MID))
