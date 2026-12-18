// 一体化写作器前端逻辑
let currentJournal = "ieee-trans";
let busy = false;
let SETTINGS = null;   // 后端设置快照
let OPTIONS = null;    // 后端给的枚举/范围
let dirty = false;     // 编辑器有未保存改动
let autosaveTimer = null;
let refreshTimer = null;

const $ = (id) => document.getElementById(id);

// 强调色候选：key 必须与后端 settings.ACCENTS 一致
const ACCENTS = {
  blue:    { color: "#3b82f6", label: "蓝" },
  teal:    { color: "#0d9488", label: "青绿" },
  violet:  { color: "#7c3aed", label: "紫" },
  orange:  { color: "#ea580c", label: "橙" },
  magenta: { color: "#db2777", label: "品红" },
};
const PALETTE_LABELS = {
  neutral: "中性（默认）",
  sepia: "护眼米",
  warm: "暖色",
  cool: "冷灰",
  contrast: "高对比",
};

function setStatus(text, kind) {
  const el = $("status");
  el.textContent = text;
  el.className = "status" + (kind ? " " + kind : "");
}

async function apiCall(fn, ...args) {
  // pywebview 注入 window.pywebview.api
  if (!window.pywebview || !window.pywebview.api) {
    setStatus("等待后端就绪…", "warn");
    return null;
  }
  return await window.pywebview.api[fn](...args);
}

/** 统一维护「未保存」状态：保存按钮上的小圆点比状态栏文字更容易看见。 */
function setDirty(v) {
  dirty = v;
  const b = $("btn-save");
  if (b) b.classList.toggle("dirty", v);
}

async function saveNow(quiet) {
  const res = await apiCall("save_paper", $("editor").value);
  if (res && res.ok) {
    setDirty(false);
    if (!quiet) setStatus("已保存", "ok");
  } else if (res) {
    setStatus("保存失败：" + (res.error || ""), "err");
  }
  return res;
}

/* ============================ 设置 / 主题 ============================ */

/** 把主题写进 DOM 变量，并缓存到 localStorage 供下次启动首屏防闪。 */
function applyTheme(th) {
  const r = document.documentElement;
  r.dataset.palette = th.palette;
  r.dataset.mode = th.mode;
  const a = ACCENTS[th.accent] || ACCENTS.blue;
  r.style.setProperty("--accent", a.color);
  r.style.setProperty("--accent-fg", "#ffffff");
  r.style.setProperty("--ui-scale", th.ui_scale);
  try {
    localStorage.setItem("pt-theme", JSON.stringify({
      palette: th.palette, mode: th.mode,
      accent: a.color, accentFg: "#ffffff", uiScale: th.ui_scale,
    }));
  } catch (e) { /* 隐身模式等写不了就算了，不影响功能 */ }
}

async function loadSettings() {
  const res = await apiCall("get_settings");
  if (!res || !res.ok) {
    setStatus("读取设置失败", "warn");
    return;
  }
  SETTINGS = res.settings;
  OPTIONS = res.options;
  $("set-path").textContent = res.path;
  applyTheme(SETTINGS.theme);
  fillSettingsForm();
  scheduleAutosave();
}

/** 局部更新设置：交给后端做深合并与校验，用返回值刷新界面。 */
async function patchSettings(patch) {
  const res = await apiCall("set_settings", patch);
  if (!res || !res.ok) {
    setStatus("保存设置失败", "err");
    return;
  }
  SETTINGS = res.settings;
  applyTheme(SETTINGS.theme);
  fillSettingsForm();
  scheduleAutosave();
}

function fillSettingsForm() {
  if (!SETTINGS || !OPTIONS) return;
  const th = SETTINGS.theme;

  // 配色方案
  const ps = $("set-palette");
  if (!ps.options.length) {
    OPTIONS.palettes.forEach((p) => {
      const o = document.createElement("option");
      o.value = p;
      o.textContent = PALETTE_LABELS[p] || p;
      ps.appendChild(o);
    });
  }
  ps.value = th.palette;

  $("set-night").checked = th.mode === "dark";

  // 强调色色块
  const box = $("set-accent");
  box.innerHTML = "";
  OPTIONS.accents.forEach((key) => {
    const a = ACCENTS[key];
    if (!a) return;
    const b = document.createElement("button");
    b.className = "swatch" + (key === th.accent ? " active" : "");
    b.style.background = a.color;
    b.title = a.label;
    b.onclick = () => patchSettings({ theme: { accent: key } });
    box.appendChild(b);
  });

  $("set-ui-scale").value = th.ui_scale;
  $("ui-scale-val").textContent = Math.round(th.ui_scale * 100) + "%";

  // 自动保存间隔
  const as = $("set-autosave");
  if (!as.options.length) {
    [["0", "关闭"], ["30", "30 秒"], ["60", "1 分钟"], ["120", "2 分钟"], ["300", "5 分钟"]]
      .forEach(([v, t]) => {
        const o = document.createElement("option");
        o.value = v; o.textContent = t;
        as.appendChild(o);
      });
  }
  as.value = String(SETTINGS.editor.autosave_seconds);

  // 预览清晰度
  const pp = $("set-ppi");
  if (!pp.options.length) {
    [["72", "低（72，最快）"], ["110", "中（110，默认）"], ["160", "高（160）"], ["220", "很高（220，较慢）"]]
      .forEach(([v, t]) => {
        const o = document.createElement("option");
        o.value = v; o.textContent = t;
        pp.appendChild(o);
      });
  }
  pp.value = String(SETTINGS.preview.ppi);

  $("set-auto-refresh").checked = SETTINGS.preview.auto_refresh;
  $("set-fonts-dir").value = SETTINGS.fonts.dir || "";
}

function openSettings() { $("settings-overlay").classList.remove("hidden"); }
function closeSettings() { $("settings-overlay").classList.add("hidden"); }

