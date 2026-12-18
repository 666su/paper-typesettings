"""一体化写作器入口：编辑器 + 实时预览 + 期刊按钮 + 导入导出。

技术栈：Python + pywebview（调用系统 WebView2），预览用 typst 导出 PNG 页。
"""
import base64
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import traceback
from pathlib import Path

import webview

import config
import credentials
import settings
from pipeline import builder, exporter, importer, translator
from tray import Tray

log = logging.getLogger("paper")

_LANG_RE = re.compile(r"^[A-Za-z]{2,5}$")


def _lang_ok(code) -> bool:
    """语言代码只允许 2~5 个字母（zh / en / ja / eng ...）。

    它会拼进文件名（terms.<src>-<tgt>.tsv、paper.<lang>.md）。前端若被注入
    脚本或参数被篡改，任意字符串可能造成路径穿越；在 API 入口统一拦住。
    """
    return isinstance(code, str) and bool(_LANG_RE.match(code))


DEFAULT_MD = """---
title: "English Title of the Paper"
title_cn: "论文中文标题"
authors:
  - name: "张三"
    affiliation: 1
affiliations:
  - id: 1
    dept: "电子信息学院"
    org: "某大学"
    city: "北京"
    country: "中国"
abstract: "Abstract in English."
abstract_cn: "中文摘要。"
keywords: ["keyword1", "keyword2"]
keywords_cn: ["关键词1", "关键词2"]
---

# 引言

正文从这里开始。行内公式 $E = mc^2$，独立公式：

$$ f = \\frac{1}{2\\pi\\sqrt{LC}} $$

引用文献用 [@ref1]。

## 结构设计

插入图片：`![图注](figures/result.png)`

| 参数 | 数值 |
|------|------|
| 频率 | 30 GHz |
"""


