# 项目审计报告

- 审计日期：2026-12-18
- 审计对象：PaperTypesetter（论文排版）源码、构建脚本、依赖、文档与仓库卫生
- 审计方法：逐文件阅读 + 静态检索（凭据/子进程/HTML 注入/路径拼接）+ 可复跑校验脚本 + 变异点复核
- 结论：**核心功能与测试基线健康；发现并修复 11 处问题（其中 2 处高、6 处中、3 处低），残留风险见第 5 节**

## 1. 项目概览

- 技术栈：Python 3.11+ / pywebview（WebView2）/ Typst / Pandoc / PyYAML；打包用 PyInstaller
- 结构：`src/`（GUI + 构建/导入/导出/翻译管线）、`templates/`（Typst 期刊模板）、
  `assets/`（图标与 CSL）、`tools/`（可复跑校验脚本）、`docs/`、`spec/`、`tests/`
- 凭据策略：API Key 只写 `%APPDATA%\论文排版\credentials.json`，前端只拿脱敏串
- 许可：MIT（PyMuPDF 为可选 AGPL 依赖）

## 2. 发现与处置

| # | 严重度 | 问题 | 影响 | 处置 |
|---|---|---|---|---|
| 1 | 高 | `build.bat` 在 PyInstaller 续行（`^`）中间夹了 `REM` 注释行 | cmd 会把 `REM ...` 当作命令参数传给 PyInstaller，构建直接失败；后续参数行也被当成独立命令 | 已把说明移到命令之前，续行内只保留参数（已用最小 `.bat` 复现验证） |
| 2 | 高 | `requirements.txt` 直接安装 PyMuPDF，`build.bat` 又 `--hidden-import fitz` | 与 README/决策 5「MIT 主项目不捆绑 AGPL」自相矛盾；默认构建出的 exe 实际携带 AGPL 组件（现有 `dist/` 中确有 `fitz`） | 拆出 `requirements-optional.txt`；`build.bat` / `_build_exe.ps1` 默认 `--exclude-module fitz`，仅 `WITH_PYMUPDF=1` 时安装并打包 |
| 3 | 中 | `_build_exe.ps1` 与 `build.bat` 漂移：仍 `--exclude-module PIL`、缺 `pystray._win32` 隐藏导入 / 图标 / 生成图标步骤 | 用该脚本打出的 exe 托盘会静默失效（README 明确记录过该事故） | 已与 `build.bat` 对齐（不排除 PIL、补 hidden-import/icon/make_icon、可选 fitz） |
| 4 | 中 | `builder.build()` 的 `journal_id` 未校验，直接拼进 `main.typ` 的 `#import` | 若前端参数被篡改（XSS/调试），可注入 Typst 代码或构造路径穿越 | 新增 `config.known_journal_ids()/is_known_journal()`；`build()` 只接受注册表内且符合 `[A-Za-z0-9_-]{1,80}` 的 id |
| 5 | 中 | `lang` / `src` / `tgt` 直接拼进文件名（`paper.<lang>.md`、`terms.<src>-<tgt>.tsv`）；`custom_journal.delete()` 的 id 也未校验 | 理论上可借参数构造路径穿越 | `main.py` 统一 `_lang_ok()`（2–5 个字母）；`delete()` 只接受 id 形态 |
| 6 | 中 | `urllib` 跨主机重定向会保留 `Authorization` 头；Base URL 未限制协议 | 恶意/被劫持的兼容端点可把 API Key 转发到第三方；`file://` 等协议也可被填入 | 新增同源重定向处理器（跨主机丢弃 Authorization）；`LlmEndpoint.chat_url` 与 `credentials._normalize` 只接受 `http(s)` |
| 7 | 中 | 前端多处 `innerHTML` 拼接未转义：期刊名/说明、服务名/模型/Base URL、翻译报告中的路径与术语未遵守列表 | 术语表随工程分享（可进 git），恶意内容可在 WebView 内执行脚本并调用 js_api | 统一用已有 `esc()` 转义（`renderTranslateReport`、期刊下拉、服务列表） |
| 8 | 低 | `get_compare()` 计算术语方向时固定源语言为 `zh`，英译中（`paper.zh.md`）会读 `terms.zh-zh.tsv` | 对照视图的术语统计/告警方向错误 | 改为按目标语言反推源语言（`en→zh` / `zh→en`） |
| 9 | 低 | 4 个文件存在 Python 3.12 `SyntaxWarning: invalid escape sequence`（docstring 中的 `\c`、`` \` ``） | 未来 Python 版本可能升级为错误 | docstring 改为原始字符串 `r"""` |
| 10 | 低 | README / 设计文档存在过期陈述（"还不是 git 仓库""没有 .gitignore/LICENSE""当前仍是 PNG"），并含作者本机绝对路径 | 误导新接手者；泄露本机目录结构 | 已更新陈述，本机路径替换为 `<项目目录>` |
| 11 | 中 | `_fetch_deps.ps1` 下载 GB/T 7714 CSL 时用了不存在的上游短名 `gb-t-7714-…`（README 已警告过该坑） | 运行该脚本会在 GB CSL 处 404 并中断，后续打包缺 CSL | 改为上游真实名 `china-national-standard-gb-t-7714-2015-numeric.csl`，本地仍存为 `gb-7714-2015-numeric.csl` |

## 3. 代码质量与架构观察

**做得好的部分**

- 关键不变量有专门脚本守护，且用变异测试验证过脚本会变红（见 `docs/verify-report.md`）
- 设置/凭据读写做了容错、范围钳制、原子写与损坏备份
- 翻译链路的保护结构（图/表/公式/引用/代码逐字节保留）有指纹比对与失败拒收，不做静默降级
- 子进程调用统一走 `config.no_window()`，避免窗口闪烁；错误信息对用户可读
- API Key 不回传前端明文（`public_view()` + 脱敏显示）

**可改进但未在本次改动（避免扩大变更面）**

- 错误响应会把完整 `traceback` 返回前端（本地桌面应用，风险低；对外暴露时建议只返回摘要并写日志）
- `main.py` 未配置 logging handler，`log.warning` 在 windowed 模式下不可见；建议落盘到 `%APPDATA%`
- 预览 SVG 通过 `innerHTML` 注入（内容由本机 Typst→PyMuPDF 生成，可信）；若未来引入外部 SVG，需改走白名单/沙箱
- 无 CI；`tools/verify_*.py` 需手工执行。建议加一个 `tools/verify_all.py` 或 GitHub Actions（Windows runner）
- `pystray` 为 LGPL-3.0，`Pandoc` 为 GPL-2.0-or-later，打包分发 exe 时需履行相应义务（已写入 `THIRD-PARTY-NOTICES.md`）
- 凭据为明文 JSON（`%APPDATA%`），依赖用户目录 ACL；如需更强保护可接 Windows Credential Manager

## 4. 验证结果

审计后（含修复）在 Python 3.12.10 + PyMuPDF + pywebview 环境下重跑：

| 脚本 | 结果 |
|---|---|
| `tools/verify.py` | PASS（IEEE / 中文核心样例编译、标题回退、整数关键词） |
| `tools/verify_translate.py` | PASS（切片/占位符/术语/并发/重试等全量断言） |
| `tools/verify_api.py` | PASS（期刊列表契约、模板齐全、UI 三件套） |
| `tools/verify_ui.py` | PASS（id/class/apiCall/settings 键一致） |
| `tools/verify_tray.py` | PASS（关闭语义、降级路径、构建脚本检查） |
| `tools/verify_import.py` | PASS（docx/tex/md 导入） |
| `tools/verify_export.py` | PASS（Word/LaTeX 导出） |
| `tools/verify_front_matter.py` | PASS |
| `tools/verify_settings.py` | PASS |
| `tools/verify_settings_robust.py` | PASS |
| `tools/verify_frozen.py` | PASS（打包态资源解析 18/18） |
| `tools/verify_security.py`（新增） | PASS（参数白名单、路径穿越、重定向丢 Authorization） |
| `python -W error::SyntaxWarning -m py_compile` 全量 | 0 警告 |

说明：本次未重新打包 exe（`dist/` 不在仓库内），也未在真实交互窗口下手工点击验证；
`build.bat` 的续行修复通过等价的最小 cmd 用例复现确认，正式打包前建议再跑一次
`_fetch_deps.ps1` → `build.bat` 并核对托盘与预览行为。

## 5. 残留风险与建议

1. **密钥泄露面**：凭据明文存于用户目录；若机器被他人访问或目录被同步，Key 可读。
   建议后续接系统凭据库，或至少在界面提示"Key 仅本机明文保存"。
2. **GPL/AGPL 分发义务**：默认 exe 仍会捆绑 Pandoc（GPL-2.0+）与 pystray（LGPL-3.0）。
   发布二进制时请附 `THIRD-PARTY-NOTICES.md` 并遵守对应义务；不要用默认构建再捆绑 PyMuPDF。
3. **WebView 本地页面无 CSP**：目前动态内容已转义，但若新增外部内容渲染入口，应同步加转义或 CSP。
4. **测试依赖**：`verify.py` 需要 PyMuPDF（可选依赖）才能跑 PDF 文本断言；CI 上需显式安装
   `requirements-optional.txt`（仅用于测试，不代表要打包进 exe）。
5. **仓库卫生**：`.gitignore` 已排除 `dist/`、`build/`、`_verify/`、`bin/` 下的 exe、
   `custom-templates/`、`output/`、`.paper-typesetter/`、`paper.*.md` 与个人文档；
   提交前仍建议执行一次密钥扫描（如 gitleaks）。