function bindSettings() {
  $("btn-settings").onclick = openSettings;
  $("btn-settings-close").onclick = closeSettings;
  $("settings-overlay").onclick = (e) => {
    if (e.target === $("settings-overlay")) closeSettings();  // 点遮罩关闭
  };

  $("set-palette").onchange = (e) => patchSettings({ theme: { palette: e.target.value } });
  $("set-night").onchange = (e) =>
    patchSettings({ theme: { mode: e.target.checked ? "dark" : "light" } });

  // 滑块拖动时只本地预览，松手才落盘（否则会疯狂写 settings.json）
  $("set-ui-scale").oninput = (e) => {
    const v = parseFloat(e.target.value);
    $("ui-scale-val").textContent = Math.round(v * 100) + "%";
    document.documentElement.style.setProperty("--ui-scale", v);
  };
  $("set-ui-scale").onchange = (e) =>
    patchSettings({ theme: { ui_scale: parseFloat(e.target.value) } });

  $("set-autosave").onchange = (e) =>
    patchSettings({ editor: { autosave_seconds: parseInt(e.target.value, 10) } });
  $("set-ppi").onchange = (e) =>
    patchSettings({ preview: { ppi: parseInt(e.target.value, 10) } });
  $("set-auto-refresh").onchange = (e) =>
    patchSettings({ preview: { auto_refresh: e.target.checked } });

  $("btn-pick-fonts").onclick = async () => {
    const res = await apiCall("pick_folder");
    if (res && res.ok && res.dir) await patchSettings({ fonts: { dir: res.dir } });
  };
  $("btn-clear-fonts").onclick = () => patchSettings({ fonts: { dir: "" } });

  // 翻译服务 / 术语表
  $("set-provider").onchange = applyProviderPreset;
  $("btn-add-endpoint").onclick = saveEndpoint;
  $("btn-open-cred").onclick = async () => {
    const res = await apiCall("open_credentials_folder");
    if (res && res.ok) setStatus("已定位凭据文件", "ok");
  };
  $("btn-save-terms").onclick = saveTerms;
  $("btn-reload-terms").onclick = loadTerms;

  $("btn-open-config").onclick = async () => {
    const res = await apiCall("open_settings_folder");
    if (res && res.ok) setStatus("已定位配置文件", "ok");
    else if (res) setStatus("打开失败", "err");
  };
  $("btn-reset-config").onclick = async () => {
    if (!confirm("确定恢复默认设置？主题、字号、预览、字体、自动保存都会回到初始值。")) return;
    const res = await apiCall("reset_settings");
    if (res && res.ok) {
      SETTINGS = res.settings;
      applyTheme(SETTINGS.theme);
      fillSettingsForm();
      scheduleAutosave();
      setStatus("已恢复默认设置", "ok");
    }
  };
}

/* ============================ 自动保存 ============================ */

function scheduleAutosave() {
  clearTimeout(autosaveTimer);
  const sec = SETTINGS ? SETTINGS.editor.autosave_seconds : 0;
  if (!sec) return;   // 0 = 关闭
  autosaveTimer = setTimeout(async () => {
    if (dirty && currentJournal) {
      const res = await apiCall("save_paper", $("editor").value);
      if (res && res.ok) { setDirty(false); setStatus("已自动保存", "ok"); }
    }
    scheduleAutosave();   // 链式续期，这样改间隔能立刻生效
  }, sec * 1000);
}

/* ============================ 期刊 ============================ */

/* ============================ 期刊：可搜索下拉 ============================
   为什么从「一排按钮」改成「可搜索下拉」（README 第 1 节已确认）：
   期刊从 2 个扩到多本之后，按钮排会挤爆工具栏；且需要按刊名/级别搜索。
   搜索同时匹配：显示名、说明、级别标签、别名（简称/拼音等）。 */

let JOURNALS = [];
let LEVELS = [];

async function initJournals() {
  const res = await apiCall("get_journals");
  JOURNALS = (res && res.journals) || [];
  LEVELS = (res && res.levels) || [];
  if (res && res.default) currentJournal = res.default;

  // 级别筛选下拉
  const lv = $("set-journal-level");
  if (lv && !lv.options.length) {
    const all = document.createElement("option");
    all.value = ""; all.textContent = "全部级别";
    lv.appendChild(all);
    LEVELS.forEach((L) => {
      const o = document.createElement("option");
      o.value = L; o.textContent = L;
      lv.appendChild(o);
    });
  }
  refreshJournalList();
  syncJournalLabel();
  syncTargetLangFromJournal();
}

/** 按 (搜索词, 级别) 过滤期刊。 */
function filteredJournals() {
  const q = ($("journal-search").value || "").trim().toLowerCase();
  const lv = $("set-journal-level").value;
  return JOURNALS.filter((j) => {
    if (lv && !(j.levels || []).includes(lv)) return false;
    if (!q) return true;
    // 搜索面：显示名 / 说明 / 级别 / 别名（中英简称、拼音都可命中）
    const hay = [j.label, j.desc, (j.levels || []).join(" "), j.alias, j.id]
      .join(" ").toLowerCase();
    return hay.includes(q);
  });
}

function refreshJournalList() {
  const box = $("journal-list");
  if (!box) return;
  const items = filteredJournals();
  box.innerHTML = "";
  if (!items.length) {
    box.innerHTML = '<div class="journal-empty">没有匹配的期刊</div>';
    return;
  }
  items.forEach((j) => {
    const d = document.createElement("div");
    d.className = "journal-item" + (j.id === currentJournal ? " active" : "");
    d.dataset.id = j.id;
    // 诚实标注：未与官方模板核对的刊，明确标出来，不假装精确
    const badges = (j.levels || []).map(
      (L) => '<span class="lv">' + esc(L) + "</span>").join("");
    const flag = j.verified ? "" :
      '<span class="lv warn" title="版式按母版/公开规范派生，未与官方模板逐像素核对">未核对版式</span>';
    const customFlag = j.custom ?
      '<span class="lv custom" title="导入投稿要求自动生成的模板">自定义</span>' : "";
    d.innerHTML = '<div class="ji-head"><span class="ji-name">' + esc(j.label) +
      "</span>" + badges + flag + customFlag + "</div>" +
      '<div class="ji-desc">' + esc(j.desc || "") + "</div>";
    d.onclick = () => { selectJournal(j.id); closeJournalMenu(); };
    box.appendChild(d);
  });
}

