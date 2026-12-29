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
function Get-ModTree([string]$Root,[switch]$MetadataOnly,[int]$Start=0,[int]$Span=25) {
    $map = @{}
    $dirs = [Collections.Generic.Stack[string]]::new()
    $dirs.Push('')
    while ($dirs.Count) {
        $rel = $dirs.Pop()
        $folder = [IO.DirectoryInfo]::new((Get-ModIoPath "$Root\$rel" -Extended))
        if ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint) { Assert-ModReparse $folder.FullName }
        foreach ($child in $folder.EnumerateFileSystemInfos()) {
            if ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) { Assert-ModReparse $child.FullName }
            $name = [IO.Path]::Combine($rel,$child.Name)
            if ($child -is [IO.DirectoryInfo]) { $dirs.Push($name) }
            if ($MetadataOnly) { continue }
            $map.Add($name,$child)
        }
    }
    if ($MetadataOnly) { return }
    $phase = switch ($Start) {
        50 { '복사본 무결성 확인' }
        75 { '삭제 전 원본 변경 확인' }
        default { '원본 파일 확인' }
    }
    $i = 0
    foreach ($name in @($map.Keys)) {
        if (($i++ % 100) -eq 0) {
            Write-Progress -Activity '백업' -Status $phase -PercentComplete ($Start + $Span * $i / $map.Count)
        }
        $item = $map[$name]
        if ($item -is [IO.DirectoryInfo]) { $map[$name] = 'dir' }
        else {
            try { $map[$name] = Get-ModDigest $item.FullName }
            catch { throw "백업 파일을 읽지 못했습니다. 드라이브 연결, 동기화 및 파일 잠금을 확인하세요. $($item.FullName) / $_" }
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

# Only remove known entries in this invocation's private copy or detached tree.
function Clear-ModTransfer($Folder,$Map) {
    if (!$Folder -or ![IO.Directory]::Exists((Get-ModIoPath $Folder))) { return }
    try {
        if ($Folder -notmatch '\.(partial|offload)-[a-f0-9]{32}$') { throw '알 수 없는 임시 경로' }
        Get-ModTree $Folder -MetadataOnly
        foreach ($name in ($Map.Keys | Sort-Object Length -Descending)) {
            $path = Get-ModIoPath "$Folder\$name"
            if ($Map[$name] -eq 'dir') {
                if ([IO.Directory]::Exists($path)) { Invoke-ModIo { [IO.Directory]::Delete($path) } }
            } elseif ([IO.File]::Exists($path)) { Invoke-ModIo { [IO.File]::Delete($path) } }
        }
        Invoke-ModIo { [IO.Directory]::Delete((Get-ModIoPath $Folder)) }
    } catch { Write-Warning "임시 사본을 모두 정리하지 못했습니다. $Folder / $_" }
}

function New-ModArchiveCopy($Source,$Destination,$Map,$Digest) {
    if (Test-Path -LiteralPath $Destination) { throw "같은 이름이 이미 있습니다. $Destination" }
    $tmp = "$Destination.partial-$([guid]::NewGuid().ToString('N'))"
    try {
        [void](Invoke-ModIo { [IO.Directory]::CreateDirectory((Get-ModIoPath $tmp)) })
        $i = 0
        foreach ($name in $Map.Keys) {
            if (($i++ % 100) -eq 0) {
                Write-Progress -Activity '백업' -Status '파일 복사' -PercentComplete (25 + 25 * $i / $Map.Count)
            }
            $path = Get-ModIoPath "$tmp\$name"
            if ($Map[$name] -eq 'dir') {
                [void](Invoke-ModIo { [IO.Directory]::CreateDirectory($path) })
                continue
            }
            [void](Invoke-ModIo { [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path)) })
            Invoke-ModIo { [IO.File]::Copy((Get-ModIoPath "$Source\$name"),$path) }
        }
        if ((Get-ModTreeHash (Get-ModTree $tmp -Start 50)) -ne $Digest) { throw '보관본 비교 실패' }
        return $tmp
    } catch {
        Clear-ModTransfer $tmp $Map
        throw "백업 복사에 실패했습니다. 원본을 유지했습니다. 드라이브 연결, 동기화와 여유 공간을 확인하세요. $Destination / $_"
    }
}

$currentId = if ([IO.File]::Exists($receipt)) { [IO.File]::ReadAllText($receipt,$utf8).Trim() }
if ($ListBackups) {
    if ($BackupId -or $ArchiveTo) { throw '목록 조회는 단독으로 실행하세요.' }
    if (![IO.Directory]::Exists($backups)) { return }
    foreach ($folder in Get-ChildItem -LiteralPath $backups -Directory | Sort-Object CreationTime -Descending) {
        if ($folder.Name -notmatch '^[0-9a-f]{32}$' -or $folder.LinkType) { continue }
        $total = [long]0
        $dirs = [Collections.Generic.Stack[string]]::new()
        $dirs.Push((Get-ModIoPath $folder.FullName -Extended))
        while ($dirs.Count) {
            foreach ($item in [IO.DirectoryInfo]::new($dirs.Pop()).EnumerateFileSystemInfos()) {
                if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                    try { Assert-ModReparse $item.FullName } catch { continue }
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
    if ([IO.Path]::GetDirectoryName($src) -ne $backups -or [IO.Path]::GetDirectoryName($dst) -ne $dest) { throw "보관 경로를 확인하세요. $dst" }
    if ($dst.StartsWith("$game\",[StringComparison]::OrdinalIgnoreCase)) { throw "게임 폴더 밖의 보관 위치를 선택하세요. $dest" }
    if (Test-Path -LiteralPath $dst) { throw "같은 ID의 백업이 있습니다. 다른 폴더를 선택하세요. $dst" }
    $cross = [IO.Path]::GetPathRoot($src) -ne [IO.Path]::GetPathRoot($dst)
    if (!$cross -and $kind -eq 'Restored') {
        Get-ModTree $src -MetadataOnly
        Move-ModItem $src $dst -Directory
        @{status='ARCHIVED'; backup=$dst} | ConvertTo-Json
        return
    }
    $from = $src
    $container = $null
    $copy = $null
    $tmp = $null
    $hasher = [Security.Cryptography.SHA256]::Create()
    try {
        if ($kind -eq 'Previous') {
            $from = "$src\previous"
            Assert-ModLocation "$from\installation.id"
            $prior = if ([IO.File]::Exists("$from\installation.id")) { [IO.File]::ReadAllText("$from\installation.id",$utf8).Trim() }
        }
        $map = Get-ModTree $from
        $digest = Get-ModTreeHash $map
        if ($kind -eq 'Previous') {
            [void](Invoke-ModIo { [IO.Directory]::CreateDirectory((Get-ModIoPath $dst)) })
            $container = $dst
            $dst = "$dst\previous"
        }
        if ($cross) {
            $copy = New-ModArchiveCopy $from $dst $map $digest
            # Publish the verified copy before detaching the local original.
            Move-ModItem $copy $dst -Directory
        }
        if ($kind -eq 'Previous') {
            $info = @{path=$dst; digest=$digest; previous_id=$prior}
            $tmp = "$src\$([guid]::NewGuid().ToString('N')).json"
            [IO.File]::WriteAllText((Get-ModIoPath $tmp),($info | ConvertTo-Json),$utf8)
            Move-ModItem $tmp "$src\archived.json"
        }
        if ($cross) {
            $local = "$src.offload-$([guid]::NewGuid().ToString('N'))"
            Move-ModItem $from $local -Directory
            if ((Get-ModTreeHash (Get-ModTree $local -Start 75)) -ne $digest) { throw '이동 중 백업 파일이 변경되었습니다.' }
        } else { Move-ModItem $from $dst -Directory }
    } catch {
        Undo-ModMoves
        if ($copy -and [IO.Directory]::Exists((Get-ModIoPath $from))) { Clear-ModTransfer $copy $map }
        if ($tmp) { try { [IO.File]::Delete((Get-ModIoPath $tmp)) } catch { Write-Warning "임시 기록을 확인하세요. $tmp" } }
        if ($container) {
            try { [IO.Directory]::Delete((Get-ModIoPath $container)) } catch { Write-Warning "남은 보관 폴더를 확인하세요. $container" }
        }
        throw
    } finally { $hasher.Dispose() }
    if ($cross) { Clear-ModTransfer $local $map }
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
            $copy = New-ModArchiveCopy $source $local $map $info.digest
            # A verified cache survives a later plugin/config rollback. Recheck
            # it against archived.json on retry, even if the drive is offline.
            try { Move-ModItem $copy $local -Directory -Rollback }
            catch { Clear-ModTransfer $copy $map; throw }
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
try {
    [IO.File]::WriteAllText($marker,(@{saved=[IO.Path]::GetFileName($saved)} | ConvertTo-Json),$utf8)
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
    foreach ($file in $marker,$restoreCfg) {
        try { [IO.File]::Delete($file) } catch { Write-Warning "임시 복원 기록을 확인하세요. $file" }
    }
    throw
}
@{status='RESTORED'; loader_removed=$removeLoader; previous_plugin=$state.previous; backup=$backup} | ConvertTo-Json
