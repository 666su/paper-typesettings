# 非交互式依赖获取脚本（供构建/验证使用；与 build.bat 等价但不暂停）
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot

New-Item -ItemType Directory -Force -Path bin, assets\csl | Out-Null

function Get-File($url, $out) {
  Write-Host "==> 下载 $url"
  & curl.exe -L --fail --retry 3 --connect-timeout 30 -o $out $url
  if (-not (Test-Path $out) -or (Get-Item $out).Length -eq 0) { throw "下载失败: $url" }
  Write-Host ("    完成 {0:N1} MB" -f ((Get-Item $out).Length / 1MB))
}

# ---- Typst ----
if (-not (Test-Path bin\typst.exe)) {
  Get-File 'https://github.com/typst/typst/releases/latest/download/typst-x86_64-pc-windows-msvc.zip' '_typst.zip'
  Expand-Archive -Path _typst.zip -DestinationPath _typst_tmp -Force
  $exe = Get-ChildItem -Recurse -Filter typst.exe _typst_tmp | Select-Object -First 1
  Copy-Item $exe.FullName bin\typst.exe -Force
  Remove-Item -Recurse -Force _typst_tmp, _typst.zip
  Write-Host "    typst.exe 就位"
}

# ---- Pandoc ----
if (-not (Test-Path bin\pandoc.exe)) {
  $rel = Invoke-RestMethod 'https://api.github.com/repos/jgm/pandoc/releases/latest' -Headers @{ 'User-Agent' = 'paper-typesetter-build' }
  $tag = $rel.tag_name
  $ver = $tag.TrimStart('v')
  $url = "https://github.com/jgm/pandoc/releases/download/$tag/pandoc-$ver-windows-x86_64.zip"
  Get-File $url '_pandoc.zip'
  Expand-Archive -Path _pandoc.zip -DestinationPath _pandoc_tmp -Force
  $exe = Get-ChildItem -Recurse -Filter pandoc.exe _pandoc_tmp | Select-Object -First 1
  Copy-Item $exe.FullName bin\pandoc.exe -Force
  Remove-Item -Recurse -Force _pandoc_tmp, _pandoc.zip
  Write-Host "    pandoc.exe 就位 ($tag)"
}

# ---- CSL（供 Word/LaTeX 兜底导出的引用格式化） ----
if (-not (Test-Path assets\csl\ieee.csl)) {
  Get-File 'https://raw.githubusercontent.com/citation-style-language/styles/master/ieee.csl' 'assets\csl\ieee.csl'
}
if (-not (Test-Path assets\csl\gb-7714-2015-numeric.csl)) {
  # 上游真实文件名是 china-national-standard-gb-t-7714-2015-numeric.csl；
  # 本地按 exporter._CSL 期望的短名保存（直接拼短名会 404）。
  Get-File 'https://raw.githubusercontent.com/citation-style-language/styles/master/china-national-standard-gb-t-7714-2015-numeric.csl' 'assets\csl\gb-7714-2015-numeric.csl'
}

Write-Host ""
Write-Host "=== 版本校验 ==="
& bin\typst.exe --version
& bin\pandoc.exe --version | Select-Object -First 1
Write-Host "=== 依赖就绪 ==="