function openJournalMenu() {
  $("journal-menu").classList.remove("hidden");
  $("journal-search").focus();
  refreshJournalList();
}
function closeJournalMenu() { $("journal-menu").classList.add("hidden"); }
function toggleJournalMenu() {
  const m = $("journal-menu");
  if (m.classList.contains("hidden")) openJournalMenu(); else closeJournalMenu();
}

function syncJournalLabel() {
  const j = JOURNALS.find((x) => x.id === currentJournal);
  const lab = $("journal-current");
  if (lab) lab.textContent = j ? j.label : currentJournal;
}

function selectJournal(id) {
  currentJournal = id;
  syncJournalLabel();
  refreshJournalList();
  // 默认翻译方向按期刊反推（决策 7）
  syncTargetLangFromJournal();
  doBuild();
}

/* ==================== 自定义期刊（导入投稿要求） ====================
   用户把想投的期刊《投稿须知》粘贴进来或从文件导入 → 后端规则识别
   排版参数（纸张/栏数/字号/行距/字体/参考文献样式…）→ 参数可编辑 →
   以自定义名字保存为可复用模板，出现在顶部期刊下拉里。 */

let CUSTOM_SPEC = null;    // 后端参数规格（表单渲染依据）
let CUSTOM_STYLE = null;   // 当前识别/编辑中的参数值

async function openCustomJournal() {
  $("custom-overlay").classList.remove("hidden");
  await renderCustomList();
}

function closeCustomJournal() {
  $("custom-overlay").classList.add("hidden");
}

function renderCustomHits(hits) {
  const box = $("custom-hits");
  box.innerHTML = "";
  if (!hits || !hits.length) return;
  const d = document.createElement("div");
  d.className = "hits-box";
  d.innerHTML = "<b>识别到：</b>" + hits.map(esc).join("；");
  box.appendChild(d);
}

/** 参数表单：按后端 PARAM_SPEC 渲染，识别不到的项回显默认值供修改。 */
function renderParamForm(spec, style) {
  const box = $("custom-params");
  box.innerHTML = "";
  if (!spec) return;
  const order = ["base", "paper", "margin_cm", "columns", "body_size",
    "leading", "title_size", "caption_size", "bib_style", "bib_title",
    "figure_word", "table_word", "heading_numbering", "abstract_word",
    "keywords_word", "body_font", "latin_font", "heading_font"];
  order.forEach((k) => {
    const s = spec[k];
    if (!s) return;
    const row = document.createElement("div");
    row.className = "row";
    const lab = document.createElement("label");
    lab.textContent = s.label;
    lab.htmlFor = "cp-" + k;
    let input;
    if (s.type === "select") {
      input = document.createElement("select");
      input.id = "cp-" + k;
      (s.options || []).forEach((o) => {
        const opt = document.createElement("option");
        opt.value = o;
        opt.textContent = (s.option_labels && s.option_labels[o]) || o;
        input.appendChild(opt);
      });
      input.value = String(style[k] !== undefined && style[k] !== null
        ? style[k] : s.default);
    } else {
      input = document.createElement("input");
      input.id = "cp-" + k;
      if (s.type === "number") {
        input.type = "number"; input.step = "any";
        input.value = style[k] !== undefined ? style[k] : s.default;
      } else {
        input.type = "text";
        input.value = style[k] || "";
      }
    }
    input.dataset.key = k;
    row.appendChild(lab);
    row.appendChild(input);
    box.appendChild(row);
  });
}

/** 把表单当前值收回 CUSTOM_STYLE（保存前调用）。 */
function collectCustomParams() {
  if (!CUSTOM_SPEC || !CUSTOM_STYLE) return;
  const box = $("custom-params");
  box.querySelectorAll("input, select").forEach((el) => {
    const k = el.dataset.key;
    if (!k || !CUSTOM_SPEC[k]) return;
    const s = CUSTOM_SPEC[k];
    const raw = el.value;
    CUSTOM_STYLE[k] = s.type === "number"
      ? (isNaN(parseFloat(raw)) ? s.default : parseFloat(raw)) : raw;
  });
}

async function analyzeGuidelines() {
  const text = $("custom-source").value;
  if (!(text || "").trim()) {
    setStatus("请先粘贴投稿要求或从文件导入", "warn");
    return;
  }
  const res = await apiCall("analyze_guidelines", text);
  if (!res || !res.ok) {
    setStatus("识别失败：" + ((res && res.error) || ""), "err");
    return;
  }
  CUSTOM_SPEC = res.spec || {};
  CUSTOM_STYLE = res.style || {};
  renderParamForm(CUSTOM_SPEC, CUSTOM_STYLE);
  renderCustomHits(res.hits || []);
  setStatus("已识别排版要求，请确认下方参数后保存", "ok");
}

async function importGuidelinesFile() {
  const res = await apiCall("import_guidelines_file");
  if (!res || !res.ok) {
    setStatus((res && res.error) || "导入失败", "err");
    return;
  }
  $("custom-source").value = res.text;
  if (!($("custom-name").value || "").trim() && res.source_name) {
    $("custom-name").value = res.source_name.replace(/\.[^.]+$/, "");
  }
  setStatus("已读取投稿要求（" + res.source_name + "），可点「自动识别」", "ok");
}

async function saveCustomJournal() {
  const name = ($("custom-name").value || "").trim();
  if (!name) { setStatus("请先填写期刊名称", "warn"); return; }
  if (!CUSTOM_STYLE) {
    setStatus("请先粘贴投稿要求并点「自动识别」", "warn");
    return;
  }
  collectCustomParams();
  const res = await apiCall("save_custom_journal", name, CUSTOM_STYLE,
                            $("custom-source").value);
  if (!res || !res.ok) {
    setStatus("保存失败：" + ((res && res.error) || ""), "err");
    return;
  }
  await initJournals();          // 重新拉期刊列表（含新自定义刊）
  closeCustomJournal();
  selectJournal(res.id);          // 立即应用到当前项目并排版
  setStatus("已保存自定义期刊「" + name + "」并开始排版", "ok");
}

