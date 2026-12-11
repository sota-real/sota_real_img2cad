"""Unlimited-SVG 批量客户端（在 vLLM 容器内执行，通过 stdin 传入）。

宿主机沙箱禁止访问 localhost 端口，所以由宿主机把任务清单写进 inputs/，再用
``docker exec -i unlimited-svg-server python3 - /inputs/<job>.json < 本文件`` 运行；
结果写到 /outputs/sota_real_img2cad/<batch>/。

预处理与官方部署的 infer_vllm.py 一致：长边缩放到 2048、灰底 (127,127,127) 居中、透明合成白底。
每张图记录：首 token 延迟、总延迟、输入 / 输出 token 数、原始输出。

用法（容器内）：python3 - <jobs.json>
jobs.json = {"batch": "<name>", "repeats": 1, "items": [{"id": "..", "image": "/inputs/..png"}, ...]}
"""

import base64
import io
import json
import os
import sys
import time

from openai import OpenAI
from PIL import Image, ImageOps

BASE_URL = os.getenv("OPENAI_BASE_URL", "http://127.0.0.1:10000/v1")
MODEL = os.getenv("SERVED_MODEL_NAME", "Unlimited-SVG")
CANVAS = 2048


def pad(image_path: str) -> tuple[str, tuple[int, int, float]]:
    with Image.open(image_path) as im:
        rgba = ImageOps.exif_transpose(im)
        if rgba.mode in ("RGBA", "LA", "PA") or "transparency" in rgba.info:
            flat = Image.new("RGB", rgba.size, (255, 255, 255))
            flat.paste(rgba.convert("RGBA"), mask=rgba.convert("RGBA").getchannel("A"))
        else:
            flat = rgba.convert("RGB")
        w, h = flat.size
        scale = CANVAS / max(w, h)
        padded = ImageOps.pad(flat, (CANVAS, CANVAS), method=Image.Resampling.BICUBIC, color=(127, 127, 127))
        buf = io.BytesIO()
        padded.save(buf, format="PNG")
    off = ((CANVAS - w * scale) / 2, (CANVAS - h * scale) / 2)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), (off[0], off[1], scale)


def infer(client: OpenAI, data_url: str, raw_path: str, max_tokens: int = 8192,
          repetition_penalty: float = 1.0) -> dict:
    t0 = time.perf_counter()
    ttft = None
    parts = []
    usage = None
    stream = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": data_url}},
            {"type": "text", "text": "<image> SVG:"}]}],
        temperature=0, top_p=1, max_tokens=max_tokens, stream=True,
        extra_body={"top_k": 0, "repetition_penalty": repetition_penalty,
                    "stream_options": {"include_usage": True}},
    )
    with stream:
        for chunk in stream:
            if getattr(chunk, "usage", None):
                usage = chunk.usage.model_dump()
            if chunk.choices and chunk.choices[0].delta.content:
                if ttft is None:
                    ttft = time.perf_counter() - t0
                parts.append(chunk.choices[0].delta.content)
    elapsed = time.perf_counter() - t0
    raw = "".join(parts)
    with open(raw_path, "w", encoding="utf-8") as f:
        f.write(raw)
    return {"latency_s": elapsed, "ttft_s": ttft, "usage": usage, "raw_chars": len(raw)}


def main() -> None:
    job = json.load(open(sys.argv[1], encoding="utf-8"))
    out_dir = os.path.join("/outputs/sota_real_img2cad", job["batch"])
    os.makedirs(out_dir, exist_ok=True)
    client = OpenAI(base_url=BASE_URL, api_key="EMPTY", timeout=6000)
    max_tokens = int(job.get("max_tokens", 8192))
    repetition_penalty = float(job.get("repetition_penalty", 1.0))
    # 预热一次，避免首张图计入图编译 / 缓存建立
    if not job.get("skip_warmup"):
        infer(client, pad(job["items"][0]["image"])[0], os.path.join(out_dir, "_warmup.txt"),
              max_tokens=max_tokens, repetition_penalty=repetition_penalty)
    for item in job["items"]:
        t0 = time.perf_counter()
        data_url, geo = pad(item["image"])
        preprocess_s = time.perf_counter() - t0
        runs = [infer(client, data_url, os.path.join(out_dir, f"{item['id']}__r{i}.txt"),
                      max_tokens=max_tokens, repetition_penalty=repetition_penalty)
                for i in range(job.get("repeats", 1))]
        meta = {"id": item["id"], "pad": {"offset_x": geo[0], "offset_y": geo[1], "scale": geo[2]},
                "canvas": CANVAS, "preprocess_s": preprocess_s,
                "max_tokens": max_tokens, "repetition_penalty": repetition_penalty,
                "runs": runs}
        with open(os.path.join(out_dir, f"{item['id']}.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        print(f"[svg] {item['id']}: {runs[0]['latency_s']:.1f}s, tokens={runs[0]['usage']}", flush=True)
    print("ALL_DONE", len(job["items"]), flush=True)


if __name__ == "__main__":
    main()
