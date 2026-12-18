@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo   论文排版工具  -  一键构建脚本
echo   产物：dist\论文排版\论文排版.exe
echo ============================================================
echo.

if not exist bin         mkdir bin
if not exist fonts       mkdir fonts
if not exist assets\csl  mkdir assets\csl

REM ---------------------------------------------------------------
REM 1) Typst 编译器
REM ---------------------------------------------------------------
if exist bin\typst.exe (
  echo [1/5] Typst 已存在，跳过。
) else (
  echo [1/5] 下载 Typst 编译器 ...
  curl.exe -L --fail -o "_typst.zip" ^
    "https://github.com/typst/typst/releases/latest/download/typst-x86_64-pc-windows-msvc.zip"
  if exist "_typst.zip" (
    powershell -NoProfile -Command "Expand-Archive -Path '_typst.zip' -DestinationPath '_typst_tmp' -Force"
    for /r "_typst_tmp" %%f in (typst.exe) do copy /y "%%f" "bin\typst.exe" >nul
    rmdir /s /q "_typst_tmp" 2>nul
    del "_typst.zip" 2>nul
    echo      完成。
  ) else (
    echo      [错误] Typst 下载失败。请手动下载 typst.exe 放到 bin\ 目录。
  )
)

REM ---------------------------------------------------------------
REM 2) Pandoc
REM ---------------------------------------------------------------
if exist bin\pandoc.exe (
  echo [2/5] Pandoc 已存在，跳过。
) else (
  echo [2/5] 下载 Pandoc ...
  curl.exe -L --fail -o "_pandoc.zip" ^
    "https://github.com/jgm/pandoc/releases/download/3.6.4/pandoc-3.6.4-windows-x86_64.zip"
  if exist "_pandoc.zip" (
    powershell -NoProfile -Command "Expand-Archive -Path '_pandoc.zip' -DestinationPath '_pandoc_tmp' -Force"
    for /r "_pandoc_tmp" %%f in (pandoc.exe) do copy /y "%%f" "bin\pandoc.exe" >nul
    rmdir /s /q "_pandoc_tmp" 2>nul
    del "_pandoc.zip" 2>nul
    echo      完成。
  ) else (
    echo      [错误] Pandoc 下载失败。请手动下载 pandoc.exe 放到 bin\ 目录。
  )
)

REM ---------------------------------------------------------------
REM 3) CSL 参考文献样式（供 Word / LaTeX 兜底导出使用）
REM ---------------------------------------------------------------
REM 注意：上游仓库里 GB/T 7714 的**真实文件名**是
REM   china-national-standard-gb-t-7714-2015-numeric.csl
REM 不存在 gb-7714-2015-numeric.csl / gb-t-7714-2015-numeric.csl，
REM 直接按这两个名字拼 URL 会 404（curl --fail 下不到文件）。
REM 而 src/pipeline/exporter.py 的 _CSL 映射期望 assets\csl\gb-7714-2015-numeric.csl，
REM 所以这里下载后要“另存为”成短名字。
echo [3/5] 检查 CSL 样式 ...
if not exist "assets\csl\ieee.csl" (
  echo      下载 ieee.csl ...
  curl.exe -L --fail -o "assets\csl\ieee.csl" ^
    "https://raw.githubusercontent.com/citation-style-language/styles/master/ieee.csl"
)
if not exist "assets\csl\gb-7714-2015-numeric.csl" (
  echo      下载中文核心 CSL（GB/T 7714 顺序编码制）...
  curl.exe -L --fail -o "assets\csl\gb-7714-2015-numeric.csl" ^
    "https://raw.githubusercontent.com/citation-style-language/styles/master/china-national-standard-gb-t-7714-2015-numeric.csl"
)
set "CSL_OK=1"
if not exist "assets\csl\ieee.csl" set "CSL_OK=0"
if not exist "assets\csl\gb-7714-2015-numeric.csl" set "CSL_OK=0"
if "%CSL_OK%"=="1" (
  echo      两套 CSL 就绪。
) else (
  echo      [警告] CSL 不全，Word / LaTeX 导出的参考文献样式会退化（不影响 PDF）。
)

