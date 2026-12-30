# ============================================================================
# A-Share Alpha OS — 一键部署上云向导 (GitHub Actions + GitHub Pages 零成本全自动版)
# 运行方式：在 PowerShell 中执行
#   powershell -ExecutionPolicy Bypass -File "E:\A-Share-Alpha-OS\deploy_to_github.ps1"
# ============================================================================

$ErrorActionPreference = "Stop"
Set-Location "E:\A-Share-Alpha-OS"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  A-Share Alpha OS · 云端 24/7 自动交易与自进化一键上云向导" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

# 1. 检查 Git 与 GitHub CLI (gh)
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "[1/5] 未检测到 Git，正在通过 winget 自动安装 Git..." -ForegroundColor Yellow
    winget install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
}

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    Write-Host "[2/5] 未检测到 GitHub CLI (gh)，正在通过 winget 自动安装..." -ForegroundColor Yellow
    winget install --id GitHub.cli -e --source winget --accept-package-agreements --accept-source-agreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
}

# 2. 登录 GitHub
Write-Host "[3/5] 检查 GitHub 登录状态..." -ForegroundColor Cyan
$authOk = $true
try { gh auth status | Out-Null } catch { $authOk = $false }
if (-not $authOk) {
    Write-Host "请在弹出的浏览器中完成 GitHub 授权登录..." -ForegroundColor Yellow
    gh auth login --web --git-protocol https
}

# 3. 初始化本地 Git 仓库并创建云端仓库
$repoName = Read-Host "请输入要创建的 GitHub 仓库名 (直接回车默认: a-share-alpha-os)"
if ([string]::IsNullOrWhiteSpace($repoName)) { $repoName = "a-share-alpha-os" }

$visibility = Read-Host "仓库可见性：输入 public (推荐，免费无限 Actions 分钟数 + 免费 GitHub Pages 在线看板) 或 private (默认: public)"
if ($visibility -ne "private") { $visibility = "public" }

if (-not (Test-Path ".git")) {
    git init -b main
}
git add .
git commit -m "🚀 Initialize A-Share Alpha OS 24/7 Cloud Autonomous Self-Evolving System" -ErrorAction SilentlyContinue

Write-Host "[4/5] 正在创建 GitHub 云端仓库并推送代码..." -ForegroundColor Cyan
gh repo create $repoName "--$visibility" --source=. --remote=origin --push

# 4. 可选配置大模型 Key 与微信推送 Token (直接加密存入 GitHub Secrets)
Write-Host "`n[5/5] 配置云端可选密钥（直接回车可跳过，纯量化遗传引擎无需 Key 也能 100% 自动进化）：" -ForegroundColor Cyan

$dsKey = Read-Host "可选 1 — 输入 DeepSeek API Key (填入后开启大模型+遗传算法双擎改写提示词，没有直接回车)"
if (-not [string]::IsNullOrWhiteSpace($dsKey)) {
    $dsKey | gh secret set DEEPSEEK_API_KEY
    Write-Host "  ✓ 已加密写入 DEEPSEEK_API_KEY" -ForegroundColor Green
}

$gmKey = Read-Host "可选 2 — 输入 Gemini API Key (若已填 DeepSeek 可直接回车)"
if (-not [string]::IsNullOrWhiteSpace($gmKey)) {
    $gmKey | gh secret set GEMINI_API_KEY
    Write-Host "  ✓ 已加密写入 GEMINI_API_KEY" -ForegroundColor Green
}

$ppToken = Read-Host "可选 3 — 输入 PushPlus 微信推送 Token (在 pushplus.plus 微信扫码即领，每天自动推微信，没有直接回车)"
if (-not [string]::IsNullOrWhiteSpace($ppToken)) {
    $ppToken | gh secret set PUSHPLUS_TOKEN
    Write-Host "  ✓ 已加密写入 PUSHPLUS_TOKEN" -ForegroundColor Green
}

$scKey = Read-Host "可选 4 — 输入 Server酱 SendKey (若已填 PushPlus 可直接回车)"
if (-not [string]::IsNullOrWhiteSpace($scKey)) {
    $scKey | gh secret set SERVERCHAN_SENDKEY
    Write-Host "  ✓ 已加密写入 SERVERCHAN_SENDKEY" -ForegroundColor Green
}

# 开启 GitHub Pages (使用 GitHub Actions 构建源)
$owner = (gh api user --jq .login).Trim()
try {
    gh api -X POST "repos/$owner/$repoName/pages" -f build_type=workflow | Out-Null
} catch {
    try { gh api -X PUT "repos/$owner/$repoName/pages" -f build_type=workflow | Out-Null } catch {}
}

# 立即触发第一次云端工作流
gh workflow run autonomous_trader.yml -f phase=review_1520 -f force=true

Write-Host "`n============================================================" -ForegroundColor Green
Write-Host "🎉 部署完成！你的电脑现在关机也能 24/7 云端自动跑、自动复盘、自动进化！" -ForegroundColor Green
Write-Host "👉 GitHub 仓库地址 : https://github.com/$owner/$repoName" -ForegroundColor Cyan
Write-Host "👉 手机/电脑在线看板: https://$owner.github.io/$repoName/ (约1分钟后首次构建完成生效)" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Green
