# 校验脚本可信度审查 + 全量复跑报告

日期：2026-09-23
范围：`PaperTypesetter/` 全部校验脚本的**可信度审查**，以及修复后的**全量复跑**
方法：变异测试（mutation test）——不看代码"觉得对不对"，而是往源码里注入一个**本该被抓到的错误**，看脚本是否真的变红

---

## 摘要（TL;DR）

1. **README 那张「已实测验证」表里，有一行是错的。**
   「托盘关闭语义」声称通过，实测 `verify_tray.py` **2 项 FAIL**。根因不是产品代码有问题，
   而是**测试从未走上它声称覆盖的代码路径**。

2. **校验脚本本身存在 7 类「绿着失败」漏洞**，其中 4 处会让脚本在功能彻底损坏时**依然返回退出码 0**。
   这意味着此前"跑一遍全绿"并不能证明任何事。

3. 已全部修复，并用**第二轮变异测试 9/9** 证明"修完真的能变红"。

4. 修复后全量复跑：**10 个脚本全部通过**（8 个原有 + 2 个新增）。
   三项重活（LaTeX 实编 / 无头 Edge 主题 / exe 启动）也全部执行完毕。

5. `src/` 下的**产品代码未作任何改动** —— 所有问题都在测试侧。
   唯一的例外说明：`tray.py` 的生产逻辑经实测是**正确的**（见 §1.3）。

---

## 环境

| 项 | 值 |
|---|---|
| Python | 3.11.3（`D:\app\Python3.11\python.exe`） |
| typst / pandoc | `bin/typst.exe` (52.5 MB) / `bin/pandoc.exe` (233.6 MB) |
| TeX | TeX Live 2026 的 `xelatex` |
| 浏览器 | Microsoft Edge（`C:\Program Files (x86)\...\msedge.exe`） |
| 打包产物 | `dist/论文排版/论文排版.exe`（13838456 字节 = 13.2 MiB；onedir 整体 354156877 字节 = 337.75 MiB，与 README 的 337.7 MB 吻合） |
| CSL | `ieee.csl`、`gb-7714-2015-numeric.csl` |

---

## 1. 阶段一：校验脚本可信度审查

### 1.1 方法

对每个脚本注入一个「它本该抓到」的错误，观察退出码与输出：

* 读原字节 → 注入 → 跑目标脚本 → 按原字节还原 → **SHA256 校验还原到位**
* 全部注入点都在 `try/finally` 中还原；两轮变异测试的 `还原失败项` 均为**无**

### 1.2 修复前的可信度矩阵

| 编号 | 脚本 | 注入的错误 | 实测 rc | 判定 |
|---|---|---|---|---|
| M1 | `verify_export.py` | `export_docx` 静默不写文件 | **0** | ❌ 假通过，且打印 `[OK] ... -> 14546 bytes`（**读的是上次遗留的旧文件**） |
| M1c | `verify_export.py` | 同上，但先清掉旧产物 | **0** | ❌ 打印 `[OK] ... -> 0 bytes` —— **没产出文件也算 OK** |
| M2 | `verify_import.py` | `import_file` 必抛异常 | **0** | ❌ 三个来源齐刷刷 `[FAIL]`，退出码仍是 0 |
| M3 | `verify_ui.py` | 把 `DEFAULTS` 里真实的 `dir` 键改名 | **0** | ❌ 仍报 `[OK] settings 默认值含 dir`（源码别处有 `.get("dir")` 字样） |
| M4a | `verify_api.py` | `DEFAULT_JOURNAL` 改成不存在的 id | 1 | ✅ 正常模式能抓到 |
| M4b | `verify_api.py` | 同上 + `python -O` | **0** | ❌ assert 被整条剥离，还打印「`[OK] DEFAULT_JOURNAL='no-such-journal' 在列表中`」 |
| M5 | `verify_frozen.py` | 移走 `dist/` | **0** | ❌ `[SKIP]` + rc=0 —— **跳过 = 通过** |
| M6 | `verify_tray.py` | （行为探针，非注入） | — | ❌ 三条用例测的都是同一条降级路径 |

### 1.3 关键发现：`verify_tray.py` 测的不是它声称的东西

`verify_tray.py` 第 95 行构造的是 `Tray(w, "论文排版", None)` 且**从未调用 `start()`**，
所以 `Tray._icon` 恒为 `None`，`on_closing()` 一路命中 `src/tray.py` 里的降级分支
（第 67-70 行「无托盘图标 → 放行关闭」）。

行为探针实测（`M6`）：

```
无 _icon（verify_tray.py 现状）        返回=True   hide调用=0  -> 放行关闭(会退出!)
有 _icon（真实使用路径）               返回=False  hide调用=1  -> 取消关闭(留住窗口)
有 _icon + hide 抛异常                 返回=True   hide调用=0  -> 放行关闭(会退出!)
无 _icon + hide 抛异常（现状测的）      返回=True   hide调用=0  -> 放行关闭(会退出!)
```