async function renderCustomList() {
  const box = $("custom-list");
  if (!box) return;
  const res = await apiCall("get_journals");
  const customs = ((res && res.journals) || []).filter((j) => j.custom);
  box.innerHTML = "";
  if (!customs.length) {
    box.innerHTML = '<p class="sec-hint">还没有自定义期刊。导入一份《投稿须知》即可生成。</p>';
    return;
  }
  customs.forEach((j) => {
    const d = document.createElement("div");
    d.className = "custom-item";
    d.innerHTML = '<span class="ci-name">' + esc(j.label) + "</span>" +
                  '<span class="ci-meta">' + esc(j.desc || "") + "</span>";
    const use = document.createElement("button");
    use.className = "ghost";
    use.textContent = "使用";
    use.onclick = () => { closeCustomJournal(); selectJournal(j.id); };
    const del = document.createElement("button");
    del.className = "ghost danger";
    del.textContent = "删除";
    del.onclick = async () => {
      if (!confirm("删除自定义期刊「" + j.label + "」？模板文件将从本机移除。")) return;
      const r2 = await apiCall("delete_custom_journal", j.id);
      if (r2 && r2.ok) {
        await initJournals();
        await renderCustomList();
        setStatus("已删除自定义期刊", "ok");
      } else {
        setStatus("删除失败：" + ((r2 && r2.error) || ""), "err");
      }
    };
    d.appendChild(use);
    d.appendChild(del);
    box.appendChild(d);
  });
}

/* ============================ 稿源 ============================ */

/** 统一改 dirty 的地方：顺手更新保存按钮上的未保存圆点。 */
function setDirty(v) {
  dirty = v;
  const b = $("btn-save");
  if (b) b.classList.toggle("dirty", v);
}

/** 手动保存（保存按钮 / Ctrl+S 都走这里）。 */
async function saveNow(quiet) {
  if (!currentJournal) { setStatus("请先新建或打开项目", "warn"); return; }
  const res = await apiCall("save_paper", $("editor").value);
  if (res && res.ok) {
    setDirty(false);
    if (!quiet) setStatus("已保存", "ok");
  } else {
    setStatus("保存失败", "err");
  }
}

async function loadPaper() {
  const res = await apiCall("load_paper");
  if (res && res.ok) {
    $("editor").value = res.md;
    setDirty(false);
    setStatus("项目已加载", "ok");
  } else if (res && res.error) {
    setStatus(res.error, "warn");
  }
}

async function doBuild() {
  if (busy) return;
  busy = true;
  setStatus("排版中…");
  $("btn-refresh").disabled = true;
  try {
    const res = await apiCall("build", $("editor").value, currentJournal);
    if (!res) return;
    if (!res.ok) {
      if (res.error_kind === "front_matter") {
        // 头部格式错误：这是用户输入问题，给可操作的提示而不是堆栈
        setStatus("论文头部格式有误" + (res.line ? "（第 " + res.line + " 行）" : ""), "err");
      } else {
        setStatus("排版失败", "err");
      }
      renderError(res.error, res.error_kind);
      return;
    }
    renderPages(res);
    setStatus(`排版完成 · 共 ${res.count} 页`, "ok");
  } finally {
    busy = false;
    $("btn-refresh").disabled = false;
  }
}

/** 「改完自动刷新预览」：停止输入一段时间后才重编译，避免打字时反复渲染。 */
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  if (!SETTINGS || !SETTINGS.preview.auto_refresh) return;
  if (!currentJournal) return;
  refreshTimer = setTimeout(() => doBuild(), 1500);
}

function renderPages(res) {
  // 兼容两种形态：SVG（可选中文字）与 PNG（降级位图）
  const box = $("preview");
  box.innerHTML = "";
  const pages = res.pages || [];
  $("preview-info").textContent = `共 ${pages.length} 页`;

  if (res.svg) {
    $("preview-mode").textContent = "· 文字可选中（可选中后翻译）";
    pages.forEach((p) => {
      const wrap = document.createElement("div");
      wrap.className = "page-svg";
      wrap.dataset.page = p.page;
      // 必须内联进 DOM：<img src="x.svg"> 里的文字选不中
      wrap.innerHTML = p.svg;
      box.appendChild(wrap);
    });
    if (res.font_gaps && res.font_gaps.length) {
      setStatus("预览已就绪（部分字形缺失：" + res.font_gaps.join(", ") + "）", "warn");
    }
  } else {
    $("preview-mode").textContent = res.note ? "· PNG 位图（文字不可选中）" : "";
    pages.forEach((src, i) => {
      const wrap = document.createElement("div");
      wrap.className = "page";
      const tag = document.createElement("div");
      tag.className = "page-tag";
      tag.textContent = `第 ${i + 1} 页`;
      const img = document.createElement("img");
      img.src = src;
      wrap.appendChild(tag);
      wrap.appendChild(img);
      box.appendChild(wrap);
    });
    if (res.note) setStatus(res.note, "warn");
  }
}

function renderError(msg, kind) {
  const box = $("preview");
  box.innerHTML = "";
  $("preview-info").textContent = "";

  if (kind === "front_matter") {
    // 头部格式错误：显示为「可读提示」而不是堆栈。
    // 这类错误有明确的行号和改法，堆栈反而把有用的信息淹没。
    const d = document.createElement("div");
    d.className = "error-box friendly";
    const lines = (msg || "").split("\n");
    d.innerHTML = "<div class=\"err-head\">✋ 论文头部（--- --- 之间）格式有误</div>" +
      "<pre class=\"err-body\">" + esc(lines.join("\n")) + "</pre>";
    box.appendChild(d);
    return;
  }

  // 其他错误（typst / pandoc 报错）仍显示末尾若干行，便于定位
  const pre = document.createElement("pre");
  pre.className = "error-box";
  pre.textContent = (msg || "").split("\n").slice(-25).join("\n");
  box.appendChild(pre);
}

