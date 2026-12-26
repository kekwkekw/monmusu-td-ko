#requires -Version 7.2
param([Parameter(Mandatory)][string]$GameDir)
$ErrorActionPreference = 'Stop'
$bep = (Resolve-Path -LiteralPath "$GameDir/BepInEx").Path
if (Get-Process -Name monster_musume_tdx -ErrorAction SilentlyContinue) { throw 'Close the game first.' }
$target = Join-Path $bep 'plugins/MonmusuMod'
$config = Join-Path $bep 'config/kekwkekw.monmusu.ko.cfg'
$id = [IO.File]::ReadAllText("$target/installation.id")
if ($id -notmatch '^[0-9a-f]{32}$') { throw 'Invalid installation ID.' }
$backup = Join-Path $bep "MonmusuMod-backups/$id"
$state = Get-Content -LiteralPath "$backup/install.json" -Raw | ConvertFrom-Json
if ($state.config) { [IO.File]::Copy("$backup/previous.cfg","$backup/restore.cfg",$true) }
if ([IO.File]::Exists($config)) { [IO.File]::Copy($config, "$backup/installed.cfg", $true) }
[IO.Directory]::Move($target,"$backup/installed")
$restored = $false
try {
    if ($state.previous) { [IO.Directory]::Move("$backup/previous", $target); $restored = $true }
    if ($state.config) { [IO.File]::Move("$backup/restore.cfg", $config, $true) }
    elseif ([IO.File]::Exists($config)) { [IO.File]::Move($config, "$backup/removed.cfg") }
} catch {
    if ($restored) { [IO.Directory]::Move($target, "$backup/previous") }
    [IO.Directory]::Move("$backup/installed", $target)
    throw
}
@{status='RESTORED'; previous_plugin=$state.previous; backup=$backup} | ConvertTo-Json
