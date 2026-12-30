import json
import os
from pathlib import Path

os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
os.environ["FLAGS_use_mkldnn"] = "0"

import numpy as np
from PIL import Image
from paddleocr import PaddleOCR


def load_image_bgr(path: Path) -> np.ndarray:
    """用 Pillow 读取再转为 OpenCV BGR 数组，避免 Windows 中文/特殊字符路径问题。"""
    img_rgb = np.array(Image.open(path).convert("RGB"))
    return img_rgb[:, :, ::-1].copy()


def main() -> None:
    base_dir = Path(__file__).resolve().parent
    img_dir = base_dir / "images"
    image_files = sorted(img_dir.glob("img_*.jpg"))

    if not image_files:
        raise FileNotFoundError(f"未在 {img_dir} 中找到任何图片文件。")

    print("[1/3] 正在初始化 PaddleOCR（首次运行会自动下载中文识别模型）...")
    ocr = PaddleOCR(
        lang="ch",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        enable_mkldnn=False,
    )

    all_results = []
    md_lines = ["# B 站专栏配图 PaddleOCR 提取结果", ""]

    print(f"[2/3] 开始批量识别 {len(image_files)} 张图片...")
    for idx, img_path in enumerate(image_files, 1):
        print(f"      正在识别 ({idx}/{len(image_files)}): {img_path.name}")
        img_bgr = load_image_bgr(img_path)
        preds = list(ocr.predict(img_bgr))

        lines = []
        scores = []
        for res in preds:
            rec_texts = res.get("rec_texts", []) if isinstance(res, dict) else getattr(res, "rec_texts", [])
            rec_scores = res.get("rec_scores", []) if isinstance(res, dict) else getattr(res, "rec_scores", [])
            for text, score in zip(rec_texts, rec_scores):
                t = str(text).strip()
                if t:
                    lines.append({"text": t, "confidence": round(float(score), 4)})
                    scores.append(float(score))

        avg_conf = round(sum(scores) / len(scores), 4) if scores else 0.0
        print(f"      -> 识别到 {len(lines)} 行文字，平均置信度 {avg_conf:.2%}")

        all_results.append(
            {
                "image": img_path.name,
                "line_count": len(lines),
                "avg_confidence": avg_conf,
                "lines": lines,
                "full_text": "\n".join(item["text"] for item in lines),
            }
        )

        md_lines.append(f"## 配图 {idx}（{img_path.name}）")
        md_lines.append(f"- 识别行数：`{len(lines)}` ｜ 平均置信度：`{avg_conf:.2%}`")
        md_lines.append("")
        for item in lines:
            md_lines.append(f"- {item['text']}")
        md_lines.append("")

    print("[3/3] 正在保存结构化提取结果...")
    json_path = base_dir / "ocr_results.json"
    json_path.write_text(
        json.dumps(all_results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    md_path = base_dir / "ocr_extracted.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    print(f"      已保存：{json_path}")
    print(f"      已保存：{md_path}")
    print("\n=== PaddleOCR 提取完成 ===")


if __name__ == "__main__":
    main()