class Api:
    def __init__(self):
        self.project_dir = None
        # 上次全文翻译的会话记录：失败段单独重试（决策 11）靠它定位。
        # 只活在内存里——重启后让「重新全文翻译」即可，绝不写盘藏状态。
        self._last_trans = None

    # ---------- 基础 ----------
    def _win(self):
        return webview.windows[0] if webview.windows else None

    def get_journals(self):
        """期刊列表（含级别标签 / 搜索别名 / 版式是否已核对）。

        ⚠️ 必须返回**数组**：前端用 journals.forEach(...) 渲染。
        直接返回 dict 会在 JS 侧抛 "forEach is not a function"。
        字段契约：id / label / desc（+ levels / alias / verified）。
        """
        return {
            "ok": True,
            "journals": config.journal_index(),
            "levels": list(config.LEVELS),
            "default": config.DEFAULT_JOURNAL,
        }

    def get_journal_detail(self, journal_id):
        """单本刊详情，含「版式是否已与官方模板核对」的诚实标注。"""
        try:
            j = config.JOURNALS.get(journal_id)
            if not j:
                return {"ok": False, "error": "未知期刊：%s" % journal_id}
            return {
                "ok": True,
                "id": journal_id,
                "label": j.get("label", journal_id),
                "note": j.get("note", ""),
                "levels": list(j.get("levels", []) or []),
                "verified": bool(j.get("verified", False)),
                "template": j.get("template", ""),
                "template_exists": (
                    config.templates_dir() / j.get("template", "")
                ).exists(),
            }
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    # ---------- 自定义期刊（导入投稿要求 → 自动识别 → 保存复用） ----------
    def analyze_guidelines(self, text):
        """从投稿要求文字自动识别排版参数（不落盘，纯分析）。

        返回 style（与 custom_journal.PARAM_SPEC 对齐，全键）+ hits（人类
        可读的识别摘要）+ spec（前端表单渲染用）。识别是规则启发式，
        识别不到的参数用母版默认值，界面可再编辑。
        """
        try:
            import custom_journal
            style, hits = custom_journal.detect_style(text or "")
            return {
                "ok": True,
                "style": style,
                "hits": hits,
                "spec": custom_journal.param_spec(),
            }
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def save_custom_journal(self, name, style, source_text="", source_name=""):
        """保存自定义期刊：生成 <id>.typ 模板 + <id>.json 元数据。"""
        try:
            import custom_journal
            jid, typ_path = custom_journal.save(
                name or "", style or {}, source_text or "", source_name or "")
            return {"ok": True, "id": jid, "path": str(typ_path)}
        except ValueError as e:
            # 用户输入问题（没填名字/名字过长等）：给人话而不是 traceback
            return {"ok": False, "error": str(e)}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def delete_custom_journal(self, journal_id):
        """删除自定义期刊（模板 + 元数据）。"""
        try:
            import custom_journal
            removed = custom_journal.delete(journal_id or "")
            if not removed:
                return {"ok": False, "error": "没有找到该自定义期刊"}
            return {"ok": True}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def import_guidelines_file(self):
        """选择投稿要求文件（txt/md/docx/pdf/tex），抽取纯文本。"""
        w = self._win()
        files = w.create_file_dialog(
            webview.OPEN_DIALOG,
            file_types=("投稿要求 (*.txt;*.md;*.docx;*.pdf;*.tex)",
                        "所有文件 (*.*)")) if w else None
        if not files:
            return {"ok": False, "error": "未选择文件"}
        try:
            import custom_journal
            text, name = custom_journal.extract_text_file(files[0])
            return {"ok": True, "text": text, "source_name": name}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---------- 设置 ----------
    def get_settings(self):
        """设置面板所需的全部信息：当前值 + 可选项枚举 + 配置文件路径。

        可选项也由后端给出，避免前端自己再维护一份枚举而跟后端漂移。
        """
        try:
            return {
                "ok": True,
                "settings": settings.get(),
                "path": str(settings.path()),
                "options": {
                    "palettes": list(settings.PALETTES),
                    "modes": list(settings.MODES),
                    "accents": list(settings.ACCENTS),
                    "ui_scale_range": list(settings.UI_SCALE_RANGE),
                    "ppi_range": list(settings.PPI_RANGE),
                    "autosave_range": list(settings.AUTOSAVE_RANGE),
                },
            }
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def set_settings(self, patch):
        """局部更新设置（深合并），返回更新后的完整设置。"""
        try:
            return {"ok": True, "settings": settings.update(patch or {})}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def reset_settings(self):
        try:
            return {"ok": True, "settings": settings.reset()}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def open_settings_folder(self):
        """在资源管理器里定位 settings.json（找不到文件就打开所在目录）。"""
        try:
            p = settings.path()
            if p.exists():
                subprocess.Popen(["explorer", "/select,", str(p)])
            else:
                os.startfile(str(p.parent))
            return {"ok": True, "path": str(p)}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def pick_folder(self):
        """选择一个文件夹（设置里挑自备字体目录用）。未选则返回 ok=False。"""
        w = self._win()
        dirs = w.create_file_dialog(webview.FOLDER_DIALOG) if w else None
        if not dirs:
            return {"ok": False, "error": "未选择文件夹"}
        return {"ok": True, "dir": dirs[0]}

    # ---------- 项目 ----------
    def new_project(self):
        w = self._win()
        dirs = w.create_file_dialog(webview.FOLDER_DIALOG) if w else None
        if not dirs:
            return {"ok": False, "error": "未选择文件夹"}
        self.project_dir = dirs[0]
        p = Path(self.project_dir)
        if not (p / "paper.md").exists():
            (p / "paper.md").write_text(DEFAULT_MD, encoding="utf-8")
        if not (p / "ref.bib").exists():
            (p / "ref.bib").write_text(
                "@article{ref1,\n  author={Zhang, San},\n  title={Title},\n"
                "  journal={J. Example},\n  year={2024},\n  volume={1},\n  pages={1--10}\n}\n",
                encoding="utf-8")
        return {"ok": True, "dir": self.project_dir}

    def open_project(self):
        w = self._win()
        dirs = w.create_file_dialog(webview.FOLDER_DIALOG) if w else None
        if not dirs:
            return {"ok": False, "error": "未选择文件夹"}
        self.project_dir = dirs[0]
        return {"ok": True, "dir": self.project_dir}

    def load_paper(self):
        if not self.project_dir:
            return {"ok": False, "error": "请先新建或打开项目"}
        p = Path(self.project_dir) / "paper.md"
        return {"ok": True, "md": p.read_text(encoding="utf-8") if p.exists() else DEFAULT_MD}

    def save_paper(self, md):
        if not self.project_dir:
            return {"ok": False, "error": "请先新建或打开项目"}
        (Path(self.project_dir) / "paper.md").write_text(md, encoding="utf-8")
        return {"ok": True}

    def import_file(self):
        if not self.project_dir:
            return {"ok": False, "error": "请先新建或打开项目"}
        w = self._win()
        files = w.create_file_dialog(
            webview.OPEN_DIALOG,
            file_types=("文档 (*.docx;*.tex;*.md)", "所有文件 (*.*)")) if w else None
        if not files:
            return {"ok": False, "error": "未选择文件"}
        try:
            importer.import_file(files[0], Path(self.project_dir) / "paper.md")
            md = (Path(self.project_dir) / "paper.md").read_text(encoding="utf-8")
            return {"ok": True, "md": md}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---------- 排版 ----------
    def build(self, md, journal):
        """排版预览。

        优先走「可选中文字」的 SVG 预览（PyMuPDF 可用时），否则自动降级为
        PNG 位图。降级不是失败——界面会据 svg=False 提示「文字选不中」。
        """
        if not self.project_dir:
            return {"ok": False, "error": "请先新建或打开项目"}
        try:
            self.save_paper(md)
            try:
                builder.build(self.project_dir, journal)
            except builder.FrontMatterError as fe:
                # 稿源头部写错了：这是**用户输入问题**，要给人话而不是 traceback。
                # 返回 error_kind 让前端用更醒目的样式显示，并保留行号定位。
                return {
                    "ok": False,
                    "error_kind": "front_matter",
                    "line": getattr(fe, "line", 0),
                    "error": str(fe),
                }

            note = ""
            if builder.has_svg_preview():
                try:
                    pages = builder.preview_svg_pages(self.project_dir)
                    return {
                        "ok": True, "mode": "svg", "svg": True,
                        "pages": pages, "count": len(pages),
                        "font_gaps": builder.preview_font_gaps(pages),
                        "note": "",
                    }
                except Exception:
                    # SVG 失败则降级，但**把原因带回界面**，绝不静默
                    note = "SVG 预览生成失败，已降级为 PNG。"
                    log.warning("SVG 预览失败，降级为 PNG：%s", traceback.format_exc())

            ppi = int(settings.get()["preview"]["ppi"])
            imgs = [self._img_b64(p)
                    for p in builder.preview_pages(self.project_dir, ppi=ppi)]
            return {
                "ok": True, "mode": "png", "svg": False,
                "pages": imgs, "count": len(imgs),
                "note": note or builder.svg_preview_reason(),
            }
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    @staticmethod
    def _img_b64(p):
        return "data:image/png;base64," + base64.b64encode(Path(p).read_bytes()).decode()

    def export(self, kind, journal):
        if not self.project_dir:
            return {"ok": False, "error": "请先新建或打开项目"}
        if not config.is_known_journal(journal):
            return {"ok": False, "error": "未知期刊：%s" % journal}
        try:
            outdir = Path(self.project_dir) / "output"
            outdir.mkdir(exist_ok=True)
            base = "论文"
            if kind == "pdf":
                p = outdir / f"{base}-{journal}.pdf"
                exporter.export_pdf(self.project_dir, journal, p)
            elif kind == "docx":
                p = outdir / f"{base}.docx"
                exporter.export_docx(self.project_dir, journal, p)
            elif kind == "latex":
                p = outdir / f"{base}.tex"
                exporter.export_latex(self.project_dir, journal, p)
            else:
                return {"ok": False, "error": "未知导出类型"}
            return {"ok": True, "path": str(p)}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def export_translation(self, kind, lang, journal=None):
        """导出译文 paper.<lang>.md 为 PDF / Word / LaTeX（决策 10 补齐）。

        同一期刊样式渲染两种语言：复用导出链，只是把稿源换成译文文件
        （builder/exporter 均加了 md_path 参数，绝不覆盖 paper.md）。
        """
        if not self.project_dir:
            return {"ok": False, "error": "请先新建或打开项目"}
        if not _lang_ok(lang):
            return {"ok": False, "error": "不支持的语言代码：%s" % lang}
        try:
            proj = Path(self.project_dir)
            src = proj / ("paper.%s.md" % lang)
            if not src.is_file():
                return {"ok": False, "error": "找不到译文文件：%s" % src.name}
            journal = journal or settings.get().get("journal")
            if not config.is_known_journal(journal):
                return {"ok": False, "error": "未知期刊：%s" % journal}
            outdir = proj / "output"
            outdir.mkdir(exist_ok=True)
            if kind == "pdf":
                p = outdir / ("论文-%s-译文.pdf" % journal)
                exporter.export_pdf(str(proj), journal, p, md_path=src)
            elif kind == "docx":
                p = outdir / "论文-译文.docx"
                exporter.export_docx(str(proj), journal, p, md_path=src)
            elif kind == "latex":
                p = outdir / "论文-译文.tex"
                exporter.export_latex(str(proj), journal, p, md_path=src)
            else:
                return {"ok": False, "error": "未知导出类型"}
            return {"ok": True, "path": str(p)}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}



    # ---------- 翻译：凭据配置（决策 6 / 8） ----------
    def get_credentials(self):
        """返回凭据视图。**绝不回传明文 Key**，只给脱敏串。"""
        try:
            return {"ok": True, "credentials": credentials.public_view()}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def save_credentials(self, patch):
        """保存凭据。含 api_key 的条目才覆盖 Key，空 Key 表示「保持原值」。

        这样界面回显脱敏串后再保存，不会把已存的 Key 抹掉。
        """
        try:
            patch = patch or {}
            cur = credentials.get()
            old = {
                (e.get("base_url"), e.get("model")): e.get("api_key", "")
                for e in (cur.get("endpoints") or [])
            }
            eps = []
            for e in (patch.get("endpoints") or []):
                if not isinstance(e, dict):
                    continue
                base = (e.get("base_url") or "").strip()
                model = (e.get("model") or "").strip()
                if not base or not model:
                    continue
                key = (e.get("api_key") or "").strip()
                if not key:
                    # 空 Key：沿用原值（界面只显示脱敏串，不回传明文）
                    key = old.get((base, model), "")
                eps.append({
                    "label": (e.get("label") or "").strip() or model,
                    "base_url": base, "model": model, "api_key": key,
                    "timeout": e.get("timeout", 120),
                })
            data = {
                "endpoints": eps,
                "active_provider": patch.get("active_provider")
                or cur.get("active_provider", "deepseek"),
                "translate": patch.get("translate") or cur.get("translate", {}),
            }
            credentials.save(data)
            return {"ok": True, "credentials": credentials.public_view()}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def open_credentials_folder(self):
        """在资源管理器里定位凭据文件（方便用户自行备份/删除）。"""
        try:
            p = credentials.path()
            if p.exists():
                subprocess.Popen(["explorer", "/select,", str(p)])
            else:
                os.startfile(str(p.parent))
            return {"ok": True, "path": str(p)}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def get_providers(self):
        """厂商预设 + 当前是否具备可选中文字预览能力。"""
        try:
            return {
                "ok": True,
                "providers": credentials.public_view()["providers"],
                "svg_preview": builder.has_svg_preview(),
                "svg_reason": builder.svg_preview_reason(),
            }
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    # ---------- 翻译：术语表（决策 12） ----------
    def get_terms(self, src="zh", tgt="en"):
        """读两级术语表（工程级覆盖全局级）。"""
        try:
            if not (_lang_ok(src) and _lang_ok(tgt)):
                return {"ok": False, "error": "不支持的语言代码"}
            if not self.project_dir:
                return {"ok": False, "error": "请先新建或打开项目"}
            gpath, ppath = translator.terms_direction_paths(
                credentials.appdata_dir(), self.project_dir, src, tgt)
            merged = translator.merge_terms(
                translator.load_terms(gpath), translator.load_terms(ppath))
            return {
                "ok": True,
                "project_path": str(ppath),
                "global_path": str(gpath),
                "terms": [{"source": t.source, "target": t.target,
                           "note": t.note} for t in merged],
            }
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def save_terms(self, text, src="zh", tgt="en"):
        """把术语表 TSV 写入**工程级**文件（可进 git、随项目分享）。"""
        try:
            if not (_lang_ok(src) and _lang_ok(tgt)):
                return {"ok": False, "error": "不支持的语言代码"}
            if not self.project_dir:
                return {"ok": False, "error": "请先新建或打开项目"}
            _g, ppath = translator.terms_direction_paths(
                credentials.appdata_dir(), self.project_dir, src, tgt)
            ppath.write_text(text or "", encoding="utf-8")
            parsed = translator.parse_terms_tsv(text or "")
            return {"ok": True, "path": str(ppath), "count": len(parsed)}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    # ---------- 翻译：执行（决策 7 / 11） ----------
    def _load_terms(self, src_lang, tgt_lang, source_text):
        """加载两级术语表并**按源文过滤**（只留原文里真出现过的词条）。

        不过滤的后果（调研 BabelDOC / TransTeX 一致结论）：全局术语表累积
        了其它工程的词条，全量注入稀释注意力；更糟的是 check_terms 会把
        「原文里根本没有的词」报成未遵守——满屏误报等于没有告警。
        """
        _g, ppath = translator.terms_direction_paths(
            credentials.appdata_dir(), self.project_dir or ".",
            src_lang, tgt_lang)
        merged = translator.merge_terms(
            translator.load_terms(_g), translator.load_terms(ppath))
        return translator.filter_terms_for_document(merged, source_text or "")

    def _make_engine(self, target_lang, terms):
        """组装翻译引擎（全文翻译与失败段重试共用同一套配置）。"""
        pool = credentials.build_pool()
        tr_cfg = credentials.get().get("translate") or {}
        lang_name = "English" if target_lang == "en" else "中文"

        review_pool = None
        review_model = (tr_cfg.get("review_model") or "").strip()
        if review_model:
            eps = credentials.endpoints()
            # 审校沿用第一条服务的 base_url/key，但换模型（多模型分工）
            if eps:
                from pipeline.translator import KeyPool, LlmEndpoint
                review_pool = KeyPool([LlmEndpoint(
                    base_url=eps[0]["base_url"], model=review_model,
                    api_key=eps[0].get("api_key", ""),
                    label=review_model,
                    timeout=int(tr_cfg.get("timeout", 120)),
                )])

        return translator.Translator(
            pool,
            system_prompt=translator.make_system_prompt(lang_name),
            max_workers=int(tr_cfg.get("max_workers", 4)),
            retries=int(tr_cfg.get("retries", 2)),
            review_pool=review_pool,
            review_prompt=translator.REVIEW_PROMPT,
            target_lang=target_lang,
            terms=terms,   # 按段命中注入（引擎内部只注入本段出现的条目）
        )

    def translate(self, md, target_lang="en", src_lang="zh", mode="full",
                  journal=None):
        """翻译正文并写出 paper.<lang>.md。

        mode: full（全文）/ 预留 paragraph 等
        失败/取消**绝不静默**：报告里带 failed_slots，译文里保留原文而非残缺拼接。
        """
        if not self.project_dir:
            return {"ok": False, "error": "请先新建或打开项目"}
        if not (_lang_ok(target_lang) and _lang_ok(src_lang)):
            return {"ok": False, "error": "不支持的语言代码"}
        try:
            self.save_paper(md)
            proj = Path(self.project_dir)

            # 1) 编译一次，确保稿源有效（也顺带刷新结构）
            journal = journal or settings.get().get("journal")
            if not config.is_known_journal(journal):
                return {"ok": False, "error": "未知期刊：%s" % journal}
            builder.build(str(proj), journal)

            # 2) 术语（按源文过滤）+ 组装引擎
            terms = self._load_terms(src_lang, target_lang, md)
            eng = self._make_engine(target_lang, terms)

            # 3) 执行
            self._cancel = threading.Event()
            out_md, units, report = translator.translate_document(
                md, eng, cancel=self._cancel)
            self._cancel = None

            # 4) 术语告警（决策 13：注入 + 告警，不硬替换）
            unmatched = translator.check_terms(out_md, terms)
            report["terms_unmatched"] = [t.source for t in unmatched]
            report["terms_total"] = len(terms)

            # 5) 写译文文件（独立新文件，复用现有排版链）
            #    先给原稿留一份带时间戳的备份：翻译会写出新文件、且界面允许
            #    把译文载入编辑器，万一用户误保存覆盖了 paper.md，还能找回。
            try:
                bdir = proj / builder.WORK_DIRNAME / "backup"
                bdir.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime("%Y%m%d-%H%M%S")
                shutil.copy2(proj / "paper.md", bdir / ("paper-%s.md" % stamp))
            except OSError:
                pass  # 备份失败不阻断翻译（但原文仍在 paper.md，未被改动）
            out_path = proj / ("paper.%s.md" % target_lang)
            out_path.write_text(out_md, encoding="utf-8")
            report["path"] = str(out_path)
            report["mode"] = mode

            # 6) 留下重试会话（决策 11「失败段单独重试」）：记住原文/译文/
            #    失败定位。下次 retry_translate 只翻失败段，不重复烧 token。
            self._last_trans = {
                "orig_md": md, "out_md": out_md, "lang": target_lang,
                "src_lang": src_lang, "journal": journal, "terms": terms,
                "report": dict(report),
            }
            return {"ok": True, "report": report, "md": out_md}
        except Exception:
            self._cancel = None
            return {"ok": False, "error": traceback.format_exc()}

    def retry_translate(self):
        """只重译上次失败的段（README 决策 11，参考 TransTeX 的补译机制）。

        前提：本次会话里刚跑过全文翻译，且 paper.md 未被改动。
        重试产物仍走同一校验链；未失败的段逐字节保留，不重复计费。
        """
        if not self.project_dir:
            return {"ok": False, "error": "请先新建或打开项目"}
        try:
            st = self._last_trans
            if not st:
                return {"ok": False, "error": "没有可重试的翻译记录，请先全文翻译一次"}
            proj = Path(self.project_dir)
            cur = (proj / "paper.md").read_text(encoding="utf-8")
            if cur != st["orig_md"]:
                return {"ok": False, "error": "原文自上次翻译后已修改，请重新全文翻译"}
            eng = self._make_engine(st["lang"], st["terms"])
            self._cancel = threading.Event()
            out_md, _u, rep = translator.retry_failed(
                st["orig_md"], st["out_md"],
                (st["report"].get("failed_slots") or []),
                eng, cancel=self._cancel)
            self._cancel = None

            out_path = proj / ("paper.%s.md" % st["lang"])
            out_path.write_text(out_md, encoding="utf-8")
            unmatched = translator.check_terms(out_md, st["terms"])
            rep["terms_unmatched"] = [t.source for t in unmatched]
            rep["terms_total"] = len(st["terms"])
            rep["path"] = str(out_path)
            rep["mode"] = "retry"
            st["out_md"] = out_md
            st["report"] = rep
            return {"ok": True, "report": rep, "md": out_md}
        except ValueError as e:
            # 结构不一致/定位失效：给人话，不带 traceback 淹没用户
            self._cancel = None
            return {"ok": False, "error": str(e)}
        except Exception:
            self._cancel = None
            return {"ok": False, "error": traceback.format_exc()}

    def translate_text(self, text, target_lang="en", src_lang="zh"):
        """翻译一小段文字（「选中翻译」用）。不写文件，只回传译文。"""
        try:
            if not (_lang_ok(target_lang) and _lang_ok(src_lang)):
                return {"ok": False, "error": "不支持的语言代码"}
            if not (text or "").strip():
                return {"ok": False, "error": "没有选中文字"}
            terms = self._load_terms(src_lang, target_lang, text)
            eng = self._make_engine(target_lang, terms)
            eng.max_workers = 1
            segs = eng.translate_segments([text])
            s = segs[0]
            if s.status != "ok":
                return {"ok": False, "error": s.error or "翻译失败"}
            return {"ok": True, "text": s.translated, "tokens": s.tokens}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def cancel_translate(self):
        """请求取消（已翻部分不丢）。"""
        try:
            if getattr(self, "_cancel", None) is not None:
                self._cancel.set()
                return {"ok": True}
            return {"ok": False, "error": "当前没有进行中的翻译"}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def list_translations(self):
        """列出工程里已生成的译文（paper.<lang>.md）。"""
        try:
            if not self.project_dir:
                return {"ok": False, "error": "请先新建或打开项目"}
            proj = Path(self.project_dir)
            items = []
            for p in sorted(proj.glob("paper.*.md")):
                if p.name == "paper.md":
                    continue
                lang = p.name[len("paper."):-len(".md")]
                items.append({
                    "lang": lang, "name": p.name, "path": str(p),
                    "mtime": p.stat().st_mtime,
                    "size": p.stat().st_size,
                })
            return {"ok": True, "items": items, "original": str(proj / "paper.md")}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def load_translation(self, lang):
        """读取某份译文（**只读**，绝不写 paper.md）。"""
        try:
            if not _lang_ok(lang):
                return {"ok": False, "error": "不支持的语言代码：%s" % lang}
            if not self.project_dir:
                return {"ok": False, "error": "请先新建或打开项目"}
            p = Path(self.project_dir) / ("paper.%s.md" % lang)
            if not p.is_file():
                return {"ok": False, "error": "找不到译文 %s" % p.name}
            return {"ok": True, "md": p.read_text(encoding="utf-8"), "path": str(p)}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def get_compare(self, lang):
        """原文 / 译文**对照**数据（只读，不改任何文件）。

        这是修掉「翻完看不见原文」的关键：对照视图独立于编辑器，
        因此编辑器里放的是原文还是译文，都不影响对照阅读。
        """
        try:
            if not _lang_ok(lang):
                return {"ok": False, "error": "不支持的语言代码：%s" % lang}
            if not self.project_dir:
                return {"ok": False, "error": "请先新建或打开项目"}
            proj = Path(self.project_dir)
            orig = proj / "paper.md"
            trans = proj / ("paper.%s.md" % lang)
            if not orig.is_file():
                return {"ok": False, "error": "找不到原文 paper.md"}
            if not trans.is_file():
                return {"ok": False, "error": "找不到译文 %s" % trans.name}
            pairs, aligned = translator.align_pairs(
                orig.read_text(encoding="utf-8"),
                trans.read_text(encoding="utf-8"))
            # 术语对照告警（决策 13）：术语表按方向分文件，
            # 用与翻译链相同的命名（terms.<src>-<tgt>.tsv）；
            # 注意必须给 "%" 表达式加括号："/" 的优先级高于 "%"，
            # 写成 proj / "terms.%s.tsv" % lang 会先做路径拼接再取模，必然 TypeError。
            # 源语言 = 与目标语言相反的那一侧（zh→en / en→zh）
            src_lang = "en" if lang.lower() == "zh" else "zh"
            _gpath, ppath = translator.terms_direction_paths(
                credentials.appdata_dir(), proj, src_lang, lang)
            terms = translator.merge_terms(
                translator.load_terms(_gpath), translator.load_terms(ppath))
            return {
                "ok": True,
                "lang": lang,
                "aligned": aligned,
                "pairs": pairs,
                "count": len(pairs),
                "original": str(orig),
                "translated": str(trans),
                "terms": len(terms),
            }
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def restore_backup(self):
        """把最近一次翻译备份还原为 paper.md（误覆盖时的救命入口）。"""
        try:
            if not self.project_dir:
                return {"ok": False, "error": "请先新建或打开项目"}
            bdir = Path(self.project_dir) / builder.WORK_DIRNAME / "backup"
            if not bdir.is_dir():
                return {"ok": False, "error": "没有可用的备份"}
            items = sorted(bdir.glob("paper-*.md"),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            if not items:
                return {"ok": False, "error": "没有可用的备份"}
            latest = items[0]
            shutil.copy2(latest, Path(self.project_dir) / "paper.md")
            return {"ok": True, "restored": str(latest),
                    "count": len(items)}
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}

    def translate_status(self):
        """是否具备翻译条件 + 可选中文字预览是否可用。"""
        try:
            eps = credentials.endpoints()
            return {
                "ok": True,
                "ready": bool(eps) and any(e.get("api_key") for e in eps),
                "endpoint_count": len(eps),
                "svg_preview": builder.has_svg_preview(),
                "svg_reason": builder.svg_preview_reason(),
                "appdata": str(credentials.appdata_dir()),
            }
        except Exception:
            return {"ok": False, "error": traceback.format_exc()}


def main():
    api = Api()
    # 用 ui_dir() 而非 app_root()：PyInstaller 6.x 的 onedir 会把 --add-data
    # 放进 _internal/，而 ui_dir() 会优先在 _MEIPASS 里找，两种模式都能命中。
    html = str(config.ui_dir() / "index.html")

    # 窗口底色跟随已保存的主题，避免深色模式下启动瞬间闪一下白底
    mode = settings.get()["theme"]["mode"]
    bg = "#181B20" if mode == "dark" else "#F6F7F8"

    window = webview.create_window(
        config.APP_NAME, html, js_api=api,
        width=1280, height=800, min_size=(960, 600),
        background_color=bg,
    )

    # 点 X 收进托盘而不是退出（语义见 tray.py 顶部说明）
    tray = Tray(window, config.APP_NAME, config.icon_path())
    window.events.closing += tray.on_closing
    if not tray.start():
        # 托盘起不来时必须**摘掉**处理器：否则点 X 仍会把窗口 hide() 掉，
        # 却没有托盘图标能恢复，程序就成隐身的了。
        window.events.closing -= tray.on_closing
        log.warning("托盘不可用，关闭按钮恢复为正常退出")

    webview.start(debug=False)


if __name__ == "__main__":
    main()
