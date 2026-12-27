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
# Keep the live rollback and the receipt chain on the game drive.
function Get-ModArchiveKind($Folder) {
    foreach ($leaf in 'restored.json','install.json','archived.json','previous') { Assert-ModLocation "$Folder\$leaf" }
    if ($currentId -eq [IO.Path]::GetFileName($Folder)) { return 'Current' }
    if ([IO.File]::Exists("$Folder\restored.json")) { return 'Restored' }
    if ([IO.File]::Exists("$Folder\archived.json")) { return 'Archived' }
    if ($currentId -match '^[0-9a-f]{32}$' -and [IO.File]::Exists("$Folder\install.json") -and
        [IO.Directory]::Exists("$Folder\previous") -and
        ([IO.File]::ReadAllText("$Folder\install.json",$utf8) | ConvertFrom-Json).previous -eq $true) { return 'Previous' }
    return 'Keep'
}

# A private staging directory, an exact tree comparison and a final rename.
# The same inventory authenticates a later read from removable storage.
function Get-ModTree([string]$Root) {
    $map = @{}
    $dirs = [Collections.Generic.Stack[string]]::new()
    $dirs.Push('')
    while ($dirs.Count) {
        $rel = $dirs.Pop()
        $folder = [IO.DirectoryInfo]::new((Get-ModIoPath "$Root\$rel"))
        if ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "연결된 폴더는 보관할 수 없습니다. $folder" }
        foreach ($child in $folder.EnumerateFileSystemInfos()) {
            if ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "연결된 파일은 보관할 수 없습니다. $child" }
            $name = [IO.Path]::Combine($rel,$child.Name)
            if ($child -is [IO.DirectoryInfo]) { $dirs.Push($name); $map.Add($name,'dir') }
            else { $map.Add($name,(Get-ModDigest $child.FullName)) }
        }
    }
    return $map
}

function Get-ModTreeHash($Map) {
    $names = [string[]]@($Map.Keys)
    [Array]::Sort($names,[StringComparer]::Ordinal)
    $rows = foreach ($name in $names) { "$($Map[$name]) $name" }
    return [BitConverter]::ToString($hasher.ComputeHash($utf8.GetBytes(($rows -join [char]10))))
}

function Copy-ModArchive($Source,$Destination,$Map,$Digest) {
    if (Test-Path -LiteralPath $Destination) { throw "같은 이름이 이미 있습니다. $Destination" }
    $tmp = "$Destination.partial-$([guid]::NewGuid().ToString('N'))"
    [void][IO.Directory]::CreateDirectory((Get-ModIoPath $tmp))
    foreach ($name in $Map.Keys) {
        $path = Get-ModIoPath "$tmp\$name"
        if ($Map[$name] -eq 'dir') { [void][IO.Directory]::CreateDirectory($path); continue }
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
        [IO.File]::Copy((Get-ModIoPath "$Source\$name"),$path)
    }
    if ((Get-ModTreeHash (Get-ModTree $tmp)) -ne $Digest) { throw "보관본 비교 실패. 원본을 유지했습니다. $tmp" }
    Move-ModItem $tmp $Destination -Directory
}