由此产生三个后果：

1. **基线就失败**：「未退出时：返回 False（取消关闭）」「未退出时：窗口被隐藏」两项 `FAIL`，退出码 1
   —— 而 README 表声称该行通过。
2. **假通过**：「隐藏失败时仍返回 True（避免窗口关不掉）」虽然显示 `[OK]`，
   但 `hide()` 调用次数为 **0** —— 它根本没走到目标代码，是被前面的降级分支提前 `return` 掉的。
3. **平凡真**：「窗口未被销毁」（`destroyed == 0`）、「`_show` 能恢复窗口」在错误前提下自动成立。

**重要澄清：`src/tray.py` 的产品逻辑是正确的。** 装上 `_icon` 后，主路径
（`hide()` + 返回 `False`）与异常兜底路径（返回 `True`）**都完全符合预期**。
问题 100% 在测试构造上。

### 1.4 其余静态审查发现

| 脚本 | 问题 |
|---|---|
| `verify_ui.py` | 第 52 行 `tpl_ids` 定义后**从未使用**（死代码，模板 id 检查形同虚设） |
| `verify_ui.py` / `verify_settings.py` | 同一个事实两套正则：`apiCall\("([^"]+)"` vs `apiCall\(\s*"([a-z_]+)"` |
| `verify_ui.py` / `verify_settings.py` | 功能大面积重叠（API 契约、DOM id、class 名），两处维护必然漂移 |
| `verify_settings.py` | 第 55/62 行正则扫 `app.js` **原文（含注释）**，与 `verify_ui.py` 剥注释的做法不一致 |
| `verify_api.py` | 检查**全部**依赖 `assert`（见 M4b） |
| `verify_frozen.py` | `dist` 缺失时用退出码 0 表示跳过 |
| 项目根 `verify.py` | 与 `tools/verify.py` 功能重复的旧版，同样不设退出码，且 `pdf.exists()` 为 False 时也打印 `[OK]` |
| `check_pdf.py` / `render_both.py` / `warncheck.py` | 纯人工辅助工具，无判定逻辑（属定位问题，非缺陷） |

---

## 2. 阶段二：修复

**新增 `tools/verifylib.py`** —— 把「扫源码」的预处理与断言收敛成一份，消除口径漂移的根因：

* `strip_css_comments()` / `strip_js_comments()`（JS 只剥**整行**注释，避免误伤 `"https://..."`）
* `API_CALL` 正则（全项目唯一口径）
* `leaf_keys()` —— 把嵌套 dict 摊平成 `theme.palette` 这样的键路径
* `Checks` 类 —— 统一「检查 + 汇总 + 退出码」

| 脚本 | 修复内容 |
|---|---|
| `verify_export.py` | 导出前**先删目标文件**；要求文件存在且非空；任一不满足 `sys.exit(1)` |
| `verify_import.py` | 累计失败并在结尾 `sys.exit(1)`；`has_head` / `cite_ok` 从"只打印"改为**硬断言** |
| `verify_ui.py` | 删除死代码 `tpl_ids`；设置键检查改为**导入模块取真值**（`leaf_keys(settings.DEFAULTS)`）；改用 `verifylib` |
| `verify_settings.py` | 扫枚举前先剥 JS 注释；统一 `API_CALL` |
| `verify_api.py` | **弃用 `assert`**，改显式判定 + 统一退出码（`-O` 下依然生效） |
| `verify_frozen.py` | `dist` 缺失时改为 `sys.exit(2)`，并明确打印「跳过不等于通过」 |
| `verify_tray.py` | 新增 `FakeIcon` 与 `make_tray(with_icon=...)`；**主路径 / 降级路径 / 隐藏失败 / 真退出链路**四条路径分别覆盖；新增「确实调用过 `hide()`」断言 |
| 项目根 `verify.py` | 改为**废弃薄壳**，委托给 `tools/verify.py`（保持向后兼容） |

**新增两个正式资产**（README 表里声称有、但项目里长期没有对应脚本的两行）：

* `tools/verify_theme.py` —— 无头 Edge 读 `getComputedStyle` 验证主题
* `tools/verify_settings_robust.py` —— 在**临时目录**验证 settings 健壮性

### 2.1 修复后复测：9/9 符合预期

