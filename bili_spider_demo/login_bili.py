import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

AUTH_FILE = Path(__file__).resolve().parent / "auth.json"
LOGIN_URL = "https://passport.bilibili.com/login"
TIMEOUT_SECONDS = 180


def launch_browser(p):
    """优先复用本机已安装的 Chrome 或 Edge，避免重复下载浏览器内核。"""
    for channel in ("chrome", "msedge"):
        try:
            print(f"[启动] 尝试使用本机 {channel} 浏览器...")
            return p.chromium.launch(channel=channel, headless=False)
        except Exception:
            continue
    print("[启动] 使用 Playwright 内置 Chromium...")
    return p.chromium.launch(headless=False)


def main() -> None:
    with sync_playwright() as p:
        browser = launch_browser(p)
        context = browser.new_context()
        page = context.new_page()
        page.goto(LOGIN_URL, wait_until="domcontentloaded")

        print("=" * 50)
        print("浏览器已打开 B 站登录页，请直接扫码或账号登录。")
        print(f"程序会自动检测登录状态（最长等待 {TIMEOUT_SECONDS} 秒），登录成功后将自动保存 auth.json 并关闭窗口。")
        print("=" * 50)

        start = time.time()
        logged_in = False
        while time.time() - start < TIMEOUT_SECONDS:
            cookies = context.cookies("https://www.bilibili.com")
            cookie_names = {c["name"] for c in cookies}
            if "SESSDATA" in cookie_names:
                logged_in = True
                # 稍微等 2 秒让跳转和全部风控 Cookie（如 buvid3）写入完成
                page.wait_for_timeout(2000)
                break
            page.wait_for_timeout(1000)

        if not logged_in:
            print("\n[超时] 未在规定时间内检测到登录成功（SESSDATA）。", file=sys.stderr)
            browser.close()
            sys.exit(1)

        context.storage_state(path=str(AUTH_FILE))
        print(f"\n[成功] 已保存登录态到：{AUTH_FILE}")
        browser.close()


if __name__ == "__main__":
    main()