$currentId = if ([IO.File]::Exists($receipt)) { [IO.File]::ReadAllText($receipt,$utf8).Trim() }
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
                if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                    try { Assert-ModLocation $item.FullName } catch { continue }
                }
                if ($item -is [IO.DirectoryInfo]) { $dirs.Push($item.FullName) } else { $total += $item.Length }
            }
        }
        [pscustomobject]@{Id=$folder.Name; Date=$folder.CreationTime; MiB=[Math]::Ceiling($total/1MB)
            Kind=(Get-ModArchiveKind $folder.FullName); Restored=[IO.File]::Exists("$($folder.FullName)/restored.json")}
    }
    return
}
if ($PSBoundParameters.ContainsKey('ArchiveTo')) {
    if (!$BackupId -or !$ArchiveTo) { throw '별도 보관할 백업 ID와 대상 폴더를 지정하세요.' }
    $src = [IO.Path]::GetFullPath((Join-Path $backups $BackupId))
    Assert-ModLocation $src
    $kind = Get-ModArchiveKind $src
    if ($kind -notin 'Restored','Previous') { throw '복원 완료된 백업 또는 이전 단계의 플러그인만 이동할 수 있습니다.' }
    $dest = Get-ModDirectory $ArchiveTo
    for ($node = [IO.DirectoryInfo]::new($dest); $node; $node = $node.Parent) { Assert-ModLocation $node.FullName }
    $dst = [IO.Path]::GetFullPath((Join-Path $dest $BackupId))
    if ([IO.Path]::GetDirectoryName($src) -ne $backups -or [IO.Path]::GetDirectoryName($dst) -ne $dest -or
        $dst.StartsWith("$game\",[StringComparison]::OrdinalIgnoreCase) -or (Test-Path -LiteralPath $dst)) {
        throw '게임 폴더 밖에 같은 ID가 없는 보관 폴더를 지정하세요.'
    }
    $from = $src
    $hasher = [Security.Cryptography.SHA256]::Create()
    try {
        if ($kind -eq 'Previous') {
            $from = "$src\previous"
            Assert-ModLocation "$from\installation.id"
            $prior = if ([IO.File]::Exists("$from\installation.id")) { [IO.File]::ReadAllText("$from\installation.id",$utf8).Trim() }
            [void][IO.Directory]::CreateDirectory($dst)
            $dst = "$dst\previous"
        }
        $map = Get-ModTree $from
        $digest = Get-ModTreeHash $map
        $cross = [IO.Path]::GetPathRoot($from) -ne [IO.Path]::GetPathRoot($dst)
        if ($cross) { Copy-ModArchive $from $dst $map $digest }
        if ($kind -eq 'Previous') {
            $info = @{path=$dst; digest=$digest; previous_id=$prior}
            $tmp = "$src\$([guid]::NewGuid().ToString('N')).json"
            [IO.File]::WriteAllText((Get-ModIoPath $tmp),($info | ConvertTo-Json),$utf8)
            Move-ModItem $tmp "$src\archived.json"
        }
        try {
            if (!$cross) { Move-ModItem $from $dst -Directory }
            else {
                # Detach only the selected tree. Never recurse through a link
                # or remove anything that wasn't verified on the other drive.
                $local = "$src.offload-$([guid]::NewGuid().ToString('N'))"
                Move-ModItem $from $local -Directory
                if ((Get-ModTreeHash (Get-ModTree $local)) -ne $digest) { throw '이동 중 백업 파일이 변경되었습니다.' }
            }
        } catch { Undo-ModMoves; throw }
        if ($cross) {
            try {
                foreach ($name in ($map.Keys | Sort-Object Length -Descending)) {
                    $path = Get-ModIoPath "$local\$name"
                    if ($map[$name] -eq 'dir') { [IO.Directory]::Delete($path) } else { [IO.File]::Delete($path) }
                }
                [IO.Directory]::Delete((Get-ModIoPath $local))
            } catch { Write-Warning "보관은 완료됐지만 로컬 사본 일부가 남았습니다. $local" }
        }
    } finally { $hasher.Dispose() }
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
if ([IO.File]::Exists((Get-ModIoPath "$backup/restored.json"))) {
    @{status='ALREADY_RESTORED'; backup=$backup} | ConvertTo-Json
    return
}
if (![IO.File]::Exists((Get-ModIoPath "$backup/install.json"))) { throw "완료된 설치 기록이 없습니다. $(Get-ModRestoreHint)" }
if ([IO.File]::Exists($receipt) -and [IO.File]::ReadAllText($receipt,$utf8).Trim() -ne $id) {
    throw '현재 설치와 다른 백업입니다. 가장 최근 설치부터 복원하세요.'
}
$state = [IO.File]::ReadAllText((Get-ModIoPath "$backup/install.json"),$utf8) | ConvertFrom-Json
if ($state.previous -isnot [bool] -or $state.config -isnot [bool]) { throw '설치 기록 형식이 올바르지 않습니다.' }
$index = "$backup\archived.json"
Assert-ModLocation $index
if ($state.previous -and [IO.File]::Exists($index)) {
    $info = [IO.File]::ReadAllText($index,$utf8) | ConvertFrom-Json
    $hasher = [Security.Cryptography.SHA256]::Create()
    try {
        $local = "$backup\previous"
        if (![IO.Directory]::Exists($local)) {
            $source = [string]$info.path
            if (![IO.Directory]::Exists($source)) { throw "보관 드라이브를 연결하세요. $source" }
            for ($node = [IO.DirectoryInfo]::new($source); $node; $node = $node.Parent) { Assert-ModLocation $node.FullName }
            $map = Get-ModTree $source
            if ((Get-ModTreeHash $map) -ne $info.digest) { throw "보관본이 변경되었습니다. $source" }
            Copy-ModArchive $source $local $map $info.digest
        } elseif ((Get-ModTreeHash (Get-ModTree $local)) -ne $info.digest) { throw '이전 플러그인이 보관 기록과 다릅니다.' }
    } finally { $hasher.Dispose() }
}
if ($state.previous -and ![IO.Directory]::Exists((Get-ModIoPath "$backup/previous"))) { throw "이전 플러그인 폴더가 없습니다. $backup" }
if ($state.config -and ![IO.File]::Exists((Get-ModIoPath "$backup/previous.cfg"))) { throw "이전 설정 파일이 없습니다. $backup" }

$removeLoader = $false
if ($state.loader -and !$state.previous) {
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { $removeLoader = Test-ModLoaderRestore $state.loader } finally { $hasher.Dispose() }
    if (!$removeLoader) { Write-Warning '다른 모드 또는 로더 변경이 있어 기존 BepInEx는 유지합니다.' }
}

# Keep earlier attempts intact. A retry never overwrites the last working copy.
$attempt = [guid]::NewGuid().ToString('N')
$saved = "$backup/installed"
if ((Test-Path -LiteralPath $saved) -or (Test-Path -LiteralPath "$saved.cfg")) { $saved += "-$attempt" }
$restoreCfg = Get-ModIoPath "$backup/$attempt.cfg"
$marker = Get-ModIoPath "$backup/$attempt.json"
[IO.File]::WriteAllText($marker,(@{saved=[IO.Path]::GetFileName($saved)} | ConvertTo-Json),$utf8)
try {
    if (Get-Process -Name monster_musume_tdx -ErrorAction SilentlyContinue) { throw '게임을 완전히 종료하세요.' }
    if ($state.config) {
        [void](Invoke-ModIo { [IO.Directory]::CreateDirectory("$bep/config") })
        Invoke-ModIo { [IO.File]::Copy((Get-ModIoPath "$backup/previous.cfg"),$restoreCfg) }
    }
    if ($state.previous) { [void](Invoke-ModIo { [IO.Directory]::CreateDirectory($plugins) }) }
    if ([IO.Directory]::Exists($target)) { Move-ModItem $target $saved -Directory }
    if ($state.previous) { Move-ModItem "$backup/previous" $target -Directory }
    if ([IO.File]::Exists($config)) { Move-ModItem $config "$saved.cfg" }
    if ($state.config) { Move-ModItem $restoreCfg $config }
    if ($removeLoader) {
        $store = "$backup/l-$($attempt.Substring(0,16))"
        [void](Invoke-ModIo { [IO.Directory]::CreateDirectory((Get-ModIoPath "$store/BepInEx")) })
        foreach ($part in $loaderParts) {
            if (!(Test-Path -LiteralPath "$game/$part")) { continue }
            Move-ModItem "$game/$part" "$store/$part" -Directory:([IO.Directory]::Exists("$game/$part"))
        }
    }
    Move-ModItem $marker "$backup/restored.json"
} catch {
    Undo-ModMoves
    throw
}
@{status='RESTORED'; loader_removed=$removeLoader; previous_plugin=$state.previous; backup=$backup} | ConvertTo-Json
