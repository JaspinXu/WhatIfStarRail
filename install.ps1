# 星铁如果说 · WhatIfStarRail：Windows 一键安装 / 更新
#
#   在 PowerShell 里运行（再运行一次就是更新）：
#     irm https://raw.githubusercontent.com/JaspinXu/WhatIfStarRail/main/install.ps1 | iex
#   下载了源码 zip：双击里面的 install.cmd
#   卸载：开始菜单「星铁如果说」文件夹里的「卸载星铁如果说」
#
# 全部装进 %LOCALAPPDATA%\WhatIfStarRail：自带 uv 和 Python，不改系统里的 Python、PATH 和注册表，
# 不需要管理员权限。连不上 PyPI 或 GitHub 时自动改用国内镜像（清华 PyPI、npmmirror）。
#
# 打不开 raw.githubusercontent.com 时从 jsDelivr 取这个脚本（它按二进制下发，要自己按 UTF-8 解码）：
#     iex ([Text.Encoding]::UTF8.GetString((iwr https://cdn.jsdelivr.net/gh/JaspinXu/WhatIfStarRail@main/install.ps1 -UseBasicParsing).RawContentStream.ToArray()))
# GitHub 连不上时源码也从 jsDelivr 逐个文件下载，并按它给出的 SHA-256 校验。
#
# 可选环境变量：WHATIF_DIR（安装位置）、WHATIF_SOURCE（从本地源码目录安装）、WHATIF_REF（版本标签或分支）、
# WHATIF_MIRROR（1 = 一定用镜像，0 = 不用）、WHATIF_JSDELIVR（1 = 源码只从 jsDelivr 下载）、
# WHATIF_NO_SHORTCUT、WHATIF_NO_LAUNCH、WHATIF_UNINSTALL。
#
# This file is UTF-8 without a BOM and is always run through `iex` on UTF-8 text: a BOM breaks
# iex, and Windows PowerShell 5.1 reads a BOM-less file given to -File in the system code page.
# Hence no `exit` either (it would close the player's PowerShell window): errors are thrown.

& {
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # the progress bar makes Invoke-WebRequest very slow on 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Repo = 'JaspinXu/WhatIfStarRail'
$Name = '星铁如果说'
$Dir = if ($env:WHATIF_DIR) { $env:WHATIF_DIR } else { Join-Path $env:LOCALAPPDATA 'WhatIfStarRail' }
$App = Join-Path $Dir 'app'
$Venv = Join-Path $Dir '.venv'
$Uv = Join-Path $Dir 'tools\uv.exe'
$Python = Join-Path $Venv 'Scripts\python.exe'
$Pythonw = Join-Path $Venv 'Scripts\pythonw.exe'
$Menu = Join-Path ([Environment]::GetFolderPath('Programs')) $Name
$Overlay = '-m astral_agents.cli overlay'
$Desktop = [Environment]::GetFolderPath('Desktop')

function Say([string]$Text, [string]$Color = 'Gray') { Write-Host $Text -ForegroundColor $Color }
function Step([string]$Text) { Write-Host ''; Write-Host "→ $Text" -ForegroundColor Magenta }

# .NET rather than Get-FileHash / Expand-Archive: those live in script modules that do not
# load when Windows PowerShell inherits PowerShell 7's module path.
Add-Type -AssemblyName System.IO.Compression.FileSystem
function Expand-Zip([string]$Zip, [string]$To) {
    Remove-Item -LiteralPath $To -Recurse -Force -ErrorAction SilentlyContinue
    [IO.Compression.ZipFile]::ExtractToDirectory($Zip, $To)
}
function Get-Sha256([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($Path))) -replace '-', '').ToLower() }
    finally { $sha.Dispose() }
}

function Test-Reachable([string]$Url) {
    try { Invoke-WebRequest -Uri $Url -Method Head -UseBasicParsing -TimeoutSec 8 | Out-Null; return $true }
    catch { return $false }
}

function Get-File([string]$Url, [string]$Out) {
    for ($try = 1; $try -le 3; $try++) {
        try { Invoke-WebRequest -Uri $Url -OutFile $Out -UseBasicParsing -TimeoutSec 300; return }
        catch { if ($try -eq 3) { throw "下载失败：$Url（$($_.Exception.Message)）" } Start-Sleep -Seconds 2 }
    }
}

