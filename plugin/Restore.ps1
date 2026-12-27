#requires -Version 5.1
param(
    [Parameter(Mandatory)][string]$GameDir,
    [ValidatePattern('^[0-9a-fA-F]{32}$')][string]$BackupId,
    [switch]$ListBackups,
    [ValidateNotNullOrEmpty()][string]$ArchiveTo
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/Install.Common.ps1"
Assert-ModSource $PSScriptRoot
function Get-ModRestoreHint {
    $choices = @(Get-ChildItem -LiteralPath $backups -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^[0-9a-f]{32}$' -and !$_.LinkType -and
            [IO.File]::Exists("$($_.FullName)/install.json") -and ![IO.File]::Exists("$($_.FullName)/restored.json") } |
        Sort-Object CreationTime -Descending | Select-Object -First 5 |
        ForEach-Object { "$($_.CreationTime.ToString('yyyy-MM-dd HH:mm'))  $($_.Name)" })
    if (!$choices.Count) { return "완료된 미복원 설치 기록이 없습니다. $backups" }
    return "설치 직전 상태로 되돌릴 ID를 -BackupId로 지정하세요. 최근 설치 기록: " + ($choices -join ', ')
}
if ($ListBackups) {
    if ($BackupId -or $ArchiveTo) { throw '목록 조회는 단독으로 실행하세요.' }
    if (![IO.Directory]::Exists($backups)) { return }
    foreach ($folder in Get-ChildItem -LiteralPath $backups -Directory | Sort-Object CreationTime -Descending) {
        if ($folder.Name -notmatch '^[0-9a-f]{32}$' -or $folder.LinkType) { continue }
        $total = [long]0
        $dirs = [Collections.Generic.Stack[string]]::new()
        $dirs.Push((Get-ModIoPath $folder.FullName))
        while ($dirs.Count) {
            foreach ($item in [IO.DirectoryInfo]::new($dirs.Pop()).EnumerateFileSystemInfos()) {
                if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
                if ($item -is [IO.DirectoryInfo]) { $dirs.Push($item.FullName) } else { $total += $item.Length }
            }
        }
        [pscustomobject]@{Id=$folder.Name; Date=$folder.CreationTime; MiB=[Math]::Ceiling($total/1MB)
            Restored=[IO.File]::Exists("$($folder.FullName)/restored.json")}
    }
    return
}
if ($PSBoundParameters.ContainsKey('ArchiveTo')) {
    if (!$BackupId -or !$ArchiveTo) { throw '별도 보관할 백업 ID와 대상 폴더를 지정하세요.' }
    $src = [IO.Path]::GetFullPath((Join-Path $backups $BackupId))
    Assert-ModLocation $src
    Assert-ModLocation "$src/restored.json"
    if (![IO.File]::Exists("$src/restored.json") -or
        ([IO.File]::Exists($receipt) -and [IO.File]::ReadAllText($receipt,$utf8).Trim() -eq $BackupId)) {
        throw '복원 완료된 과거 백업만 이동할 수 있습니다.'
    }
    $dest = Get-ModDirectory $ArchiveTo
    for ($node = [IO.DirectoryInfo]::new($dest); $node; $node = $node.Parent) { Assert-ModLocation $node.FullName }
    $dst = [IO.Path]::GetFullPath((Join-Path $dest $BackupId))
    if ([IO.Path]::GetDirectoryName($src) -ne $backups -or [IO.Path]::GetDirectoryName($dst) -ne $dest -or
        $dst.StartsWith("$game\",[StringComparison]::OrdinalIgnoreCase) -or
        [IO.Path]::GetPathRoot($src) -ne [IO.Path]::GetPathRoot($dst)) {
        throw '게임 폴더 밖의 같은 드라이브에 있는 보관 폴더를 지정하세요.'
    }
    Move-ModItem $src $dst -Directory
    @{status='ARCHIVED'; backup=$dst} | ConvertTo-Json
    return
}
$id = $BackupId
if (!$id -and [IO.File]::Exists($receipt)) { $id = [IO.File]::ReadAllText($receipt,$utf8).Trim() }
if ($id -notmatch '^[0-9a-f]{32}$') { throw "설치 ID를 읽을 수 없습니다. $(Get-ModRestoreHint)" }
$backup = Join-Path $backups $id
foreach ($entry in @($backup,"$backup/install.json","$backup/previous","$backup/previous.cfg","$backup/restored.json")) {
    Assert-ModLocation $entry
}
if ([IO.File]::Exists("$backup/restored.json")) {
    @{status='ALREADY_RESTORED'; backup=$backup} | ConvertTo-Json
    return
}
if (![IO.File]::Exists("$backup/install.json")) { throw "완료된 설치 기록이 없습니다. $(Get-ModRestoreHint)" }
$state = [IO.File]::ReadAllText("$backup/install.json",$utf8) | ConvertFrom-Json
if ($state.previous -isnot [bool] -or $state.config -isnot [bool]) { throw '설치 기록 형식이 올바르지 않습니다.' }
if ($state.previous -and ![IO.Directory]::Exists("$backup/previous")) { throw "이전 플러그인 폴더가 없습니다. $backup" }
if ($state.config -and ![IO.File]::Exists("$backup/previous.cfg")) { throw "이전 설정 파일이 없습니다. $backup" }

# Keep earlier attempts intact. A retry never overwrites the last working copy.
$attempt = [guid]::NewGuid().ToString('N')
$saved = "$backup/installed"
if ((Test-Path -LiteralPath $saved) -or (Test-Path -LiteralPath "$saved.cfg")) { $saved += "-$attempt" }
$restoreCfg = "$backup/$attempt.cfg"
$marker = "$backup/$attempt.json"
[IO.File]::WriteAllText($marker,(@{saved=[IO.Path]::GetFileName($saved)} | ConvertTo-Json),$utf8)
try {
    if ($state.config) {
        [void][IO.Directory]::CreateDirectory("$bep/config")
        Invoke-ModIo { [IO.File]::Copy("$backup/previous.cfg",$restoreCfg) }
    }
    if ($state.previous) { [void][IO.Directory]::CreateDirectory($plugins) }
    if ([IO.Directory]::Exists($target)) { Move-ModItem $target $saved -Directory }
    if ($state.previous) { Move-ModItem "$backup/previous" $target -Directory }
    if ([IO.File]::Exists($config)) { Move-ModItem $config "$saved.cfg" }
    if ($state.config) { Move-ModItem $restoreCfg $config }
    Move-ModItem $marker "$backup/restored.json"
} catch {
    Undo-ModMoves
    throw
}
@{status='RESTORED'; previous_plugin=$state.previous; backup=$backup} | ConvertTo-Json