REM ---------------------------------------------------------------
REM 4) Python 依赖
REM ---------------------------------------------------------------
echo [4/5] 安装 Python 依赖 ...
python -m pip install --upgrade pip >nul 2>&1
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo [错误] 依赖安装失败，请检查 Python 环境。
  pause
  exit /b 1
)

REM ---------------------------------------------------------------
REM 5) 打包 exe
REM ---------------------------------------------------------------
echo [5/5] 打包 exe（PyInstaller）...

REM 先生成图标：托盘图标与 exe 图标共用 assets\app.ico
python tools\make_icon.py
if not exist "assets\app.ico" (
  echo      [警告] 图标生成失败，exe 将使用默认图标，托盘回退为纯色方块。
)

REM PyMuPDF（AGPL-3.0）默认**不**打进 exe —— 它是可选增强依赖。
REM 需要「预览文字可选中」时，先在命令行 set WITH_PYMUPDF=1 再运行本脚本，
REM 脚本会安装 requirements-optional.txt 并把 fitz 打进 exe（请自行承担 AGPL 义务）。
set "PYI_FITZ=--exclude-module fitz"
if /i "%WITH_PYMUPDF%"=="1" (
  echo      [可选] 安装并捆绑 PyMuPDF（AGPL-3.0）...
  python -m pip install -r requirements-optional.txt
  if errorlevel 1 (
    echo [错误] 可选依赖安装失败。
    pause
    exit /b 1
  )
  set "PYI_FITZ=--hidden-import fitz"
)

REM 注意：REM 注释**不能**夹在续行（^）中间 —— cmd 会把 REM 当成命令参数，
REM 导致 PyInstaller 直接失败。所有说明都写在命令之前。
python -m PyInstaller ^
  --noconfirm --clean --windowed ^
  --name "论文排版" ^
  --icon "assets\app.ico" ^
  --add-data "templates;templates" ^
  --add-data "assets;assets" ^
  --add-data "spec;spec" ^
  --add-data "src\ui;ui" ^
  --add-data "bin;bin" ^
  --paths "src" ^
  --hidden-import webview.platforms.edgechromium ^
  --hidden-import pystray._win32 ^
  %PYI_FITZ% ^
  --exclude-module PyQt5 --exclude-module PyQt6 ^
  --exclude-module PySide2 --exclude-module PySide6 ^
  --exclude-module numpy --exclude-module matplotlib ^
  --exclude-module pandas --exclude-module scipy ^
  --exclude-module lxml ^
  --exclude-module jedi --exclude-module IPython --exclude-module pytest ^
  --exclude-module Cython --exclude-module tkinter ^
  src\main.py

REM ⚠️ 这里**故意不再排除 PIL**：pystray 依赖 Pillow，排掉的话托盘会
REM    静默失效（不报错，只是没有托盘图标，点 X 直接退出）。
REM    --hidden-import pystray._win32 是因为 pystray 运行时动态选后端，
REM    PyInstaller 的静态分析可能扫不到。

if errorlevel 1 (
  echo [错误] 打包失败。
  pause
  exit /b 1
)

REM typst / pandoc 已由 --add-data "bin;bin" 打进 _internal\bin，
REM config.find_exe() 经 bundle_root()(_MEIPASS) 即可命中，无需手工拷贝。
REM 排除 PyQt5/numpy/matplotlib 等无关包是必要的，否则发行目录会到 500MB+。

echo.
echo ============================================================
echo   构建完成！
echo   可执行文件： dist\论文排版\论文排版.exe
echo   双击即可运行（首次建议先跑一次“新建项目”）。
echo ============================================================
pause