async function doExport(kind) {
  if (!currentJournal) { setStatus("请先新建或打开项目", "warn"); return; }
  // 导出读的是磁盘上的 paper.md，而编辑器里的改动可能还没落盘。
  // 不先保存的话，用户改完标题直接点导出，导出的仍是**旧标题**
  // （预览走 doBuild 会先 save_paper，于是出现「预览是新的、导出是旧的」）。
  if (dirty) {
    const saved = await saveNow(true);
    if (!saved || !saved.ok) { setStatus("保存后再导出失败，已取消导出", "err"); return; }
  }
  setStatus(`导出 ${kind.toUpperCase()} 中…`);
  const res = await apiCall("export", kind, currentJournal);
  if (!res) return;
  if (res.ok) setStatus(`已导出：${res.path}`, "ok");
  else setStatus("导出失败", "err");
}

/* ============================ 事件绑定 ============================ */

function bind() {
  $("btn-new").onclick = async () => {
    const res = await apiCall("new_project");
    if (res && res.ok) { await loadPaper(); doBuild(); }
    else if (res) setStatus(res.error, "warn");
  };
  $("btn-open").onclick = async () => {
    const res = await apiCall("open_project");
    if (res && res.ok) { await loadPaper(); doBuild(); }
    else if (res) setStatus(res.error, "warn");
  };
  $("btn-import").onclick = async () => {
    const res = await apiCall("import_file");
    if (res && res.ok) { $("editor").value = res.md; setDirty(false); setStatus("导入成功", "ok"); doBuild(); }
    else if (res) setStatus(res.error, "warn");
  };
  $("btn-save").onclick = () => saveNow();
  $("btn-refresh").onclick = doBuild;
  $("btn-translate").onclick = doTranslate;
  $("btn-translate-sel").onclick = doTranslateSelection;
  $("btn-translate-cancel").onclick = doCancelTranslate;
  $("btn-compare").onclick = () => showCompare(null);

  // 期刊可搜索下拉
  $("btn-journal").onclick = (e) => { e.stopPropagation(); toggleJournalMenu(); };
  $("journal-search").oninput = refreshJournalList;
  $("set-journal-level").onchange = refreshJournalList;
  $("journal-menu").onclick = (e) => e.stopPropagation();
  document.addEventListener("click", () => closeJournalMenu());

  // 自定义期刊（导入投稿要求 → 识别 → 保存复用）
  $("btn-custom-journal").onclick = openCustomJournal;
  $("btn-custom-close").onclick = closeCustomJournal;
  $("custom-overlay").onclick = (e) => {
    if (e.target === $("custom-overlay")) closeCustomJournal();
  };
  $("btn-guidelines-file").onclick = importGuidelinesFile;
  $("btn-analyze").onclick = analyzeGuidelines;
  $("btn-custom-save").onclick = saveCustomJournal;
  $("journal-search").addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeJournalMenu();
    if (e.key === "Enter") {   // 回车选中第一条匹配项，键盘也能用
      const first = $("journal-list").querySelector(".journal-item");
      if (first) { selectJournal(first.dataset.id); closeJournalMenu(); }
    }
  });
  $("set-target-lang").onchange = () => {
    $("set-target-lang").dataset.touched = "1";
    loadTerms();
  };
  $("btn-pdf").onclick = () => doExport("pdf");
  $("btn-docx").onclick = () => doExport("docx");
  $("btn-latex").onclick = () => doExport("latex");

  $("editor").addEventListener("input", () => {
    setDirty(true);
    scheduleRefresh();
  });

  // Ctrl+S 保存 / Ctrl+Enter 排版 / Esc 关闭设置
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeSettings(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveNow();
    }
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      doBuild();
    }
  });
}

window.addEventListener("pywebviewready", async () => {
  await loadSettings();
  bindSettings();
  await initJournals();
  bind();
  await loadCredentials();
  await loadTerms();
  await refreshTranslationList();
  syncTargetLangFromJournal();
  await loadPaper();
});

/* ============================ AI 翻译 ============================ */

let translating = false;
let tCancel = false;
// 最近一次全文翻译的目标语言：重试失败段 / 导出译文都以它为准
let lastTargetLang = null;

/** 目标语言默认值：按当前期刊反推（决策 7，不做自动检测）。 */
function defaultTargetLang(journal) {
  // 自定义期刊按其基础母版反推：中文母版 -> 译成中文，IEEE 母版 -> 译成英文
  const j = JOURNALS.find((x) => x.id === journal);
  if (j && j.base === "cn-core") return "zh";
  return journal === "cn-core" ? "zh" : "en";
}

function syncTargetLangFromJournal() {
  const sel = $("set-target-lang");
  if (sel && !sel.dataset.touched) sel.value = defaultTargetLang(currentJournal);
}

function showTranslateBar(show) {
  let bar = $("translate-bar");
  if (!show) { if (bar) bar.remove(); return; }
  if (bar) return;
  bar = document.createElement("div");
  bar.id = "translate-bar";
  bar.className = "translate-bar";
  bar.innerHTML = '<span class="t-text">翻译中…</span>' +
                  '<span class="t-progress"><i></i></span>';
  const box = $("preview");
  box.parentElement.insertBefore(bar, box);
}

function setTranslateProgress(done, total, text) {
  const bar = $("translate-bar");
  if (!bar) return;
  const pct = total ? Math.round((done / total) * 100) : 0;
  bar.querySelector(".t-progress > i").style.width = pct + "%";
  bar.querySelector(".t-text").textContent =
    (text || "翻译中…") + " " + done + "/" + total + "（" + pct + "%）";
}

