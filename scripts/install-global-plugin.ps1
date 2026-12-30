<#
.SYNOPSIS
  Installs or updates the Inventa Antigravity Plugin globally in ~/.gemini/config/plugins/inventa
  so Antigravity can access the Inventa MCP server across ALL workspaces on Windows.
#>
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SourcePlugin = Join-Path $RepoRoot ".agents\plugins\inventa"
$TargetPlugin = Join-Path $HOME ".gemini\config\plugins\inventa"

Write-Host "Installing Inventa plugin globally to: $TargetPlugin" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $TargetPlugin | Out-Null
Copy-Item -Path (Join-Path $SourcePlugin "*") -Destination $TargetPlugin -Recurse -Force

$ExeCandidate = Join-Path $RepoRoot ".venv\Scripts\inventa.exe"
$DataPath = (Join-Path $RepoRoot "data") -replace "\\", "/"

if (Test-Path $ExeCandidate) {
  $ExePath = $ExeCandidate -replace "\\", "/"
  $ServerConfig = @{
    command = $ExePath
    args    = @("--data-dir", $DataPath, "serve", "--transport", "stdio")
  }
} elseif (Get-Command uv -ErrorAction SilentlyContinue) {
  $UvPath = (Get-Command uv).Source -replace "\\", "/"
  $RepoPosix = $RepoRoot -replace "\\", "/"
  $ServerConfig = @{
    command = $UvPath
    args    = @("run", "--directory", $RepoPosix, "inventa", "--data-dir", $DataPath, "serve", "--transport", "stdio")
  }
} else {
  throw "Neither '$ExeCandidate' nor 'uv' was found. Run 'uv sync' or install into '.venv' first."
}

$McpConfig = @{
  mcpServers = @{
    inventa = $ServerConfig
  }
} | ConvertTo-Json -Depth 5

Set-Content -Path (Join-Path $TargetPlugin "mcp_config.json") -Value $McpConfig -Encoding UTF8
Write-Host "Inventa global plugin installed successfully! Active across all Antigravity workspaces." -ForegroundColor Green
