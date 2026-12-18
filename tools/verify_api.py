"""校验 GUI 的 JS <-> Python 接口契约。

app.js 里是 `journals.forEach(...)` 且读 `j.id / j.label / j.desc`：
后端若返回 dict（而不是 list），前端会直接抛 "forEach is not a function"，
期刊按钮一个都渲染不出来。这个脚本把该契约变成可断言的测试。

修订说明（变异测试驱动）
------------------------
旧版**全部依赖 `assert`**。变异测试把 `DEFAULT_JOURNAL` 改成一个不存在的 id 后：

* `python tools/verify_api.py`      -> rc=1，正确报错；
* `python -O tools/verify_api.py`   -> rc=**0**，而且打印出荒谬的
  「[OK] DEFAULT_JOURNAL='no-such-journal' 在列表中」——
  因为 `-O` 会把 assert 语句整条剥离，检查全部消失、脚本却照样绿。

因此这里不再用 assert，改为显式判定 + 统一退出码：
即使在 `-O` 下，检查依然生效。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import main  # noqa: E402

# app.js 消费的字段（见 src/ui/app.js 的 initJournals）
REQUIRED_FIELDS = {"id", "label", "desc"}

fails: list[str] = []


def chk(name: str, cond, detail: str = "") -> bool:
    ok = bool(cond)
    print(f"  [{'OK  ' if ok else 'FAIL'}] {name}" + (f"  -> {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)
    return ok


api = main.Api()
res = api.get_journals()

chk("get_journals 返回 dict", isinstance(res, dict), f"实际 {type(res).__name__}")
if not isinstance(res, dict):
    print(f"\n[FAIL] 契约已破，后续检查无法继续：{res!r}")
    sys.exit(1)

chk("返回体 ok is True", res.get("ok") is True, repr(res))

journals = res.get("journals")
chk("journals 是 list（app.js 用 forEach）", isinstance(journals, list),
    f"实际 {type(journals).__name__}；返回 dict 会让前端直接抛 forEach is not a function")

if isinstance(journals, list) and journals:
    bad = [j for j in journals if not isinstance(j, dict)]
    chk("每项都是 dict", not bad, repr(bad[:2]))
    for j in journals:
        if not isinstance(j, dict):
            continue
        missing = REQUIRED_FIELDS - set(j)
        chk(f"期刊 {j.get('id')!r} 字段齐全", not missing, f"缺少 {missing}")
else:
    chk("journals 非空", False, repr(journals))

ids = [j["id"] for j in journals] if isinstance(journals, list) else []
if ids:
    print(f"       （{len(ids)} 个期刊：{ids}）")
    for j in journals:
        print(f"         id={j['id']!r} label={j['label']!r} desc={j['desc']!r}")

# 前端 selectJournal 默认值与 config 的默认刊要一致
chk(f"DEFAULT_JOURNAL={main.config.DEFAULT_JOURNAL!r} 在期刊列表内",
    main.config.DEFAULT_JOURNAL in ids)

# 每个期刊都必须能在 templates/ 找到模板文件（否则点按钮就崩）
for key, val in main.config.JOURNALS.items():
    tpl = main.config.templates_dir() / val["template"]
    chk(f"期刊 {key} 的模板存在", tpl.exists(), str(tpl))

# 派生刊依赖的母版也必须存在（如 cjc.typ 会 #import "cn-core.typ"）
# 注意：只检查模板内部的 Typst import（形如 #import "xxx.typ": fn），
# 不要被 Python 的 import 语句或注释里的字样误伤 —— 母版自身没有这种依赖。
import re as _re  # noqa: E402

_TYPST_IMPORT = _re.compile(r'^\s*#import\s+"([^"]+\.typ)"', _re.M)

for key, val in main.config.JOURNALS.items():
    p = main.config.templates_dir() / val["template"]
    if not p.exists():
        continue
    body = p.read_text(encoding="utf-8")
    for dep in _TYPST_IMPORT.findall(body):
        if dep == val["template"]:
            continue   # 自引用（不应出现，但别误报）
        dpath = main.config.templates_dir() / dep
        chk(f"期刊 {key} 依赖的母版 {dep} 存在", dpath.exists(), str(dpath))

# ⚠️ 回归保护（用户实测踩到）：
# build() 原先**写死**只拷贝 ("ieee-trans.typ", "cn-core.typ") 两个模板，
# 新增 4 本刊后没同步，导致点这几本刊报
#   "file not found ... .paper-typesetter/templates/cjc.typ"
# 现改为动态拷贝 templates/ 下所有 .typ。这里断言「注册表里的每个模板
# 都会被 build 纳入拷贝范围」，防止再次写死而漂移。
try:
    builder_templates = set(main.builder._all_templates())
except AttributeError:
    builder_templates = set()
missing_from_build = sorted(
    {v["template"] for v in main.config.JOURNALS.values()} - builder_templates
)
chk("build() 覆盖注册表里的全部模板（不得写死子集）",
    not missing_from_build,
    "build 未覆盖：%s" % missing_from_build)

# UI 三件套齐全
for name in ("index.html", "app.js", "style.css"):
    p = main.config.ui_dir() / name
    chk(f"UI 资源 {name} 存在", p.exists(), str(p))

print()
if fails:
    print(f"[FAIL] {len(fails)} 项未通过：{fails}")
    sys.exit(1)
print("[PASS] GUI 接口契约校验全部通过")