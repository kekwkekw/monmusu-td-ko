#requires -Version 7.2
param(
    [Parameter(Mandatory)][string]$GameDir,
    [string]$PackageDir = $(if (Test-Path -LiteralPath "$PSScriptRoot/BUILD.json") { $PSScriptRoot } else { "$PSScriptRoot/../dist/MonmusuMod" }),
    [AllowEmptyString()][string]$CdnBaseUrl
)
$ErrorActionPreference = 'Stop'
$game = (Resolve-Path -LiteralPath $GameDir).Path
$package = (Resolve-Path -LiteralPath $PackageDir).Path
$bep = Join-Path $game 'BepInEx'
if (!(Test-Path -LiteralPath "$game/monster_musume_tdx.exe" -PathType Leaf) -or !(Test-Path -LiteralPath "$bep/core/BepInEx.Core.dll" -PathType Leaf)) {
    throw 'Expected Monmusu IL2CPP with BepInEx installed.'
}
if (Get-Process -Name monster_musume_tdx -ErrorAction SilentlyContinue) { throw 'Close the game first.' }
$build = Get-Content -LiteralPath "$package/BUILD.json" -Raw | ConvertFrom-Json -AsHashtable
$prefix = 'BepInEx/plugins/MonmusuMod/'
$target = Join-Path $bep 'plugins/MonmusuMod'
$config = Join-Path $bep 'config/kekwkekw.monmusu.ko.cfg'
foreach ($file in @('MonmusuMod.dll','MonmusuMod.Core.dll','data/manifest.json','data/images.json','fonts/rhr-medium-novel.bundle',
        'fonts/rhr-bold-ui.bundle','fonts/rhr-bold-novel.bundle','fonts/maple-bold-ui.bundle')) {
    if (!$build.sha256.ContainsKey($prefix + $file)) { throw "Missing file index entry $file" }
}
$values = [ordered]@{
    Translation = @{ DataDirectory = 'data' }
    Images = @{ LocalDirectory = '' }
    Font = @{ TmpBundle = 'fonts/rhr-bold-ui.bundle'; DecorativeTmpBundle = 'fonts/maple-bold-ui.bundle'
              MenuBundle = 'fonts/rhr-bold-novel.bundle'; NovelBodyBundle = 'fonts/rhr-medium-novel.bundle' }
}
if ($PSBoundParameters.ContainsKey('CdnBaseUrl')) {
    if ($CdnBaseUrl -and (![Uri]::IsWellFormedUriString($CdnBaseUrl,[UriKind]::Absolute) -or ([Uri]$CdnBaseUrl).Scheme -ne 'https')) {
        throw 'Expected HTTPS directory or empty CDN.'
    }
    $values.Translation.CdnBaseUrl = $CdnBaseUrl
}
$lines = [Collections.Generic.List[string]]::new()
if ([IO.File]::Exists($config)) { $lines.AddRange([IO.File]::ReadAllLines($config)) }
foreach ($section in $values.Keys) {
    $start = $lines.IndexOf("[$section]")
    if ($start -lt 0) { $lines.Add(''); $start = $lines.Count; $lines.Add("[$section]") }
    foreach ($key in $values[$section].Keys) {
        $line = "$key = " + $values[$section][$key]
        $i = $start + 1
        while ($i -lt $lines.Count -and $lines[$i] -notmatch '^\s*\[' -and $lines[$i] -notmatch "^\s*$key\s*=") { $i++ }
        if ($i -lt $lines.Count -and $lines[$i] -match "^\s*$key\s*=") { $lines[$i] = $line }
        else { $lines.Insert($i, $line) }
    }
}
$id = [guid]::NewGuid().ToString('N')
$backup = Join-Path $bep "MonmusuMod-backups/$id"
$stage = Join-Path $backup 'staged'
[IO.Directory]::CreateDirectory($stage) | Out-Null
foreach ($name in $build.sha256.Keys) {
    if ($name -match '(^/|\\|:|(^|/)\.\.?(/|$))') { throw "Invalid package path $name" }
    $path = Join-Path $package $name
    if ($name.StartsWith($prefix, [StringComparison]::Ordinal)) {
        $copy = Join-Path $stage $name.Substring($prefix.Length)
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy)) | Out-Null
        [IO.File]::Copy($path, $copy)
        $path = $copy
    }
    $stream = [IO.File]::OpenRead($path)
    try { $hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream)) }
    finally { $stream.Dispose() }
    if ($hash -ne $build.sha256[$name]) { throw "Checksum mismatch $name" }
}
[IO.File]::WriteAllText("$stage/installation.id", $id)
[IO.Directory]::CreateDirectory("$bep/plugins") | Out-Null
[IO.Directory]::CreateDirectory("$bep/config") | Out-Null
$hadConfig = [IO.File]::Exists($config)
if ($hadConfig) { [IO.File]::Copy($config, "$backup/previous.cfg") }
[IO.File]::WriteAllLines("$backup/next.cfg", $lines)
$hadPlugin = [IO.Directory]::Exists($target)
@{version=$build.version; previous=$hadPlugin; config=$hadConfig} | ConvertTo-Json | Set-Content -LiteralPath "$backup/install.json"
foreach ($name in @('XUnity.AutoTranslator','XUnity.ResourceRedirector')) {
    if ([IO.Directory]::Exists("$bep/plugins/$name")) {
        [IO.Directory]::CreateDirectory("$bep/disabled-plugins/$id") | Out-Null
        [IO.Directory]::Move("$bep/plugins/$name","$bep/disabled-plugins/$id/$name")
    }
}
if ($hadPlugin) { [IO.Directory]::Move($target, "$backup/previous") }
try {
    [IO.Directory]::Move($stage, $target)
    [IO.File]::Move("$backup/next.cfg", $config, $true)
} catch {
    if ([IO.File]::Exists("$target/installation.id") -and [IO.File]::ReadAllText("$target/installation.id") -eq $id) {
        [IO.Directory]::Move($target, $stage)
    }
    if ($hadPlugin) { [IO.Directory]::Move("$backup/previous", $target) }
    throw
}
@{status='INSTALLED'; version=$build.version; backup=$backup; id=$id} | ConvertTo-Json