/** 展示翻译报告：失败段、术语未遵守 —— 绝不静默。 */
function renderTranslateReport(rep) {
  const box = $("preview");
  const old = $("translate-report");
  if (old) old.remove();
  if (!rep) return;
  const div = document.createElement("div");
  div.id = "translate-report";
  div.className = "translate-report" + (rep.failed ? " warn" : "");
  let html = "";
  html += "<div>共 " + rep.total + " 段：成功 <strong>" + rep.ok +
          "</strong>，失败 <strong>" + rep.failed +
          "</strong>，取消 " + (rep.skipped || 0) +
          "，tokens " + (rep.tokens || 0) + "</div>";
  if (rep.failed) {
    html += '<div class="t-fail">⚠ 有 ' + rep.failed +
            ' 段未译出，这些位置<strong>保留原文</strong>（未拼接残缺译文）。' +
            '可在设置里检查 Key / 网络后<strong>只重试失败段</strong>' +
            '（已成功段不重复计费）。</div>';
    html += "<div><code>" + esc((rep.failed_slots || []).slice(0, 8).join(", ")) +
            "</code></div>";
    html += '<button class="ghost" id="btn-retry-failed">🔁 仅重试失败的 ' +
            rep.failed + " 段</button>";
  }
  if (rep.terms_unmatched && rep.terms_unmatched.length) {
    html += '<div class="t-fail">术语未遵守：<code>' +
            esc(rep.terms_unmatched.join("、")) + "</code></div>";
  }
  if (rep.path) {
    html += "<div>已写入 <code>" + esc(rep.path) + "</code>（可直接换刊排版/导出）</div>";
    html += '<span class="t-export">' +
            '<button class="ghost" id="btn-tr-pdf">导出译文 PDF</button>' +
            '<button class="ghost" id="btn-tr-docx">导出译文 Word</button>' +
            "</span>";
  }
  div.innerHTML = html;
  // 动态按钮用 querySelector 绑定（不在静态 HTML 里，见 verify_ui 契约）
  const rb = div.querySelector("#btn-retry-failed");
  if (rb) rb.onclick = doRetryTranslate;
  const bp = div.querySelector("#btn-tr-pdf");
  if (bp) bp.onclick = () => doExportTranslation("pdf");
  const bd = div.querySelector("#btn-tr-docx");
  if (bd) bd.onclick = () => doExportTranslation("docx");
  box.parentElement.insertBefore(div, box);
}

async function doTranslate() {
  if (translating) return;
  if (!currentJournal) { setStatus("请先新建或打开项目", "warn"); return; }
  const sel = $("set-target-lang");
  const target = sel ? sel.value : "en";
  const src = target === "en" ? "zh" : "en";

  translating = true;
  tCancel = false;
  $("btn-translate").disabled = true;
  $("btn-translate-sel").disabled = true;
  $("btn-translate-cancel").classList.remove("hidden");
  showTranslateBar(true);
  setTranslateProgress(0, 1, "准备中…");
  setStatus("翻译中…");

  try {
    const res = await apiCall("translate", $("editor").value,
                              target, src, "full", currentJournal);
    if (!res) return;
    if (!res.ok) {
      setStatus("翻译失败", "err");
      renderError(res.error);
      return;
    }
    const rep = res.report || {};
    lastTargetLang = target;
    setTranslateProgress(rep.total, rep.total, "翻译完成");
    // ⚠️ 关键：**不**把译文写进编辑器。
    //    之前那样做会让用户「再也看不见原文」，更糟的是编辑器里一旦
    //    带上译文，用户随手保存/自动保存就会把 paper.md 覆盖成译文。
    //    现在译文只落在 paper.<lang>.md，阅读走独立的对照视图。
    renderTranslateReport(rep);
    showCompare(target);          // 自动打开中外对照
    setStatus("翻译完成 · 成功 " + rep.ok + " / " + rep.total + " 段" +
              "（原文仍在左侧编辑器，未改动）" +
              (rep.failed ? "，其中 " + rep.failed + " 段失败" : ""),
              rep.failed ? "warn" : "ok");
  } finally {
    translating = false;
    tCancel = false;
    $("btn-translate").disabled = false;
    $("btn-translate-sel").disabled = false;
    $("btn-translate-cancel").classList.add("hidden");
    showTranslateBar(false);
  }
}

/** 选中翻译：从**可选中文字的 SVG 预览**里取选区文字。 */
async function doTranslateSelection() {
  const sel = window.getSelection();
  const text = sel ? String(sel).trim() : "";
  if (!text) {
    setStatus("请先在右侧预览里选中一段文字（需已启用可选中文字预览）", "warn");
    return;
  }
  const target = $("set-target-lang").value;
  const src = target === "en" ? "zh" : "en";
  setStatus("翻译选中段落…");
  const res = await apiCall("translate_text", text, target, src);
  if (!res) return;
  if (!res.ok) { setStatus("翻译失败：" + (res.error || ""), "err"); return; }
  // 用译文替换编辑器里的同名文本
  const ed = $("editor");
  if (ed.value.includes(text)) {
    ed.value = ed.value.replace(text, res.text);
    setDirty(true);
    setStatus("已替换选中段落", "ok");
  } else {
    setStatus("选中文字在编辑器中未找到，译文已复制到剪贴板建议", "warn");
  }
  if (res.text) {
    // 便于用户手动粘贴
    try { await navigator.clipboard.writeText(res.text); } catch (e) {}
  }
}

async function doCancelTranslate() {
  const res = await apiCall("cancel_translate");
  if (res && res.ok) { tCancel = true; setStatus("已请求取消（已翻部分保留）", "warn"); }
  else setStatus("当前没有进行中的翻译", "warn");
}

/** 只重译上次失败的段（决策 11）：成功段逐字节保留，不重复计费。 */
async function doRetryTranslate() {
  if (translating) return;
  translating = true;
  tCancel = false;
  $("btn-translate").disabled = true;
  $("btn-translate-sel").disabled = true;
  $("btn-translate-cancel").classList.remove("hidden");
  showTranslateBar(true);
  setTranslateProgress(0, 1, "重试失败段…");
  setStatus("重试失败段…");
  try {
    const res = await apiCall("retry_translate");
    if (!res) return;
    if (!res.ok) {
      setStatus("重试失败：" + (res.error || ""), "err");
      renderError(res.error || "");
      return;
    }
    const rep = res.report || {};
    setTranslateProgress(rep.total, rep.total, "重试完成");
    renderTranslateReport(rep);
    if (lastTargetLang) showCompare(lastTargetLang);
    setStatus(rep.failed
      ? "重试后仍有 " + rep.failed + " 段失败（可再次重试）"
      : "重试成功：全部 " + rep.total + " 段已译出",
      rep.failed ? "warn" : "ok");
  } finally {
    translating = false;
    tCancel = false;
    $("btn-translate").disabled = false;
    $("btn-translate-sel").disabled = false;
    $("btn-translate-cancel").classList.add("hidden");
    showTranslateBar(false);
  }
}

