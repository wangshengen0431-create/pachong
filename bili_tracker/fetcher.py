import asyncio
import time
from datetime import datetime
from typing import Any

import httpx

from auth import WbiSigner, load_cookies_dict
from config import (
    DEFAULT_HEADERS,
    MAX_CONCURRENCY,
    MAX_RETRIES,
    REQUEST_DELAY_SEC,
    REQUEST_TIMEOUT,
)

SPACE_ARC_API = "https://api.bilibili.com/x/space/wbi/arc/search"
VIDEO_VIEW_API = "https://api.bilibili.com/x/web-interface/view"


async def request_json_with_retry(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """带指数退避重试的异步 JSON 请求封装。"""
    last_err: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = await client.get(
                url,
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            )
            if resp.status_code in (412, 429, 500, 502, 503, 504):
                raise httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}",
                    request=resp.request,
                    response=resp,
                )
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") == -799:  # B 站请求过于频繁
                raise RuntimeError("触发 B 站限流 (-799)")
            return payload
        except Exception as e:
            last_err = e
            if attempt < MAX_RETRIES:
                backoff = 2 ** (attempt - 1)  # 1s, 2s, 4s
                await asyncio.sleep(backoff)
    raise RuntimeError(f"请求失败（已重试 {MAX_RETRIES} 次）{url}: {last_err}")


async def fetch_video_bvids(
    client: httpx.AsyncClient,
    signer: WbiSigner,
    mid: int,
    limit: int,
) -> tuple[list[str], int]:
    """分页拉取 UP 主的投稿 BV 号列表，返回 (bvids, total_count)。"""
    bvids: list[str] = []
    total_count = 0
    pn = 1
    ps = min(30, max(1, limit))

    while len(bvids) < limit:
        params = signer.sign({"mid": mid, "pn": pn, "ps": ps, "order": "pubdate"})
        payload = await request_json_with_retry(
            client,
            SPACE_ARC_API,
            params=params,
            headers={"Referer": f"https://space.bilibili.com/{mid}/video"},
        )
        if payload.get("code") != 0:
            raise RuntimeError(
                f"投稿列表接口异常：code={payload.get('code')}, message={payload.get('message')}"
            )

        data = payload.get("data") or {}
        total_count = (data.get("page") or {}).get("count", 0)
        vlist = (data.get("list") or {}).get("vlist") or []
        if not vlist:
            break

        for item in vlist:
            bvids.append(item["bvid"])
            if len(bvids) >= limit:
                break

        if len(bvids) >= total_count or len(vlist) < ps:
            break
        pn += 1
        await asyncio.sleep(REQUEST_DELAY_SEC)

    return bvids, total_count


async def fetch_video_detail(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    bvid: str,
) -> dict[str, Any] | None:
    """在信号量限流保护下并发抓取单个视频完整互动详情。"""
    async with sem:
        try:
            payload = await request_json_with_retry(
                client,
                VIDEO_VIEW_API,
                params={"bvid": bvid},
                headers={"Referer": f"https://www.bilibili.com/video/{bvid}/"},
            )
            if payload.get("code") != 0:
                print(f"      [跳过] {bvid} 接口返回 code={payload.get('code')}: {payload.get('message')}")
                return None

            d = payload["data"]
            stat = d.get("stat") or {}
            owner = d.get("owner") or {}
            pubdate = int(d.get("pubdate") or 0)
            return {
                "bvid": d["bvid"],
                "aid": d.get("aid"),
                "mid": owner.get("mid"),
                "owner_name": owner.get("name", ""),
                "title": d.get("title", ""),
                "pubdate": pubdate,
                "pubdate_str": (
                    datetime.fromtimestamp(pubdate).strftime("%Y-%m-%d %H:%M:%S")
                    if pubdate
                    else ""
                ),
                "duration": int(d.get("duration") or 0),
                "tname": d.get("tname", ""),
                "view": int(stat.get("view") or 0),
                "like_cnt": int(stat.get("like") or 0),
                "coin": int(stat.get("coin") or 0),
                "favorite": int(stat.get("favorite") or 0),
                "share": int(stat.get("share") or 0),
                "danmaku": int(stat.get("danmaku") or 0),
                "reply": int(stat.get("reply") or 0),
            }
        except Exception as e:
            print(f"      [失败] {bvid}: {e}")
            return None
        finally:
            await asyncio.sleep(REQUEST_DELAY_SEC)


async def crawl_up_videos(mid: int, limit: int = 30) -> tuple[list[dict[str, Any]], int, float]:
    """主采集流程：先拉 BV 号列表，再用 Semaphore 并发拉取全量互动详情。"""
    t0 = time.perf_counter()
    cookies = load_cookies_dict()

    async with httpx.AsyncClient(
        headers=DEFAULT_HEADERS,
        cookies=cookies,
        http2=False,
    ) as client:
        signer = await WbiSigner.create(client)
        bvids, total_count = await fetch_video_bvids(client, signer, mid, limit)
        if not bvids:
            return [], total_count, time.perf_counter() - t0

        sem = asyncio.Semaphore(MAX_CONCURRENCY)
        tasks = [fetch_video_detail(client, sem, bvid) for bvid in bvids]
        raw_results = await asyncio.gather(*tasks)

    videos = [v for v in raw_results if v is not None]
    videos.sort(key=lambda x: x["pubdate"], reverse=True)
    elapsed = time.perf_counter() - t0
    return videos, total_count, elapsed
