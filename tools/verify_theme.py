"""主题链路校验：用无头 Edge 渲染真实界面，读计算样式核对主题是否真的生效。

为什么需要这个脚本
------------------
README「已实测验证」表里有一行「主题真的生效」，但项目里**长期没有对应脚本**——
结论只存在于一次性的手工操作里，无法复跑、也无法防止回归。
本脚本把它固化下来。

做法：复用 `docs/screenshots/ui_preview.html`（它注入假后端、驱动真实 `app.js`），
在其 `</body>` 前插入探针脚本，把 `getComputedStyle` 的结果写进 `<pre id="PROBE">`，
再用 `msedge --headless --dump-dom` 取回。探针文件是临时产物，跑完即删。

用法：python tools/verify_theme.py
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCREEN = ROOT / "docs" / "screenshots"
SRC_HTML = SCREEN / "ui_preview.html"
PROBE_HTML = SCREEN / "_probe.html"

EDGE_CANDIDATES = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
)

PROBE_JS = """
<script>
setTimeout(function () {
  try {
    var r = document.documentElement;
    var cs = getComputedStyle(r);
    var bs = getComputedStyle(document.body);
    var tb = document.getElementById("toolbar");
    var parts = [
      "palette=" + (r.dataset.palette || ""),
      "mode=" + (r.dataset.mode || ""),
      "bg=" + bs.backgroundColor,
      "color=" + bs.color,
      "root=" + cs.fontSize,
      "accent=" + cs.getPropertyValue("--accent").trim(),
      "toolbarBg=" + (tb ? getComputedStyle(tb).backgroundColor : "")
    ];
    var pre = document.createElement("pre");
    pre.id = "PROBE";
    pre.textContent = parts.join("|");
    document.body.appendChild(pre);
  } catch (e) {
    var p2 = document.createElement("pre");
    p2.id = "PROBE";
    p2.textContent = "ERROR=" + e;
    document.body.appendChild(p2);
  }
}, 600);
</script>
"""

CASES = [
    ("中性/浅色",   dict(palette="neutral",  mode="light", scale="1",    accent="blue"),
     {"bg": "rgb(246, 247, 248)", "color": "rgb(32, 38, 50)"}),
    ("中性/深色",   dict(palette="neutral",  mode="dark",  scale="1",    accent="blue"),
     {"bg": "rgb(24, 27, 32)", "color": "rgb(232, 234, 237)"}),
    ("高对比/浅色", dict(palette="contrast", mode="light", scale="1",    accent="blue"),
     {"bg": "rgb(255, 255, 255)", "color": "rgb(0, 0, 0)"}),
    ("高对比/深色", dict(palette="contrast", mode="dark",  scale="1",    accent="blue"),
     {"bg": "rgb(0, 0, 0)", "color": "rgb(255, 255, 255)"}),
    ("护眼米/浅色", dict(palette="sepia",    mode="light", scale="1",    accent="blue"),
     {}),                                    # 只验「偏暖」：R 明显大于 B
    ("字号 85%",    dict(palette="neutral",  mode="light", scale="0.85", accent="blue"),
     {"root": "13.6px"}),
    ("字号 125%",   dict(palette="neutral",  mode="light", scale="1.25", accent="blue"),
     {"root": "20px"}),
    ("字号 140%",   dict(palette="neutral",  mode="light", scale="1.4",  accent="blue"),
     {"root": "22.4px"}),
    ("强调色 蓝",   dict(palette="neutral",  mode="light", scale="1",    accent="blue"),
     {"accent": "#3b82f6"}),
    ("强调色 青绿", dict(palette="neutral",  mode="light", scale="1",    accent="teal"),
     {"accent": "#0d9488"}),
    ("强调色 紫",   dict(palette="neutral",  mode="light", scale="1",    accent="violet"),
     {"accent": "#7c3aed"}),
    ("强调色 橙",   dict(palette="neutral",  mode="light", scale="1",    accent="orange"),
     {"accent": "#ea580c"}),
    ("强调色 品红", dict(palette="neutral",  mode="light", scale="1",    accent="magenta"),
     {"accent": "#db2777"}),
]


def find_edge() -> Path | None:
    for p in EDGE_CANDIDATES:
        if p.exists():
            return p
    return None


def build_probe() -> None:
    html = SRC_HTML.read_text(encoding="utf-8")
    if "</body>" not in html:
        raise SystemExit(f"{SRC_HTML} 里找不到 </body>，插入点失效")
    PROBE_HTML.write_text(html.replace("</body>", PROBE_JS + "</body>"), encoding="utf-8")


def run_case(edge: Path, params: dict) -> dict:
    url = PROBE_HTML.as_uri() + "?" + "&".join(f"{k}={v}" for k, v in params.items())
    with tempfile.TemporaryDirectory(prefix="edge_probe_") as tmp:
        p = subprocess.run(
            [str(edge), "--headless=new", "--disable-gpu", "--no-first-run",
             f"--user-data-dir={tmp}", "--virtual-time-budget=8000", "--dump-dom", url],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    m = re.search(r'<pre id="PROBE">(.*?)</pre>', p.stdout or "", re.DOTALL)
    if not m:
        return {"_raw": (p.stdout or "")[-400:]}
    out = {}
    for part in m.group(1).strip().split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def rgb_tuple(s: str):
    m = re.match(r"rgba?\((\d+),\s*(\d+),\s*(\d+)", s or "")
    return tuple(int(x) for x in m.groups()) if m else None


def main() -> int:
    edge = find_edge()
    if edge is None:
        print("[SKIP] 未找到 msedge.exe（本机没装 Edge 或路径不同）")
        print("       本次没有验证任何东西，以退出码 2 结束——跳过不等于通过。")
        return 2
    if not SRC_HTML.exists():
        print(f"[FAIL] 缺少 {SRC_HTML}")
        return 1

    build_probe()
    fails: list[str] = []
    try:
        for name, params, expect in CASES:
            got = run_case(edge, params)
            problems = []
            if "_raw" in got:
                problems.append(f"页面未产出探针结果：{got['_raw']!r}")
            for k, want in expect.items():
                if got.get(k) != want:
                    problems.append(f"{k}: 期望 {want}，实际 {got.get(k)!r}")
            if name.startswith("护眼米"):
                t = rgb_tuple(got.get("bg", ""))
                if not t:
                    problems.append(f"底色无法解析: {got.get('bg')!r}")
                elif t[0] <= t[2]:
                    problems.append(f"底色不偏暖: rgb{t}（应 R > B）")

            mark = "OK  " if not problems else "FAIL"
            print(f"  [{mark}] {name:12s} bg={got.get('bg','?'):22s} "
                  f"color={got.get('color','?'):22s} root={got.get('root','?'):8s} "
                  f"accent={got.get('accent','?')}")
            for pr in problems:
                print(f"         -> {pr}")
            if problems:
                fails.append(name)
    finally:
        PROBE_HTML.unlink(missing_ok=True)

    print()
    if fails:
        print(f"[FAIL] {len(fails)}/{len(CASES)} 组未通过：{fails}")
        return 1
    print(f"[PASS] 主题链路全部通过（{len(CASES)}/{len(CASES)} 组）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