/** 导出译文（决策 10：同一期刊样式渲染 PDF/Word）。 */
async function doExportTranslation(kind) {
  if (!currentJournal) { setStatus("请先新建或打开项目", "warn"); return; }
  const lang = lastTargetLang;
  if (!lang) { setStatus("请先翻译一次", "warn"); return; }
  setStatus("导出译文 " + kind.toUpperCase() + " 中…");
  const res = await apiCall("export_translation", kind, lang, currentJournal);
  if (!res) return;
  if (res.ok) setStatus("已导出译文：" + res.path, "ok");
  else {
    setStatus("导出译文失败", "err");
    renderError(res.error || "");
  }
}

/* ==================== 设置面板：凭据 / 术语表 ==================== */

let CRED = null;

async function loadCredentials() {
  const res = await apiCall("get_credentials");
  if (!res || !res.ok) return;
  CRED = res.credentials;
  const ps = $("set-provider");
  if (ps && !ps.options.length) {
    Object.keys(CRED.providers).forEach((k) => {
      const o = document.createElement("option");
      o.value = k;
      o.textContent = CRED.providers[k].label;
      ps.appendChild(o);
    });
  }
  if (ps) ps.value = CRED.active_provider || "deepseek";
  applyProviderPreset();
  if ($("set-workers") && CRED.translate) {
    $("set-workers").value = CRED.translate.max_workers;
    $("set-retries").value = CRED.translate.retries;
  }
  const cp = $("cred-path");
  if (cp) cp.textContent = "凭据文件：" + CRED.path;
  renderEndpointList();
}

function applyProviderPreset() {
  const p = $("set-provider").value;
  const info = CRED && CRED.providers ? CRED.providers[p] : null;
  if (!info) return;
  if (info.base_url) $("set-base-url").value = info.base_url;
  if (info.model) $("set-model").value = info.model;
  const note = $("provider-note");
  if (note) note.textContent = info.note || "";
}

function renderEndpointList() {
  const box = $("endpoint-list");
  if (!box || !CRED) return;
  box.innerHTML = "";
  (CRED.endpoints || []).forEach((e) => {
    const d = document.createElement("div");
    d.className = "ep";
    d.innerHTML = '<span class="ep-name">' + esc(e.label) +
                  " · " + esc(e.model) + '<br><span class="ep-key">' +
                  esc(e.base_url) + " · " + esc(e.key_masked || "（未填 Key）") +
                  "</span></span>";
    const del = document.createElement("button");
    del.className = "ghost";
    del.textContent = "删除";
    del.onclick = () => removeEndpoint(e.base_url, e.model);
    d.appendChild(del);
    box.appendChild(d);
  });
  if (!(CRED.endpoints || []).length) {
    box.innerHTML = '<p class="sec-hint">尚未配置服务。选好预设、粘贴 Key，点「添加 / 更新此条」。</p>';
  }
}

async function saveEndpoint() {
  const base = $("set-base-url").value.trim();
  const model = $("set-model").value.trim();
  const key = $("set-api-key").value.trim();
  if (!base || !model) { setStatus("请填写 Base URL 与模型名", "warn"); return; }
  // 保留其余条目；同 base+model 的视为更新
  const eps = (CRED.endpoints || []).map((e) => ({
    base_url: e.base_url, model: e.model, label: e.label,
    api_key: "", timeout: e.timeout,
  })).filter((e) => !(e.base_url === base && e.model === model));
  eps.push({ base_url: base, model: model, label: model, api_key: key,
             timeout: 120 });
  const res = await apiCall("save_credentials", {
    endpoints: eps,
    active_provider: $("set-provider").value,
    translate: {
      max_workers: parseInt($("set-workers").value, 10) || 4,
      retries: parseInt($("set-retries").value, 10) || 2,
    },
  });
  if (res && res.ok) {
    CRED = res.credentials;
    $("set-api-key").value = "";
    renderEndpointList();
    setStatus(key ? "已保存 API 配置" : "已保存（Key 沿用原值）", "ok");
  } else if (res) setStatus("保存失败：" + (res.error || ""), "err");
}

async function removeEndpoint(base, model) {
  if (!confirm("删除该服务配置？")) return;
  const eps = (CRED.endpoints || []).filter(
    (e) => !(e.base_url === base && e.model === model)
  ).map((e) => ({
    base_url: e.base_url, model: e.model, label: e.label,
    api_key: "", timeout: e.timeout,
  }));
  const res = await apiCall("save_credentials", { endpoints: eps });
  if (res && res.ok) { CRED = res.credentials; renderEndpointList(); setStatus("已删除", "ok"); }
}

async function loadTerms() {
  const src = $("set-target-lang").value === "en" ? "zh" : "en";
  const tgt = $("set-target-lang").value;
  const res = await apiCall("get_terms", src, tgt);
  if (!res || !res.ok) return;
  const lines = (res.terms || []).map(
    (t) => t.source + "\t" + t.target + "\t" + (t.note || "")
  );
  $("set-terms").value = lines.join("\n");
  const p = $("terms-path");
  if (p) p.textContent = "工程级：" + res.project_path + "（全局：" + res.global_path + "）";
}

async function saveTerms() {
  const src = $("set-target-lang").value === "en" ? "zh" : "en";
  const tgt = $("set-target-lang").value;
  const res = await apiCall("save_terms", $("set-terms").value, src, tgt);
  if (res && res.ok) setStatus("术语表已保存（" + res.count + " 条）", "ok");
  else if (res) setStatus("术语表保存失败：" + (res.error || ""), "err");
}