| 编号 | 注入 | 修复前 rc | 修复后 rc | 期望 |
|---|---|---|---|---|
| M1 | 导出静默不产出 | 0 ❌ | **1** | 1 ✅ |
| M2 | 导入全链路抛异常 | 0 ❌ | **1** | 1 ✅ |
| M3 | settings 缺 `dir` 键 | 0 ❌ | **1** | 1 ✅ |
| M4a | 默认期刊不存在 | 1 ✅ | 1 | 1 ✅ |
| M4b | 同上 + `python -O` | 0 ❌ | **1** | 1 ✅ |
| M5 | `dist` 缺失 | 0 ❌ | **2** | 2 ✅ |
| M6 | 托盘关闭语义翻反 | — | **1** | 1 ✅ |
| M9 | CSS 注释里写旧类名 | — | **0** | 0 ✅（剥注释有效，不误报） |
| M11 | 后端强调色多一项 | — | **1** | 1 ✅ |

> M9 是**反向**用例：往 `style.css` 追加注释 `/* 历史坑备忘：button.journal 与 .page-label 都曾写错 */`，
> 脚本**不应**变红。rc=0 说明剥注释逻辑正确。

---

## 3. 阶段三：全量复跑

修复后 10 个脚本全部 `exit=0`：

| 脚本 | rc | 关键数字 |
|---|---|---|
| `tools/verify.py` | 0 | 两刊各生成 `main.typ`、**预览 2 页**、PDF 164192 / 102056 bytes |
| `tools/verify_api.py` | 0 | 2 个期刊、字段齐全、模板与 UI 三件套齐全 |
| `tools/verify_import.py` | 0 | docx / tex / md **3/3** 通过，PDF 153854 / 148435 / 164192 bytes |
| `tools/verify_export.py` | 0 | docx 14546 / 14543 bytes；tex **7511 / 7478** bytes |
| `tools/verify_ui.py` | 0 | JS 引用 **30 个 id**、**13 个 apiCall**；settings 8 个键路径 |
| `tools/verify_settings.py` | 0 | 前端/后端 ACCENTS 一致、5 套配色 CSS 规则齐全 |
| `tools/verify_frozen.py` | 0 | **14/14** 命中 |
| `tools/verify_tray.py` | 0 | **24 项全 OK**（修复前 2 项 FAIL） |
| `tools/verify_theme.py`（新） | 0 | **13/13** 组 |
| `tools/verify_settings_robust.py`（新） | 0 | **12/12** 项 |

---

## 4. 三项重活

### 4.1 LaTeX 实编（`xelatex`）

两个导出的 `.tex` 都**产出 2 页 PDF**。`xelatex` 返回码为 1，但日志中**全部 `!` 错误均为 SVG 图**：

```
! Package svg Error: File `result_svg-tex.pdf' is missing.
! Package svg Error: File `result_svg-tex.pdf_tex' is missing.
! Package graphics Error: Division by 0.
```

即本机缺 `rsvg-convert` / `inkscape`（`pandoc` 侧也报了同一条 warning）。
**与 README「已知边界 2」完全一致，非流水线缺陷。**

### 4.2 无头 Edge 主题读数（13/13）

| 组合 | 实测 |
|---|---|
| 中性 / 浅色 | `rgb(246, 247, 248)` 底 + `rgb(32, 38, 50)` 字 |
| 中性 / 深色 | `rgb(24, 27, 32)` 底 + `rgb(232, 234, 237)` 字 |
| 高对比 / 浅色 | `rgb(255, 255, 255)` 底 + `rgb(0, 0, 0)` 字 |
| 高对比 / 深色 | `rgb(0, 0, 0)` 底 + `rgb(255, 255, 255)` 字 |
| 护眼米 / 浅色 | `rgb(250, 248, 245)` —— R > B，确属偏暖 |
| 字号 85% / 125% / 140% | 根字号 `13.6px` / `20px` / `22.4px` |
| 强调色 | `#3b82f6` / `#0d9488` / `#7c3aed` / `#ea580c` / `#db2777` 精确命中 |

### 4.3 exe 实际启动

```
进程存活 10 秒：True
MainWindowHandle=0   Title=''
线程数=15            工作集=115.5 MB
[pywebview] WebView2 initialization failed: (0x80070578): 无效的窗口句柄。
```

进程**稳定存活、无提前退出**（与 README 一致）；`MainWindowHandle=0` 与 WebView2 报错
正是 README「关于界面」段落已诚实声明的**本会话环境限制**。
已 `taskkill /T /F` 清理，**残留进程 0**。

---

## 5. README「已实测验证」表逐行对照

