<#
.SYNOPSIS
  Windows 微信 4.x（Weixin.exe）文字聊天记录离线提取一键脚本 (PowerShell)

.DESCRIPTION
  基于开源项目 chatlog-keeper 提取本机登录账号的数据库密钥（优先只读内存扫描 passive，
  未命中时自动回退至启动期捕获 active），离线解密并按单聊/群聊拆分为 .txt 纯文本文件。

.EXAMPLE
  .\windows_extract.ps1 check
  .\windows_extract.ps1 all -Days 36500 -OutDir .\export
  .\windows_extract.ps1 clean
#>

param(
    [Parameter(Position = 0)]
    [ValidateSet("check", "key", "export", "all", "clean")]
    [string]$Command = "all",

    [string]$DataRoot = "",
    [string]$Account = "",
    [string]$OutDir = "",
    [int]$Days = 36500,
    [string]$WorkDir = "$HOME\wx-win-work",
    [string]$PythonBin = "python"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SrcZipUrl = "https://github.com/labazhou2024/chatlog-keeper/archive/refs/heads/main.zip"

if (-not $OutDir) { $OutDir = Join-Path $WorkDir "export" }
$SrcDir = Join-Path $WorkDir "chatlog-keeper-main"
$VenvDir = Join-Path $WorkDir "venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"

function Write-Step([string]$Msg) { Write-Host "==> $Msg" -ForegroundColor Cyan }
function Write-Ok([string]$Msg)   { Write-Host "  ok $Msg" -ForegroundColor Green }
function Write-Warn([string]$Msg) { Write-Host "warn $Msg" -ForegroundColor Yellow }

function Resolve-DataRoot {
    if ($script:DataRoot -and (Test-Path $script:DataRoot)) {
        return
    }
    $candidates = @(
        (Join-Path ([Environment]::GetFolderPath("MyDocuments")) "xwechat_files"),
        "$HOME\Documents\xwechat_files",
        "D:\xwechat_files",
        "E:\xwechat_files"
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) {
            $script:DataRoot = $c
            return
        }
    }
    throw "未自动找到 xwechat_files 数据目录，请通过 -DataRoot `"<你的xwechat_files路径>`" 指定（可在微信 设置 -> 账号与存储 -> 存储位置 查看）"
}

function Resolve-Account {
    Resolve-DataRoot
    $dirs = Get-ChildItem -Path $script:DataRoot -Directory -ErrorAction SilentlyContinue |
            Where-Object { Test-Path (Join-Path $_.FullName "db_storage") }
    if (-not $dirs -or $dirs.Count -eq 0) {
        throw "在 $($script:DataRoot) 下未找到包含 db_storage 的微信账号目录"
    }
    if (-not $script:Account) {
        if ($dirs.Count -eq 1) {
            $script:Account = $dirs[0].Name
            Write-Ok "已自动识别唯一账号目录"
        } else {
            Write-Warn "检测到多个账号目录，请通过 -Account 指定其中一个："
            $dirs | ForEach-Object { Write-Host "    $($_.Name)" }
            throw "缺少 -Account 参数"
        }
    } else {
        $matched = $dirs | Where-Object { $_.Name -eq $script:Account }
        if (-not $matched) {
            throw "指定的账号目录不存在于 $($script:DataRoot)"
        }
        Write-Ok "已定位指定账号目录"
    }
}

function Ensure-Source {
    $cliPy = Join-Path $SrcDir "chatlog_keeper\cli.py"
    if (Test-Path $cliPy) { return }
    New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
    $zipPath = Join-Path $WorkDir "ck-main.zip"
    Write-Step "下载 chatlog-keeper 源码..."
    Invoke-WebRequest -Uri $SrcZipUrl -OutFile $zipPath -UseBasicParsing
    Expand-Archive -Path $zipPath -DestinationPath $WorkDir -Force
    if (-not (Test-Path $cliPy)) {
        throw "源码解压失败，未找到 $cliPy"
    }
    Write-Ok "源码准备就绪"
}

function Ensure-Venv {
    if (-not (Test-Path $VenvPy)) {
        Write-Step "创建 Python 虚拟环境: $VenvDir"
        & $PythonBin -m venv $VenvDir
    }
    $checkImports = & $VenvPy -c "import Crypto, numpy, zstandard" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Step "安装本地解密依赖 (pycryptodome / numpy / zstandard)..."
        & $VenvPy -m pip install -q --disable-pip-version-check `
            -i "https://pypi.tuna.tsinghua.edu.cn/simple" `
            pycryptodome numpy zstandard
    }
    Write-Ok "Python 运行环境就绪"
}

function Invoke-Ck([string[]]$CkArgs) {
    Push-Location $SrcDir
    try {
        & $VenvPy -m chatlog_keeper.cli @CkArgs
    } finally {
        Pop-Location
    }
}

function Do-Check {
    Write-Step "Windows 环境只读自检（不修改任何文件）"
    $pyVer = & $PythonBin --version 2>&1
    Write-Ok "Python: $pyVer"
    Resolve-Account
    $dbDir = Join-Path (Join-Path $script:DataRoot $script:Account) "db_storage"
    $dbCount = (Get-ChildItem -Path $dbDir -Recurse -Filter "*.db" -ErrorAction SilentlyContinue).Count
    Write-Ok "检测到加密数据库数量: $dbCount"
    $wxProc = Get-Process -Name "Weixin", "WeChat" -ErrorAction SilentlyContinue
    if ($wxProc) {
        Write-Ok "检测到微信正在运行（支持优先尝试只读内存扫描提取密钥）"
    } else {
        Write-Warn "微信当前未运行（若采用只读内存扫描需先登录微信；若走启动期捕获则工具会自动拉起微信）"
    }
    Write-Step "自检通过"
}

function Do-Key {
    Ensure-Source
    Ensure-Venv
    Resolve-Account
    Write-Step "提取数据库密钥（优先只读内存扫描 passive，未命中时回退 active）..."
    $out = Invoke-Ck @("extract-key", "--source", "wechat", "--method", "auto", "--data-root", $script:DataRoot)
    $raw = ($out | Out-String)
    if ($raw -notmatch '"ok"\s*:\s*true') {
        Write-Host $raw
        throw "密钥提取未成功。请确认微信已登录（或按提示在弹出的微信窗口完成手机确认登录）后重试。"
    }
    Write-Ok "数据库密钥提取成功并已缓存在本机"
}

function Do-Export {
    Ensure-Source
    Ensure-Venv
    Resolve-Account
    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    Write-Step "正在离线解密并导出最近 $Days 天的聊天记录 -> $OutDir"
    Invoke-Ck @("wechat", "--days", "$Days", "--out", $OutDir, "--data-root", $script:DataRoot, "--account", $script:Account) | Out-Null
    $jsonFile = Join-Path $OutDir "wechat_messages.json"
    if (-not (Test-Path $jsonFile)) {
        throw "未生成 $jsonFile，请先执行 .\windows_extract.ps1 key 提取密钥"
    }
    Write-Ok "JSON / HTML 导出完成"

    $txtScript = Join-Path $ScriptDir "export_to_txt.py"
    if (Test-Path $txtScript) {
        Write-Step "正在按单聊/群聊拆分为 .txt 纯文本聊天记录..."
        & $VenvPy $txtScript --json $jsonFile --out $OutDir
    }
}

function Do-Clean {
    Write-Step "清理本机缓存密钥与临时工作环境..."
    $ckAppData = Join-Path $env:LOCALAPPDATA "chatlog-keeper"
    $ckRoaming = Join-Path $env:APPDATA "chatlog-keeper"
    foreach ($p in @($ckAppData, $ckRoaming, (Join-Path $WorkDir "ck-main.zip"), $SrcDir, $VenvDir)) {
        if ($p -and (Test-Path $p)) {
            Remove-Item -Recurse -Force $p
        }
    }
    Write-Ok "清理完成（已保留导出结果目录: $OutDir）"
}

switch ($Command) {
    "check"  { Do-Check }
    "key"    { Do-Key }
    "export" { Do-Export }
    "clean"  { Do-Clean }
    "all"    {
        Do-Check
        Do-Key
        Do-Export
    }
}