# jsDelivr serves every file of a tag from its CDN, and its listing carries each file's SHA-256.
# Docs, tests and CI files are not needed to run, so they are skipped.
function Get-FromJsDelivr([string]$Ref, [string]$To) {
    $at = $Ref -replace '^v(?=\d)', ''
    $list = Invoke-RestMethod "https://data.jsdelivr.com/v1/packages/gh/$Repo@$at`?structure=flat" -TimeoutSec 30
    $files = @($list.files | Where-Object { $_.name -notmatch '^/(docs|tests|\.github)/' })
    if (-not $files.Count) { throw "jsDelivr 上没有 $Ref" }
    $sha = [Security.Cryptography.SHA256]::Create()
    $n = 0
    foreach ($file in $files) {
        $n++
        if ($n % 40 -eq 0) { Say "  $n / $($files.Count)" }
        $out = Join-Path $To ($file.name.TrimStart('/') -replace '/', '\')
        New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null
        $ok = $false
        foreach ($cdn in 'cdn.jsdelivr.net', 'fastly.jsdelivr.net', 'gcore.jsdelivr.net') {
            try {
                Invoke-WebRequest "https://$cdn/gh/$Repo@$at$($file.name)" -OutFile $out -UseBasicParsing -TimeoutSec 60
                if ([Convert]::ToBase64String($sha.ComputeHash([IO.File]::ReadAllBytes($out))) -eq $file.hash) { $ok = $true; break }
            } catch {}
        }
        if (-not $ok) { throw "$($file.name) 下载失败" }
    }
    $sha.Dispose()
}

# Our own processes: the assistant and the studio run from this folder's Python.
function Get-Running {
    Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($Dir, 'OrdinalIgnoreCase') }
}

function New-Shortcut([string]$Path, [string]$Target, [string]$Arguments, [string]$Description, [string]$Folder = $App) {
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($Path)
    $link.TargetPath = $Target
    $link.Arguments = $Arguments
    $link.WorkingDirectory = $Folder
    $link.IconLocation = (Join-Path $App 'app\assets\ui\icon.ico')
    $link.Description = $Description
    $link.Save()
}

# ------------------------------------------------------------------ uninstall
if ($env:WHATIF_UNINSTALL) {
    if (Get-Running) { throw "请先关闭悬浮助手（悬浮球面板右上角的 ×）和工作室，再卸载。" }
    Step "卸载$Name"
    Remove-Item -LiteralPath (Join-Path $Desktop "$Name.lnk") -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $Menu -Recurse -Force -ErrorAction SilentlyContinue
    $stories = Join-Path $App 'runs'
    if (Test-Path $stories) {
        # The stories are the player's: to the Recycle Bin, where they can be restored.
        Add-Type -AssemblyName Microsoft.VisualBasic
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($stories, 'OnlyErrorDialogs', 'SendToRecycleBin')
        Say "故事库已移到回收站（runs 文件夹），需要时可以还原。"
    }
    # uninstall.cmd is still running from this folder: remove everything else now, the
    # folder itself a moment after this window closes.
    Get-ChildItem -LiteralPath $Dir -Force | Where-Object { $_.Name -ne 'uninstall.cmd' } |
        Remove-Item -Recurse -Force
    Start-Process -FilePath cmd.exe -WindowStyle Hidden -WorkingDirectory $env:TEMP `
        -ArgumentList '/c', "timeout /t 3 /nobreak >nul & rmdir /s /q `"$Dir`""
    Say "已卸载：删除了 $Dir 和快捷方式。" 'Green'
    return
}

Say ''
Say "  $Name · WhatIfStarRail" 'Cyan'
Say "  安装到 $Dir（自带 Python，不改系统设置）"

if ([Environment]::OSVersion.Version.Major -lt 10 -or -not [Environment]::Is64BitOperatingSystem) {
    throw "需要 64 位的 Windows 10 或 11。"
}
if (Get-Running) { throw "$Name 正在运行：先关闭悬浮助手（面板右上角的 ×）和工作室，再运行一次。" }
New-Item -ItemType Directory -Force -Path (Join-Path $Dir 'tools') | Out-Null