| # | README 行 | 本次实测 | 判定 |
|---|---|---|---|
| 1 | IEEE 样例编译 | 2 页 ✓；`I.`×3 `A.`×1 `1)`×2 ✓；`(1)`/`(2)` ✓；`References` ✓；`[1]`/`[2]` ✓ | ✅ 一致 |
| 2 | 中文核心样例编译 | 2 页 ✓；`2.1`×2 `2.1.1`×1 ✓；`图 1`/`表 1`/`参考文献` ✓ | ✅ 一致 |
| 3 | 引用分组 | IEEE `[1] , [2]` ✓；中文 `[ 1 , 2 ]`（pypdf 抽取带空格，视觉为 `[1,2]`） | ✅ 一致 |
| 4 | 换刊重排参考文献 | `ieee.tex` → `S. Zhang and S. Li, ``Design of…`；`cn.tex` → `ZHANG S, LI S. Design of…` | ✅ 一致 |
| 5 | 导入 docx / tex / md | 3/3 通过，均带 YAML 头、引用还原 | ✅ 一致 |
| 6 | 导出 PDF / Word / LaTeX | 4 个文件均有效非空 | ✅ 一致 |
| 7 | LaTeX 导出真的能编译 | 两个 `.tex` 均 2 页 PDF，唯一报错是 SVG | ✅ 一致 |
| 8 | LaTeX 参考文献实体 | 两 `.tex` 均含 `CSLReferences` 与 `\CSLRightInline{...}` 条目 | ✅ 一致 |
| 9 | CSL 资产可信 | `ieee.csl` = `B4C7619F…48DE3`；`gb-7714…` = `D9CD04F9…0C0C7`，**与上游 SHA256 相同** | ✅ 一致 |
| 10 | GUI 接口契约 | 断言通过；但 README 写「`get_journals` 返回 **list**」——实际返回 **dict**（`{ok, journals}`），list 在 `journals` 字段 | ⚠️ **表述不准确** |
| 11 | 打包态资源解析 | **14/14** | ✅ 一致 |
| 12 | exe 启动 | 存活 10s、无提前退出 | ✅ 一致 |
| 13 | **托盘关闭语义** | **修复前 2 项 FAIL**；且「隐藏失败」用例 `hide()` 调用 **0 次**（假通过） | ❌ **不一致** |
| 14 | 打包带托盘 | `verify_tray.py` 第 4 节 6 项全 OK | ✅ 一致 |
| 15 | 托盘真进了 exe | 归档 **2013** 行（README 写 2014），`pystray`×13、`PIL`×78，含 **`pystray._win32`** | ✅ 一致（计数差 1 为口径差异） |
| 16 | UI 契约 | JS 引用 **30 个 id**（README 写 29）、13 个 apiCall | ⚠️ **计数不符** |
| 17 | 主题真的生效 | **13/13** 组，数值与 README **逐字相同** | ✅ 一致 |
| 18 | settings.json 健壮性 | **12/12** 项 | ✅ 一致（但有残留，见 §6） |

**需要修订的 README 行：第 13 行（结论错误）、第 10 行与第 16 行（表述/计数）。**

---

## 6. 残留与遗留风险

| 项 | 说明 |
|---|---|
| `settings.json.bad` | 项目根残留 18 字节文件（内容 `{ this is not json`）。这是当初**直接在项目根手工验证** settings 健壮性留下的，`settings.json` 本身并不存在。新脚本 `verify_settings_robust.py` 已改为在临时目录做，不会再产生此类残留。**已删除。** |
| `dist/论文排版/settings.json` | exe 运行时在**同级目录**生成的配置文件（514 字节，内容为全默认值）。这是设计的落盘位置，非测试残留。**已核实不是校验脚本写的**：`verify_settings_robust.py` 的 monkeypatch 生效（`patch 后 settings.path()` 指向临时目录），且全盘无任何 `.bad` 文件。如需让下次启动回到「从未运行过」的状态，删掉它即可（内容是默认值，无损失）。 |
| 交互式界面未能验证 | 本会话 `MainWindowHandle=0`、WebView2 报 `0x80070578`，**真实 GUI 观感仍需你双击 exe 确认**。这是环境限制，非代码缺陷。 |
| SVG 图外部转换器缺失 | `rsvg-convert` / `inkscape` 未安装，影响 `pandoc` 转图与 LaTeX 的 `\includesvg`。属「已知边界 2」。 |
| 变异测试脚本未固化为正式资产 | 两轮变异测试驱动脚本目前在 `_mut_probe/`（工作区根，项目外）。它们会**主动往源码注入错误**，属危险工具，不建议放进 `tools/` 供人随手跑；但作为「校验脚本可信度」的证据值得保留。 |

---

## 7. 本次改动的文件

**新增**

* `PaperTypesetter/tools/verifylib.py`
* `PaperTypesetter/tools/verify_theme.py`
* `PaperTypesetter/tools/verify_settings_robust.py`

**修改**

* `PaperTypesetter/tools/verify_export.py`、`verify_import.py`、`verify_ui.py`、
  `verify_settings.py`、`verify_api.py`、`verify_frozen.py`、`verify_tray.py`
* `PaperTypesetter/verify.py`（改为委托薄壳）

**未改动**

* `PaperTypesetter/src/**` —— 全部产品代码，包括 `tray.py`
* `PaperTypesetter/README.md` —— 按约定保持原样，等你确认 §5 的三处修订后再动
