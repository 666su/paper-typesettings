"""安全回归校验：参数白名单 / 路径穿越 / API Key 重定向泄露。

为什么单独一个脚本
------------------
本项目的 js_api 会把前端传入的 journal_id、lang 等拼进文件路径和
main.typ 的 #import 语句。只要 WebView 里能执行任意脚本（例如项目自带的
术语表被注入 HTML），这些参数就成了攻击面。这里把「非法输入必须被拒绝」
固化成可复跑的断言。

用法：python tools/verify_security.py
"""
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import main  # noqa: E402
import custom_journal  # noqa: E402
from pipeline import translator  # noqa: E402

fails: list[str] = []


def chk(name: str, cond, detail: str = "") -> bool:
    ok = bool(cond)
    print(f"  [{'OK  ' if ok else 'FAIL'}] {name}" + (f"  -> {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)
    return ok


api = main.Api()

# 1) journal_id 白名单：非法/未知 id 不得进入构建链（会被拼进 main.typ）
with tempfile.TemporaryDirectory() as td:
    (Path(td) / "paper.md").write_text("---\ntitle: t\n---\n\nhi\n", encoding="utf-8")

    for bad in ("../evil", "ieee-trans\n#read(\"/etc/passwd\")", "no-such-journal", ""):
        try:
            main.builder.build(td, bad)
            rejected = False
        except ValueError:
            rejected = True
        except Exception:  # noqa: BLE001
            rejected = False
        chk(f"build 拒绝非法/未知 journal id：{bad!r}", rejected)

    try:
        main.builder.build(td, "ieee-trans")
        accepted = True
    except Exception as e:  # noqa: BLE001
        accepted = False
        print(f"       已知期刊构建失败：{e}")
    chk("build 接受已知 journal id（ieee-trans）", accepted)

# 2) 语言代码白名单：会拼进 paper.<lang>.md / terms.<src>-<tgt>.tsv
for bad in ("../../x", "zh/../..", "", "english"):
    chk(f"get_terms 拒绝语言代码 {bad!r}", api.get_terms(bad, "en").get("ok") is False)
    chk(f"load_translation 拒绝语言代码 {bad!r}", api.load_translation(bad).get("ok") is False)

# 3) 自定义期刊删除：只允许 id 形态，防路径穿越
chk("custom_journal.delete 拒绝路径穿越 id",
    custom_journal.delete("../../evil") is False)

# 4) API Base URL 只允许 http(s)
for bad in ("file:///etc/passwd", "ftp://x/y", "not-a-url"):
    try:
        translator.LlmEndpoint(bad, "m").chat_url
        rejected = False
    except ValueError:
        rejected = True
    chk(f"LlmEndpoint 拒绝非 http(s) Base URL：{bad!r}", rejected)

# 5) 跨主机重定向不得带走 Authorization（API Key）
h = translator._SameOriginAuthRedirectHandler()
req = urllib.request.Request(
    "https://api.example.com/v1/chat/completions", data=b"{}", method="POST")
req.add_header("Authorization", "Bearer secret")
req.add_header("Content-Type", "application/json")
cross = h.redirect_request(req, None, 302, "Found", {}, "https://evil.example.com/steal")
same = h.redirect_request(req, None, 302, "Found", {}, "https://api.example.com/other")
chk("跨主机重定向丢弃 Authorization", cross is not None and not cross.has_header("Authorization"))
chk("同主机重定向保留 Authorization", same is not None and same.has_header("Authorization"))

print()
if fails:
    print(f"[FAIL] {len(fails)} 项未通过：{fails}")
    sys.exit(1)
print("[PASS] 安全回归校验全部通过")
