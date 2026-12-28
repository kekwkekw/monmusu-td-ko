param(
    [Parameter(Mandatory=$true)][string]$GameDir,
    [string]$Python = (Get-Command python).Source,
    [string]$Dotnet = '',
    [string]$Book = '',
    [string]$NugetPackages = '',
    [switch]$Published,
    [switch]$Offline
)
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$game = (Resolve-Path -LiteralPath $GameDir).Path
if (-not $Dotnet) {
    $command = Get-Command dotnet -ErrorAction SilentlyContinue
    $Dotnet = if ($command) { $command.Source } else { Join-Path $env:ProgramFiles 'dotnet/dotnet.exe' }
}
if (-not (Test-Path -LiteralPath $Python)) { throw 'Supply -Python with Python 3.14 or later.' }
$env:DOTNET_CLI_HOME = Join-Path $root 'work/dotnet-home'
$env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = '1'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
$env:DOTNET_ADD_GLOBAL_TOOLS_TO_PATH = 'false'
$env:MONMUSU_TEST_TEMP_ROOT = Join-Path $root 'work/plugin-tests'
New-Item -ItemType Directory -Path $env:MONMUSU_TEST_TEMP_ROOT -Force | Out-Null
if ($NugetPackages) { $env:NUGET_PACKAGES = (Resolve-Path -LiteralPath $NugetPackages).Path }
$restoreArguments = @('--ignore-failed-sources', '-p:NuGetAudit=false')
if ($Offline) {
    $feed = Join-Path $root 'work/nuget-empty-feed'
    New-Item -ItemType Directory -Path $feed -Force | Out-Null
    $restoreArguments += @('--source', $feed)
}
function Check-Exit([string]$Step) { if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE)" } }
$stage = $null
Push-Location $root
try {
    & $Python -B -X utf8 tools/release_package.py --check-loader
    Check-Exit 'Release metadata'
    & (Join-Path $PSScriptRoot 'Inspect-Game.ps1') -GameDir $game
    $stage = Join-Path $root ("dist/.build-" + [guid]::NewGuid().ToString('N'))
    $package = Join-Path $stage 'payload'
    $mode = @()
    if ($Published) { $mode += '--published' }
    & $Python -X utf8 tools/update/cli.py mod-package @mode --out "$package/data" --report work/plugin-analysis/package-export.json
    Check-Exit 'Runtime package export'
    $testProject = Join-Path $PSScriptRoot 'MonmusuMod.Tests/MonmusuMod.Tests.csproj'
    $pluginProject = Join-Path $PSScriptRoot 'MonmusuMod/MonmusuMod.csproj'
    & $Dotnet restore $testProject @restoreArguments
    Check-Exit 'Core test restore'
    & $Dotnet build $testProject -c Release --no-restore
    Check-Exit 'Core test build'
    $testArguments = @("$package/data")
    if ($Book) { $testArguments += (Resolve-Path -LiteralPath $Book).Path }
    & $Dotnet (Join-Path $PSScriptRoot 'MonmusuMod.Tests/bin/Release/net6.0/MonmusuMod.Tests.dll') @testArguments
    Check-Exit 'Core tests'
    $presentation = Join-Path $PSScriptRoot 'ImagePresentation.Tests/ImagePresentation.Tests.csproj'
    & $Dotnet restore $presentation @restoreArguments
    Check-Exit 'Image presentation restore'
    & $Dotnet run --project $presentation -c Release --no-restore
    Check-Exit 'Image presentation'
    & $Dotnet restore $pluginProject "-p:GameDir=$game" @restoreArguments
    Check-Exit 'Plugin restore'
    & $Dotnet build $pluginProject -c Release --no-restore "-p:GameDir=$game"
    Check-Exit 'Plugin build'
    foreach ($name in @('MonmusuMod.dll', 'MonmusuMod.Core.dll')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot "MonmusuMod/bin/Release/net6.0/$name") -Destination (Join-Path $package $name) -Force
    }
    & $Python -B -X utf8 tools/release_package.py --stage $stage @mode
    Check-Exit 'Package assembly'
} finally {
    Pop-Location
    # Only this invocation's transient stage. Never touch previous releases.
    if ($stage -and (Test-Path -LiteralPath $stage)) {
        try {
            $item = Get-Item -LiteralPath $stage -Force
            if ($item.Parent.FullName -eq (Join-Path $root 'dist') -and $item.Name -cmatch '^\.build-[0-9a-f]{32}$' -and !$item.LinkType) {
                Remove-Item -LiteralPath $item.FullName -Recurse -Force -ErrorAction Stop
            }
        } catch { Write-Warning "Temporary build stage retained at $stage. $_" }
    }
}