# ------------------------------------------------------------------ mirrors
$github = -not $env:WHATIF_JSDELIVR -and (Test-Reachable 'https://github.com')
$mirror = $env:WHATIF_MIRROR
if (-not $mirror) {
    $mirror = if ($github -and (Test-Reachable 'https://pypi.org/simple/uv/')) { '0' } else { '1' }
}
$Index = 'https://pypi.org/simple'
if ($mirror -eq '1') {
    $Index = 'https://pypi.tuna.tsinghua.edu.cn/simple'
    $env:UV_PYTHON_INSTALL_MIRROR = 'https://registry.npmmirror.com/-/binary/python-build-standalone'
    Say "网络较慢，改用国内镜像：清华 PyPI、npmmirror。" 'Yellow'
}
$env:UV_DEFAULT_INDEX = $Index
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Dir 'python'
$env:UV_CACHE_DIR = Join-Path $Dir 'cache'
$env:UV_NO_CONFIG = '1'  # a uv.toml elsewhere on this PC must not change what gets installed

# ------------------------------------------------------------------ uv
# uv is published on PyPI as a wheel holding uv.exe: the same index (and mirror) as everything
# else, and the hash in the index link is checked before it is used.
if (-not (Test-Path $Uv)) {
    Step "下载 uv（Python 安装器）"
    $page = Invoke-WebRequest -Uri "$Index/uv/" -UseBasicParsing -TimeoutSec 60
    $wheels = [regex]::Matches($page.Content, 'href="([^"]*?/uv-(\d+\.\d+\.\d+)-py3-none-win_amd64\.whl)#sha256=([0-9a-f]{64})"') |
        Sort-Object { [version]$_.Groups[2].Value }
    if (-not $wheels) { throw "在 $Index 上没有找到 uv。" }
    $wheel = @($wheels)[-1]
    $url = [Uri]::new([Uri]"$Index/uv/", $wheel.Groups[1].Value).AbsoluteUri
    $zip = Join-Path $env:TEMP "whatif-uv-$PID.zip"
    Get-File $url $zip
    if ((Get-Sha256 $zip) -ne $wheel.Groups[3].Value) {
        Remove-Item $zip -Force
        throw "uv 下载内容校验失败，请稍后重试。"
    }
    $unpacked = Join-Path $env:TEMP "whatif-uv-$PID"
    Expand-Zip $zip $unpacked
    Copy-Item (Get-ChildItem $unpacked -Recurse -Filter uv.exe | Select-Object -First 1).FullName $Uv
    Remove-Item $zip, $unpacked -Recurse -Force
    Say "uv $($wheel.Groups[2].Value)"
}

# ------------------------------------------------------------------ source
Step "下载$Name"
$new = Join-Path $Dir 'app.new'
Remove-Item -LiteralPath $new -Recurse -Force -ErrorAction SilentlyContinue
if ($env:WHATIF_SOURCE) {
    $source = (Resolve-Path $env:WHATIF_SOURCE).Path
    Say "从本地源码安装：$source"
    New-Item -ItemType Directory -Force -Path $new | Out-Null
    robocopy $source $new /E /NFL /NDL /NJH /NJS /NP /XD .git .venv runs exports __pycache__ .pytest_cache .ruff_cache /XF .env | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "复制源码失败（robocopy $LASTEXITCODE）。" }
} else {
    $ref = $env:WHATIF_REF
    if (-not $ref -and $github) {
        try { $ref = (Invoke-RestMethod "https://api.github.com/repos/$Repo/releases/latest" -TimeoutSec 20).tag_name } catch {}
    }
    if (-not $ref) {
        # jsDelivr knows the tags too; it reports v0.10.0 as 0.10.0.
        try { $ref = 'v' + (Invoke-RestMethod "https://data.jsdelivr.com/v1/packages/gh/$Repo/resolved?specifier=latest" -TimeoutSec 20).version }
        catch { $ref = 'main' }
    }
    $got = $false
    if ($github) {
        $kind = if ($ref -match '^v\d') { 'tags' } else { 'heads' }
        $zip = Join-Path $env:TEMP "whatif-src-$PID.zip"
        try {
            Get-File "https://github.com/$Repo/archive/refs/$kind/$ref.zip" $zip
            $unpacked = Join-Path $env:TEMP "whatif-src-$PID"
            Expand-Zip $zip $unpacked
            Move-Item (Get-ChildItem $unpacked -Directory | Select-Object -First 1).FullName $new
            Remove-Item $zip, $unpacked -Recurse -Force
            $got = $true
        } catch { Remove-Item -LiteralPath $new -Recurse -Force -ErrorAction SilentlyContinue }
    }
    if (-not $got) {
        Say "从 jsDelivr 逐个文件下载……"
        try { Get-FromJsDelivr $ref $new }
        catch { throw "源码没有下载下来（GitHub 和 jsDelivr 都连不上：$($_.Exception.Message)）。可以换个网络再试，或者下载源码 zip 后双击里面的 install.cmd。" }
    }
    Say "版本 $ref"
}
# Updating keeps the stories (runs\) and the model settings (.env) of the copy it replaces.
if (Test-Path $App) {
    foreach ($keep in 'runs', '.env') {
        $old = Join-Path $App $keep
        if (Test-Path $old) {
            Remove-Item -LiteralPath (Join-Path $new $keep) -Recurse -Force -ErrorAction SilentlyContinue
            Move-Item -LiteralPath $old -Destination (Join-Path $new $keep)
        }
    }
    Remove-Item -LiteralPath $App -Recurse -Force
}
Move-Item -LiteralPath $new -Destination $App

