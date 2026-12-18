"""settings.json 健壮性校验：损坏 / 非法枚举 / 越界数值都必须安全回退。

为什么需要这个脚本
------------------
README「已实测验证」表里有一行「settings.json 健壮性」，此前同样**没有对应脚本**，
而且是靠直接在项目根写坏 `settings.json` 来手工验证的——现场因此残留了一个
`settings.json.bad`（内容 `{ this is not json`）。

本脚本改为在**临时目录**里做（monkeypatch `config.exe_dir()` 把设置目录指过去），
不碰项目里的任何真实文件。

用法：python tools/verify_settings_robust.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import config      # noqa: E402
import settings    # noqa: E402

fails: list[str] = []


def chk(name: str, cond, detail: str = "") -> None:
    print(f"  [{'OK  ' if cond else 'FAIL'}] {name}" + (f"  -> {detail}" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="pt_settings_"))
    config.exe_dir = lambda: tmp          # 「exe 同级」= 临时目录

    print("=== 1. 文件损坏 -> 备份 .json.bad 并回默认值 ===")
    (tmp / "settings.json").write_text("{ this is not json", encoding="utf-8")
    settings._cache = None
    d = settings.get()
    chk("回退到默认 palette=neutral", d["theme"]["palette"] == "neutral", str(d["theme"]))
    chk("回退到默认 mode=light", d["theme"]["mode"] == "light", str(d["theme"]))
    chk("损坏文件被备份为 settings.json.bad", (tmp / "settings.json.bad").exists())

    print("\n=== 2. 非法枚举 / 越界数值 ===")
    (tmp / "settings.json").write_text(
        '{"theme":{"palette":"nope","mode":"x","accent":"y","ui_scale":99},'
        '"preview":{"ppi":99999,"auto_refresh":1},'
        '"editor":{"autosave_seconds":-5},'
        '"document":{"colors":{"heading":"red","link":"#00ff00"}},'
        '"journal":"zzz"}', encoding="utf-8")
    settings._cache = None
    d2 = settings.get()
    chk("非法 palette -> neutral", d2["theme"]["palette"] == "neutral", str(d2["theme"]["palette"]))
    chk("非法 mode -> light", d2["theme"]["mode"] == "light", str(d2["theme"]["mode"]))
    chk("非法 accent -> blue", d2["theme"]["accent"] == "blue", str(d2["theme"]["accent"]))
    chk("ui_scale 99 -> 钳到 1.4", d2["theme"]["ui_scale"] == 1.4, str(d2["theme"]["ui_scale"]))
    chk("ppi 99999 -> 钳到 300", d2["preview"]["ppi"] == 300, str(d2["preview"]["ppi"]))
    chk("auto_refresh 给 1 -> False（bool 必须单独判，否则 True 会被当 int 放过）",
        d2["preview"]["auto_refresh"] is False, repr(d2["preview"]["auto_refresh"]))
    chk("autosave -5 -> 钳到 0", d2["editor"]["autosave_seconds"] == 0, str(d2["editor"]["autosave_seconds"]))
    chk("非法期刊 -> 默认刊", d2["journal"] == config.DEFAULT_JOURNAL, str(d2["journal"]))
    chk("非 #RRGGBB 颜色 -> #000000", d2["document"]["colors"]["heading"] == "#000000",
        str(d2["document"]["colors"]["heading"]))
    chk("合法 #00ff00 被保留", d2["document"]["colors"]["link"] == "#00ff00",
        str(d2["document"]["colors"]["link"]))

    print("\n=== 3. 保存 / 读取往返（原子写） ===")
    settings._cache = None
    settings.save(d2)
    chk("保存后可读回", settings.get()["theme"]["palette"] == "neutral")
    chk("不留 .tmp 残留", not list(tmp.glob("*.tmp")), str(list(tmp.glob("*.tmp"))))

    print()
    if fails:
        print(f"[FAIL] {len(fails)} 项未通过：{fails}")
        return 1
    print("[PASS] settings.json 健壮性全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