/* ==================== 原文 / 译文 对照视图 ====================
   设计取舍：对照**独立于编辑器**，而不是把译文塞进编辑器。
   这样：
     1. 原文永远看得见（编辑器里始终是 paper.md 的内容）；
     2. 随手保存/自动保存**不可能**覆盖 paper.md；
     3. 三种模式可切换（决策 9：交错 / 分栏 / 悬浮）。
   ⚠️ 本项目历史上踩过「把译文写进编辑器导致原稿被覆盖」的坑。 */

let COMPARE = null;         // 当前对照数据
let COMPARE_MODE = "interleave";   // interleave | columns | hover

async function refreshTranslationList() {
  const res = await apiCall("list_translations");
  const box = $("translation-list");
  if (!box) return null;
  if (!res || !res.ok) { box.innerHTML = ""; return null; }
  const items = res.items || [];
  box.innerHTML = "";
  if (!items.length) {
    box.innerHTML = '<p class="sec-hint">还没有译文。点顶部「全文翻译」生成。</p>';
    return res;
  }
  items.forEach((it, i) => {
    const b = document.createElement("button");
    b.className = "ghost" + (i === 0 ? " active" : "");
    b.textContent = "paper." + it.lang + ".md";
    b.title = "点击查看与原文的对照";
    b.onclick = () => showCompare(it.lang);
    box.appendChild(b);
  });
  const bk = document.createElement("button");
  bk.className = "ghost";
  bk.textContent = "还原原稿备份";
  bk.title = "把最近一次翻译前的 paper.md 备份还原回来";
  bk.onclick = restoreBackup;
  box.appendChild(bk);
  return res;
}

async function restoreBackup() {
  if (!confirm("把最近一次翻译前的 paper.md 备份还原回来？当前 paper.md 会被覆盖。")) return;
  const res = await apiCall("restore_backup");
  if (res && res.ok) {
    await loadPaper();
    setStatus("已还原备份：" + res.restored, "ok");
  } else { setStatus("还原失败：" + ((res && res.error) || ""), "warn"); }
}

async function showCompare(lang) {
  if (!lang) {
    const res = await refreshTranslationList();
    lang = res && res.items && res.items[0] ? res.items[0].lang : null;
    if (!lang) { setStatus("还没有译文可对照", "warn"); return; }
  }
  const res = await apiCall("get_compare", lang);
  if (!res || !res.ok) {
    setStatus("读取对照失败：" + ((res && res.error) || ""), "warn");
    return;
  }
  COMPARE = res;
  const box = $("preview");
  box.innerHTML = "";
  $("preview-info").textContent = "原文 / 译文对照（" + res.count + " 段）";
  $("preview-mode").textContent = "· 对照模式";

  if (!res.aligned) {
    // 块数不一致必须**明确告知**，绝不悄悄错配
    const warn = document.createElement("div");
    warn.className = "translate-report warn";
    warn.innerHTML = "⚠ 原文与译文的段落数不一致，对照可能错位。" +
                     "建议重新翻译一次。";
    box.appendChild(warn);
  }

  const bar = document.createElement("div");
  bar.className = "compare-bar";
  [["interleave", "段落交错"], ["columns", "左右分栏"], ["hover", "点击对照"]]
    .forEach(([m, label]) => {
      const b = document.createElement("button");
      b.className = "ghost" + (COMPARE_MODE === m ? " active" : "");
      b.textContent = label;
      b.onclick = () => { COMPARE_MODE = m; renderCompare(); };
      bar.appendChild(b);
    });
  const back = document.createElement("button");
  back.className = "ghost";
  back.textContent = "← 回到排版预览";
  back.onclick = () => { doBuild(); };
  bar.appendChild(back);
  box.appendChild(bar);

  const wrap = document.createElement("div");
  wrap.id = "compare-body";
  // 同样避免 "mode-" + x 拼接：写成显式映射
  const modeCls = {
    interleave: "mode-interleave", columns: "mode-columns", hover: "mode-hover",
  }[COMPARE_MODE] || "mode-interleave";
  wrap.className = "compare-body " + modeCls;
  box.appendChild(wrap);
  renderCompare();
}

function renderCompare() {
  const wrap = $("compare-body");
  if (!wrap || !COMPARE) return;
  const modeCls2 = {
    interleave: "mode-interleave", columns: "mode-columns", hover: "mode-hover",
  }[COMPARE_MODE] || "mode-interleave";
  wrap.className = "compare-body " + modeCls2;
  wrap.innerHTML = "";
  (COMPARE.pairs || []).forEach((p) => {
    // 空行不显示，减少视觉噪声
    if (!p.orig.trim() && !p.trans.trim()) return;
    const row = document.createElement("div");
    // 用**完整**类名字面量而非 "kind-" + p.kind 拼接：
    // 拼接会让静态校验（verify_ui.py）看到半截 "kind-" 而误报未定义。
    const kindCls = {
      paragraph: "cmp-paragraph", heading: "cmp-heading", list: "cmp-list",
      figure: "cmp-figure", table: "cmp-table", math: "cmp-math",
      code: "cmp-code", yaml: "cmp-yaml", blank: "cmp-blank", raw: "cmp-raw",
    }[p.kind] || "cmp-raw";
    row.className = "cmp-row " + kindCls + (p.same ? " same" : "");
    if (p.same) {
      // 保护类块（图/表/公式/代码）两边相同：只显示一次，避免误以为被改动
      row.innerHTML = '<div class="cmp-both">' + esc(p.orig) + "</div>";
    } else {
      row.innerHTML =
        '<div class="cmp-orig"><span class="cmp-tag">原</span>' + esc(p.orig) + "</div>" +
        '<div class="cmp-trans"><span class="cmp-tag">译</span>' + esc(p.trans) + "</div>";
    }
    // 「点击对照」模式下点击才展开
    row.onclick = () => row.classList.toggle("open");
    wrap.appendChild(row);
  });
}

function esc(s) {
  return String(s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
