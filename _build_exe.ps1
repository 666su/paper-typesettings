# 非交互式打包脚本（等价于 build.bat，但不 pause）
#
# 三个 Windows PowerShell 5.1 的坑，都已在此规避：
#  1) 本文件必须存成 **带 BOM 的 UTF-8**。PS 5.1 会把无 BOM 的 .ps1 按 ANSI/GBK
#     读取，中文被拆坏后会吞掉后续的 ASCII 引号，报出 "Unexpected token ')'"
#     这类假语法错误（行号还会与文件对不上）。
#  2) 用数组传参而不是反引号续行：反引号一旦行尾混入空白就报
#     "Missing expression after unary operator '--'"。
#  3) 不要用 $ErrorActionPreference='Stop'：PyInstaller 会把 INFO 日志写到
#     stderr，PS 5.1 会把它升级成终止性 NativeCommandError 而中途夭折。
#     这里改为显式检查 $LASTEXITCODE。
Set-Location $PSScriptRoot

New-Item -ItemType Directory -Force -Path fonts, bin, "assets\csl" | Out-Null

# 清掉旧产物：PyInstaller 只覆盖同名目录，改过 --name 之后旧目录会残留成孪生 dist。
Remove-Item -Recurse -Force dist, build -ErrorAction SilentlyContinue

foreach ($need in @("bin\typst.exe", "bin\pandoc.exe")) {
  if (-not (Test-Path $need)) {
    throw "缺少 $need，请先运行 _fetch_deps.ps1 或 build.bat 下载依赖"
  }
}

Write-Host "[1/2] 安装依赖 ..."
& python -m pip install --quiet --disable-pip-version-check -r requirements.txt

# 托盘图标与 exe 图标共用 assets\app.ico
& python tools\make_icon.py

# PyMuPDF（AGPL-3.0）默认不打包；需要「预览文字可选中」时先设置
# $env:WITH_PYMUPDF = "1"，脚本会安装 requirements-optional.txt 并捆绑 fitz。
$withFitz = ($env:WITH_PYMUPDF -eq "1")
if ($withFitz) {
  Write-Host "[可选] 安装并捆绑 PyMuPDF（AGPL-3.0）..."
  & python -m pip install --quiet --disable-pip-version-check -r requirements-optional.txt
  if ($LASTEXITCODE -ne 0) { throw "可选依赖安装失败 (exit $LASTEXITCODE)" }
}

Write-Host "[2/2] PyInstaller 打包 ..."

# bin 通过 --add-data 打进 _internal\bin，config.find_exe() 经 bundle_root()
# (_MEIPASS) 即可命中，不必依赖构建后的手工拷贝。
# --exclude-module 排除本机环境里无关的重型包，否则 _internal 会膨胀到 500MB+。
# 注意：**不能**排除 PIL —— pystray 依赖 Pillow，排掉后托盘会静默失效。
$fitzArgs = @("--exclude-module", "fitz")
if ($withFitz) { $fitzArgs = @("--hidden-import", "fitz") }
$pyArgs = @(
  "-m", "PyInstaller",
  "--noconfirm", "--clean", "--windowed", "--log-level", "WARN",
  "--name", "论文排版",
  "--icon", "assets\app.ico",
  "--add-data", "templates;templates",
  "--add-data", "assets;assets",
  "--add-data", "spec;spec",
  "--add-data", "src\ui;ui",
  "--add-data", "bin;bin",
  "--paths", "src",
  "--hidden-import", "webview.platforms.edgechromium",
  "--hidden-import", "pystray._win32",
  "--exclude-module", "PyQt5", "--exclude-module", "PyQt6",
  "--exclude-module", "PySide2", "--exclude-module", "PySide6",
  "--exclude-module", "numpy", "--exclude-module", "matplotlib",
  "--exclude-module", "pandas", "--exclude-module", "scipy",
  "--exclude-module", "lxml",
  "--exclude-module", "jedi", "--exclude-module", "IPython",
  "--exclude-module", "pytest", "--exclude-module", "Cython",
  "--exclude-module", "tkinter"
) + $fitzArgs + @("src\main.py")
& python @pyArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败 (exit $LASTEXITCODE)" }

$dist = Join-Path $PSScriptRoot "dist\论文排版"
Write-Host ""
Write-Host "=== 打包完成 ==="
"exe         : {0}" -f (Test-Path (Join-Path $dist "论文排版.exe"))
"typst       : {0}" -f (Test-Path (Join-Path $dist "_internal\bin\typst.exe"))
"pandoc      : {0}" -f (Test-Path (Join-Path $dist "_internal\bin\pandoc.exe"))
"ui          : {0}" -f (Test-Path (Join-Path $dist "_internal\ui\index.html"))
"templates   : {0}" -f (Test-Path (Join-Path $dist "_internal\templates\ieee-trans.typ"))
"csl(ieee)   : {0}" -f (Test-Path (Join-Path $dist "_internal\assets\csl\ieee.csl"))
"csl(gb7714) : {0}" -f (Test-Path (Join-Path $dist "_internal\assets\csl\gb-7714-2015-numeric.csl"))
"总大小      : {0:N1} MB" -f ((Get-ChildItem $dist -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
"dist 子目录数: {0}（应为 1）" -f ((Get-ChildItem (Join-Path $PSScriptRoot 'dist') -Directory).Count)