# ------------------------------------------------------------------ Python and packages
Step "准备 Python 和依赖（第一次要下载约 200 MB，装好约占 700 MB；之后更新很快）"
if (-not (Test-Path $Python)) {
    & $Uv venv $Venv --python 3.13 --python-preference only-managed --clear --quiet
    if ($LASTEXITCODE) { throw "Python 没有装好（uv venv 退出码 $LASTEXITCODE）。" }
}
& $Uv pip install --python $Python -e "$App[capture,llm,overlay]"
if ($LASTEXITCODE) { throw "依赖没有装好（uv pip install 退出码 $LASTEXITCODE），再运行一次试试。" }

Step "下载文字识别模型（约 16 MB）"
# Windows PowerShell 5.1 turns a native program's stderr into errors, which 'Stop' would throw.
$ErrorActionPreference = 'Continue'
& $Python -c "from astral_agents.subtitles import ocr_engine; ocr_engine()" *> $null
$ocr = $LASTEXITCODE
if ($ocr) { Say "识别模型这次没下载成功，第一次开始采集时会再下载。" 'Yellow' }
# The packages are installed; their download cache would only double the folder's size
# in Explorer (it counts the hard links twice). Updates fetch just what changed.
& $Uv cache clean *> $null
$ErrorActionPreference = 'Stop'

# ------------------------------------------------------------------ shortcuts
if (-not $env:WHATIF_NO_SHORTCUT) {
    Step "放快捷方式"
    New-Item -ItemType Directory -Force -Path $Menu | Out-Null
    New-Shortcut (Join-Path $Desktop "$Name.lnk") $Pythonw $Overlay '游戏悬浮助手：Ctrl+Shift+X 展开面板'
    New-Shortcut (Join-Path $Menu "$Name.lnk") $Pythonw $Overlay '游戏悬浮助手：Ctrl+Shift+X 展开面板'
    New-Shortcut (Join-Path $Menu "$Name · 工作室.lnk") $Pythonw '-m astral_agents.cli ui --background' '故事档案、分支地图、角色与设置'
    $uninstall = Join-Path $Dir 'uninstall.cmd'
    # ASCII only, paths from %~dp0: cmd reads a .cmd file in the console code page.
    Set-Content -LiteralPath $uninstall -Encoding ASCII -Value @(
        '@echo off',
        'set WHATIF_UNINSTALL=1',
        'set "WHATIF_DIR=%~dp0."',
        'powershell -NoProfile -ExecutionPolicy Bypass -Command "iex ([IO.File]::ReadAllText(''%~dp0app\install.ps1'', [Text.Encoding]::UTF8))" & pause')
    New-Shortcut (Join-Path $Menu "卸载$Name.lnk") $uninstall '' '删除程序和快捷方式；故事库移到回收站' $env:USERPROFILE
    Say "桌面和开始菜单里都有「$Name」。"
}

Say ''
Say "装好了。" 'Green'
Say "打开游戏后，悬浮助手会自己找到字幕位置开始记录；Ctrl+Shift+X 展开面板和人物说话。"
Say "第一次展开面板时选一个模型服务、粘贴密钥（也可以先离线体验）。"
if (-not $env:WHATIF_NO_LAUNCH) {
    Start-Process -FilePath $Pythonw -ArgumentList $Overlay -WorkingDirectory $App
    Say "悬浮助手已启动（屏幕左边的小圆球）。"
}
}
