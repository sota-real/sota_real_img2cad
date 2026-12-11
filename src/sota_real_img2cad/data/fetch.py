"""从 Wikimedia Commons 下载公开矢量图纸到 ``data/raw/``，并写 ``SOURCES.json``（许可 / 作者 / 来源页）。"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .sources import COMMONS_FILES, slugify

API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "sota-real-img2cad/0.1 (local research benchmark; https://example.invalid)"}


def _get(url: str, retries: int = 6) -> bytes:
    for i in range(retries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read()
        except urllib.error.HTTPError as e:  # noqa: PERF203
            if e.code not in (429, 500, 502, 503) or i == retries - 1:
                raise
            time.sleep(10 * (i + 1))
    raise RuntimeError("unreachable")


def _api(**params) -> dict:
    return json.loads(_get(API + "?" + urllib.parse.urlencode(params)))


def _strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub("<[^>]+>", "", s)).strip()


def fetch(raw_dir: Path, files: list[str] | None = None, sleep_s: float = 4.0) -> list[dict]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    files = files or COMMONS_FILES
    titles = [f if f.startswith("File:") else "File:" + f for f in files]
    info: dict[str, dict] = {}
    for i in range(0, len(titles), 10):
        d = _api(action="query", titles="|".join(titles[i : i + 10]), prop="imageinfo",
                 iiprop="url|extmetadata|size", format="json")
        for p in d["query"]["pages"].values():
            if "imageinfo" in p:
                info[p["title"]] = p["imageinfo"][0]
    sources_path = raw_dir / "SOURCES.json"
    sources = json.loads(sources_path.read_text()) if sources_path.is_file() else {}
    for title in titles:
        name = title[len("File:"):]
        ii = info.get(title)
        if ii is None:
            print(f"[skip] Commons 找不到：{title}")
            continue
        em = ii.get("extmetadata", {})
        rec = {
            "id": slugify(name),
            "commons_title": title,
            "file": name,
            "page": "https://commons.wikimedia.org/wiki/" + title.replace(" ", "_"),
            "url": ii["url"],
            "license": em.get("LicenseShortName", {}).get("value", "?"),
            "artist": _strip_html(em.get("Artist", {}).get("value", "?")),
            "description": _strip_html(em.get("ImageDescription", {}).get("value", ""))[:300],
            "bytes": ii.get("size", 0),
        }
        dest = raw_dir / name
        if not dest.is_file():
            time.sleep(sleep_s)
            dest.write_bytes(_get(ii["url"]))
            print(f"[ok] {name} ({rec['bytes'] // 1024} KB, {rec['license']})")
        sources[name] = rec
        sources_path.write_text(json.dumps(sources, indent=1, ensure_ascii=False))
    return list(sources.values())
