#requires -Version 5.1
# Shared by the Windows PowerShell and pwsh entry points. Keep this script UTF-8 with BOM.
$utf8 = [Text.UTF8Encoding]::new($false, $true)
$undo = [Collections.Generic.Stack[object]]::new()

function Get-ModDirectory([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item -isnot [IO.DirectoryInfo]) { throw "폴더를 지정하세요. $Path" }
    return $item.FullName.TrimEnd('\')
}

function Assert-ModLocation([string]$Path) {
    # Check the actual kind, not just ReparsePoint (also used by cloud placeholders).
    try { $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException] { return }
    if ($item -and ($item.LinkType -eq 'Junction' -or $item.LinkType -eq 'SymbolicLink')) {
        throw "연결된 설치 경로를 사용할 수 없습니다. $Path"
    }
}

function Assert-ModSource([string]$Root) {
    $rootPath = $Root.TrimEnd('\') + '\'
    if ($rootPath -eq "$game\" -or $rootPath.StartsWith("$bep\", [StringComparison]::OrdinalIgnoreCase) -or
        "$game\".StartsWith($rootPath + 'payload\', [StringComparison]::OrdinalIgnoreCase)) {
        throw '게임 폴더나 BepInEx에 직접 풀지 마세요. 압축을 별도 폴더에 풀고 실행하세요.'
    }
}

function Get-ModIoPath([string]$Path) {
    # Only pass extended absolute paths to System.IO, never to a PS provider.
    $full = [IO.Path]::GetFullPath($Path)
    if ($full.Length -lt 248 -or $full.StartsWith('\\?\')) { return $full }
    if ($full.StartsWith('\\')) { return '\\?\UNC\' + $full.Substring(2) }
    return '\\?\' + $full
}

function Invoke-ModIo([scriptblock]$Action) {
    for ($attempt = 0; ; $attempt++) {
        try { & $Action; return }
        catch {
            $cause = $_.Exception.GetBaseException()
            $code = $cause.HResult -band 65535
            if ($code -notin 5,32,33) { throw }
            if ($attempt -ge 4) { throw "접근 권한 또는 파일 잠금 오류. 게임과 편집기를 종료하고 쓰기 권한을 확인하세요. $($cause.Message)" }
            Start-Sleep -Milliseconds (100 -shl $attempt)
        }
    }
}

function Move-ModItem([string]$From, [string]$To, [switch]$Directory, [switch]$Rollback) {
    $src = Get-ModIoPath $From
    $dst = Get-ModIoPath $To
    if ($Directory) { Invoke-ModIo { [IO.Directory]::Move($src, $dst) } }
    else { Invoke-ModIo { [IO.File]::Move($src, $dst) } }
    if (!$Rollback) { $undo.Push(@{From=$To; To=$From; Directory=$Directory.IsPresent}) }
}

function Undo-ModMoves {
    while ($undo.Count) {
        $move = $undo.Pop()
        try { Move-ModItem @move -Rollback }
        catch { Write-Warning "자동 복구 실패. $($move.From) -> $($move.To) / $_" }
    }
}

function Resolve-ModGame([string]$Path) {
    $seen = @{}
    while ($true) {
        try { $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop }
        catch { throw "게임 경로 또는 연결 대상이 없습니다. -GameDir을 확인하세요. $Path" }
        if ($seen.ContainsKey($item.FullName)) { throw "순환 연결된 게임 경로입니다. $Path" }
        $seen[$item.FullName] = $true
        if ($item.LinkType -notin 'Junction','SymbolicLink') { return Get-ModDirectory $item.FullName }
        $dest = @($item.Target)
        if ($dest.Count -ne 1 -or !$dest[0]) { throw "게임 폴더 연결 대상을 확인하세요. $Path" }
        $Path = [string]$dest[0]
        if ($Path.StartsWith('\??\') -or $Path.StartsWith('\\?\')) {
            $Path = $Path.Substring(4)
            if ($Path.StartsWith('UNC\')) { $Path = '\\' + $Path.Substring(4) }
        }
        if (![IO.Path]::IsPathRooted($Path)) { $Path = [IO.Path]::GetFullPath([IO.Path]::Combine($item.Parent.FullName,$Path)) }
    }
}

function Read-ModConfig([string]$Path) {
    $bytes = Invoke-ModIo { ,([IO.File]::ReadAllBytes($Path)) }
    $encoding = $utf8
    $offset = 0
    $bom = [BitConverter]::ToString($bytes,0,[Math]::Min(4,$bytes.Length))
    if ($bom -like 'EF-BB-BF*') { $offset = 3 }
    elseif ($bom -like 'FF-FE*' -or $bom -like 'FE-FF*') {
        $encoding = [Text.UnicodeEncoding]::new(($bom -like 'FE-FF*'),$false,$true)
        $offset = 2
    }
    try {
        $text = $encoding.GetString($bytes,$offset,$bytes.Length-$offset)
        if ($text.Contains([char]0)) { throw 'NUL' }
    } catch { throw "설정 파일의 인코딩을 확인할 수 없습니다. 원본을 보관하고 UTF-8로 다시 저장한 뒤 재시도하세요. $Path" }
    $reader = [IO.StringReader]::new($text)
    try { while ($null -ne ($row = $reader.ReadLine())) { $row } } finally { $reader.Dispose() }
}

function Get-ModDigest([string]$Path) {
    if (![IO.File]::Exists($Path)) { throw "파일 누락. ZIP 전체 압축 해제와 백신 격리 내역을 확인하세요. $Path" }
    $stream = Invoke-ModIo { [IO.File]::OpenRead($Path) }
    try { return [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-','') }
    finally { $stream.Dispose() }
}

$game = Resolve-ModGame $GameDir
$bep = Join-Path $game 'BepInEx'
$plugins = Join-Path $bep 'plugins'
$target = Join-Path $plugins 'MonmusuMod'
$config = Join-Path $bep 'config\kekwkekw.monmusu.ko.cfg'
$backups = Join-Path $bep 'MonmusuMod-backups'
$receipt = Join-Path $target 'installation.id'
if (!(Test-Path -LiteralPath "$game/monster_musume_tdx.exe" -PathType Leaf)) {
    throw 'monster_musume_tdx.exe가 있는 몬타디 게임 폴더를 지정하세요.'
}
if (![IO.Directory]::Exists($bep)) { throw 'BepInEx 6 IL2CPP를 먼저 설치하세요.' }
if (Get-Process -Name monster_musume_tdx -ErrorAction SilentlyContinue) { throw '게임을 완전히 종료한 뒤 다시 실행하세요.' }
foreach ($entry in @($game,$bep,$plugins,$target,$receipt,"$bep/config",$config,$backups)) {
    Assert-ModLocation $entry
}
