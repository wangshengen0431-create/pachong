# B 站数据采集与可视化工具集（pachong）

本仓库包含两个基于 Python 的 B 站（Bilibili）公开数据采集、分析与可视化子项目：

1. **`bili_tracker/`**：异步并发 UP 主数据追踪器（支持命令行 CLI 与 PySide6 桌面端 GUI，内置扫码登录、Wbi 签名、SQLite 历史快照、CSV 导出与 Matplotlib 四宫格数据看板）。
2. **`bili_spider_demo/`**：B 站视频/动态/专栏抓取与内容分析脚本集（包含短链/BV 号解析、XML 弹幕抓取、图文动态与评论抓取、PaddleOCR 图片文字提取以及弹幕词云与统计看板分析）。

---

## 预览

| `bili_tracker` 桌面端界面 | UP 主四宫格数据看板 | 弹幕统计看板 |
|---|---|---|
| ![BiliTracker UI](bili_tracker/data/app_ui_preview.png) | ![UP 主看板](bili_tracker/data/dashboard_486922989.png) | ![弹幕看板](bili_spider_demo/hsr_short_analysis/danmaku_dashboard.png) |

---

## 子项目 1：`bili_tracker`（UP 主数据追踪器）

### 主要功能
- **Wbi 接口签名与 Cookie 鉴权（`auth.py`）**：支持自动读取本地 `auth.json` Cookie 并在桌面端提供扫码登录，降低接口风控概率。
- **异步并发采集（`fetcher.py`）**：基于 `httpx` + `asyncio` 并发拉取指定 UID 的投稿列表与视频详情数据。
- **SQLite 主表去重 + 历史快照（`db.py`）**：每次采集自动 `UPSERT` 主表并追加时间序列快照，方便追踪播放/点赞/投币/收藏增长曲线。
- **报表与可视化（`main.py` + `visualizer.py`）**：自动导出 UTF-8-SIG（Excel 友好无乱码）CSV 文件，并生成四宫格统计看板 PNG。
- **PySide6 桌面应用（`desktop_app.py`）**：支持扫码登录、可视化配置 UID 与抓取上限、实时日志与看板预览，附带 `BiliTracker.spec` 可通过 PyInstaller 打包为独立可执行程序。

### 安装与运行

```bash
pip install httpx PySide6 matplotlib qrcode pillow
```

命令行模式：
```bash
cd bili_tracker
python main.py --mid 486922989 --limit 30
```

桌面端模式：
```bash
cd bili_tracker
python desktop_app.py
```

---

## 子项目 2：`bili_spider_demo`（视频/专栏抓取与弹幕分析）

### 文件说明
- `login_bili.py`：基于 Playwright 打开浏览器扫码登录 B 站并保存 Cookie 至本地 `auth.json`（已加入 `.gitignore`，不会上传到仓库）。
- `bili_spider.py`：支持 BV 号或 `b23.tv` 短链解析，获取视频详情、分 P 列表并抓取弹幕 XML。
- `bili_opus_spider.py`：抓取 B 站图文动态/专栏正文、配图与评论。
- `ocr_images.py`：使用 PaddleOCR 对抓取到的动态图片执行本地 OCR 文字提取并汇总输出 Markdown/JSON。
- `hsr_short_analysis/analyze_hsr_short.py`：对抓取的视频与弹幕进行分词、词云与多维统计可视化分析。

### 常用依赖

```bash
pip install requests playwright pillow numpy
# 如需使用 OCR 或词云分析，可按需额外安装：
# pip install paddleocr wordcloud jieba matplotlib
```

---

## 注意事项

- 本仓库已通过 `.gitignore` 自动忽略 `auth.json`、本地数据库（`*.db`）及 PyInstaller 打包产物（`build/`、`dist/`、`*.exe`），**请勿将个人登录 Cookie 提交至公开仓库**。
- 本项目仅用于个人学习、数据可视化研究与技术交流，请合理控制请求频率并遵守目标平台的相关协议与法律法规。
