#requires -Version 5.1
# Shared by the Windows PowerShell and pwsh entry points. Keep this script UTF-8 with BOM.
$utf8 = [Text.UTF8Encoding]::new($false, $true)
$undo = [Collections.Generic.Stack[object]]::new()

function Get-ModDirectory([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item -isnot [IO.DirectoryInfo]) { throw "폴더를 지정하세요. $Path" }
    return $item.FullName.TrimEnd('\')
}

function Assert-ModReparse([string]$Path) {
    # FindFirstFile reports the tag of the entry itself. Name-surrogates redirect
    # a path. Cloud placeholders and compressed data need not redirect it.
    if (!('MonmusuSetup.Reparse' -as [type])) {
        try {
            Add-Type -ErrorAction Stop -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
namespace MonmusuSetup {
    public static class Reparse {
        [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
        struct FindData {
            public uint attributes;
            public System.Runtime.InteropServices.ComTypes.FILETIME creation, access, write;
            public uint high, low, tag, reserved;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst=260)] public string name;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst=14)] public string alternate;
        }
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern IntPtr FindFirstFile(string path, out FindData data);
        [DllImport("kernel32.dll")] static extern bool FindClose(IntPtr handle);
        public static bool Redirects(string path) {
            FindData data;
            var handle = FindFirstFile(path, out data);
            if (handle == new IntPtr(-1)) throw new Win32Exception();
            try {
                if (data.tag == 0) throw new InvalidOperationException("Missing reparse tag");
                return (data.tag & 0x20000000) != 0;
            } finally { FindClose(handle); }
        }
    }
}
'@
        } catch { throw "파일 연결 검사 도우미를 불러오지 못했습니다. 동봉 Setup.exe로 다시 시도하세요. $Path / $_" }
    }
    try { $link = [MonmusuSetup.Reparse]::Redirects((Get-ModIoPath $Path -Extended).TrimEnd('\')) }
    catch { throw "경로 연결 상태를 확인할 수 없습니다. $Path / $_" }
    if ($link) { throw "연결된 설치 경로를 사용할 수 없습니다. $Path" }
}

function Assert-ModLocation([string]$Path) {
    $io = Get-ModIoPath $Path
    try { $attr = [IO.File]::GetAttributes($io) }
    catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { return }
    if ($attr -band [IO.FileAttributes]::ReparsePoint) { Assert-ModReparse $io }
}

function Assert-ModSource([string]$Root) {
    $rootPath = $Root.TrimEnd('\') + '\'
    if ($rootPath -eq "$game\" -or $rootPath.StartsWith("$bep\", [StringComparison]::OrdinalIgnoreCase) -or
        "$game\".StartsWith($rootPath + 'payload\', [StringComparison]::OrdinalIgnoreCase)) {
        throw '게임 폴더나 BepInEx에 직접 풀지 마세요. 압축을 별도 폴더에 풀고 실행하세요.'
    }
}

function Get-ModIoPath([string]$Path,[switch]$Extended) {
    # Only pass extended absolute paths to System.IO, never to a PS provider.
    # Framework can reject a long absolute path before the prefix is added.
    # Prefix only canonical components. Leave . and .. to normal resolution.
    $path = $Path.Replace('/','\')
    if ($path.StartsWith('\\?\')) { return $path }
    if ($path.Length -ge 248 -and $path -match '^(?:[a-z]:\\|\\\\[^\\]+\\[^\\]+\\)' -and
        $path -notmatch '(^|\\)\.{1,2}(\\|$)|[. ](\\|$)') {
        if ($path.StartsWith('\\')) { return '\\?\UNC\' + $path.Substring(2) }
        return '\\?\' + $path
    }
    $full = [IO.Path]::GetFullPath($path)
    if ((!$Extended -and $full.Length -lt 248) -or $full.StartsWith('\\?\')) { return $full }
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
    $extended = $From.StartsWith('\\?\') -or $To.StartsWith('\\?\') -or $From.Length -ge 248 -or $To.Length -ge 248
    $src = Get-ModIoPath $From -Extended:$extended
    $dst = Get-ModIoPath $To -Extended:$extended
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
    $Path = Get-ModIoPath $Path
    if (![IO.File]::Exists($Path)) { throw "파일을 찾을 수 없습니다. 경로와 드라이브 연결 또는 백신 격리 내역을 확인하세요. $Path" }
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
if (Get-Process -Name monster_musume_tdx -ErrorAction SilentlyContinue) { throw '게임을 완전히 종료한 뒤 다시 실행하세요.' }
foreach ($entry in @($game,$bep,$plugins,$target,$receipt,"$bep/config",$config,$backups)) {
    Assert-ModLocation $entry
}

# Only these entries can be owned by a fresh installation. The original
# distribution's generic changelog stays in the archive, outside the game.
$loaderParts = @('BepInEx/core','dotnet','.doorstop_version','doorstop_config.ini','winhttp.dll')

# An update points back to the original installation. Older receipts only
# have the previous plugin's installation.id. Never infer ownership by date.
function Get-ModOrigin {
    if (![IO.File]::Exists($receipt)) { return }
    $cursor = [IO.File]::ReadAllText($receipt,$utf8).Trim()
    $visited = @{}
    while ($cursor -match '^[a-f0-9]{32}$' -and !$visited.ContainsKey($cursor)) {
        $visited[$cursor] = $true
        $base = "$backups\$cursor"
        foreach ($p in $base,"$base\install.json","$base\restored.json") { Assert-ModLocation $p }
        $log = Get-ModIoPath "$base\install.json"
        if (![IO.File]::Exists($log) -or [IO.File]::Exists((Get-ModIoPath "$base\restored.json"))) { return }
        $record = [IO.File]::ReadAllText($log,$utf8) | ConvertFrom-Json
        if ($record.loader -and $record.previous -eq $false) {
            return @{id=$cursor; files=$record.loader; version=$record.version}
        }
        if (!$record.previous) { return }
        # Windows PowerShell 5.1 wrote {} for an absent owner in older receipts.
        if ($record.loader_origin -is [string] -and $record.loader_origin -match '^[a-f0-9]{32}$') {
            $cursor = $record.loader_origin
            continue
        }
        Assert-ModLocation "$base\archived.json"
        if ([IO.File]::Exists((Get-ModIoPath "$base\archived.json"))) {
            $cursor = ([IO.File]::ReadAllText((Get-ModIoPath "$base\archived.json"),$utf8) | ConvertFrom-Json).previous_id
            continue
        }
        Assert-ModLocation "$base\previous"
        Assert-ModLocation "$base\previous\installation.id"
        $prior = Get-ModIoPath "$base\previous\installation.id"
        if (![IO.File]::Exists($prior)) { return }
        $cursor = [IO.File]::ReadAllText($prior,$utf8).Trim()
    }
}

# Inspect headers and section bounds without loading any code.
function Test-ModBinary([string]$Path) {
    $file = Get-ModIoPath $Path
    if (![IO.File]::Exists($file)) { return $false }
    $r = [IO.BinaryReader]::new((Invoke-ModIo { [IO.File]::OpenRead($file) }))
    try {
        $s = $r.BaseStream
        if ($s.Length -lt 64 -or $r.ReadUInt16() -ne 0x5a4d) { return $false }
        $s.Position = 60
        [long]$pe = $r.ReadUInt32()
        if ($pe -lt 64 -or $pe + 24 -gt $s.Length) { return $false }
        $s.Position = $pe
        if ($r.ReadUInt32() -ne 0x4550) { return $false }
        $s.Position = $pe + 6
        $count = $r.ReadUInt16()
        $s.Position = $pe + 20
        $table = $pe + 24 + $r.ReadUInt16()
        if (!$count -or $table + 40*$count -gt $s.Length) { return $false }
        $s.Position = $pe + 24
        if ($r.ReadUInt16() -notin 0x10b,0x20b) { return $false }
        for ($i=0; $i -lt $count; $i++) {
            $s.Position = $table + 40*$i + 16
            [long]$bytes = $r.ReadUInt32()
            if ($bytes -and $bytes + $r.ReadUInt32() -gt $s.Length) { return $false }
        }
        return $true
    } finally { $r.Dispose() }
}

function Get-ModIniProblem($Paths) {
    if (![IO.File]::Exists("$game/doorstop_config.ini")) { return 'doorstop_config.ini' }
    $ini = @{}
    $section = ''
    foreach ($line in [IO.File]::ReadAllLines("$game/doorstop_config.ini")) {
        if ($line -match '^\s*\[([^\]]+)\]') { $section = $Matches[1].Trim() }
        elseif ($line -match '^\s*(\w+)\s*=(.*)$') {
            $key = "$section.$($Matches[1])"
            if (!$ini.ContainsKey($key)) { $ini[$key] = $Matches[2].Trim().Trim('"',"'") }
        }
    }
    if ($ini.ContainsKey('General.enabled') -and $ini['General.enabled'] -notin 'true','1') { return 'Doorstop 비활성화' }
    foreach ($key in 'General.target_assembly','Il2Cpp.coreclr_path','Il2Cpp.corlib_dir') {
        if (!$ini[$key]) { return "doorstop_config.ini ($key 누락)" }
        try {
            $location = [IO.Path]::Combine($game,$ini[$key])
            if ($key -eq 'Il2Cpp.corlib_dir') { $location = "$location/System.Private.CoreLib.dll" }
            $Paths[$key] = [IO.Path]::GetFullPath($location)
        } catch { return "doorstop_config.ini ($key 경로 오류)" }
    }
}

$standardPaths = @{
    'General.target_assembly' = 'BepInEx\core\BepInEx.Unity.IL2CPP.dll'
    'Il2Cpp.coreclr_path' = 'dotnet\coreclr.dll'
    'Il2Cpp.corlib_dir' = 'dotnet\System.Private.CoreLib.dll'
}
function Get-ModRuntimeProblem {
    $paths = @{'BepInEx.Core.dll'="$bep/core/BepInEx.Core.dll"}
    $invalid = Get-ModIniProblem $paths
    if ($invalid) { return $invalid }
    if (!(Test-ModBinary "$game/winhttp.dll") -and !(Test-ModBinary "$game/version.dll")) { return 'winhttp.dll / version.dll' }
    foreach ($key in $paths.Keys) {
        if (!(Test-ModBinary $paths[$key])) { return "$key ($($paths[$key]))" }
    }
}

function Get-ModSharedEntry {
    if (Test-Path -LiteralPath "$game/version.dll") { return 'version.dll' }
    foreach ($dir in @($plugins,"$bep/patchers")) {
        Assert-ModLocation $dir
        if (![IO.Directory]::Exists($dir)) { continue }
        foreach ($entry in [IO.Directory]::EnumerateFileSystemEntries($dir)) {
            $name = [IO.Path]::GetFileName($entry)
            $readme = $dir -eq $plugins -and $name -in 'README (AutoTranslator).md','README.md'
            if (($readme -or $name -in 'desktop.ini','Thumbs.db') -and [IO.File]::Exists($entry)) {
                if ([IO.File]::GetAttributes($entry) -band [IO.FileAttributes]::ReparsePoint) {
                    try { Assert-ModReparse $entry } catch { return $entry }
                }
                continue
            }
            if ($entry -ne $target) { return $entry }
        }
    }
}

function Test-ModExclusive { return !(Get-ModSharedEntry) }

function Get-ModLoaderMode([hashtable]$Details = @{}) {
    $found = $false
    foreach ($part in $loaderParts + @('version.dll','BepInEx/patchers','BepInEx/plugins/MonmusuMod')) {
        Assert-ModLocation "$game/$part"
        if ($part -ne 'BepInEx/patchers' -and (Test-Path -LiteralPath "$game/$part")) { $found = $true }
    }
    if (!$found) { return 'new' }
    $reason = Get-ModRuntimeProblem
    if ($origin) {
        # Full inventories are reserved for repair and removal.
        $paths = @{}
        $null = Get-ModIniProblem $paths
        $custom = if ([IO.File]::Exists("$game/version.dll")) { 'version.dll' }
        foreach ($key in $paths.Keys) {
            if ($paths[$key] -ne (Join-Path $game $standardPaths[$key])) { $custom = $paths[$key] }
        }
        $hasher = [Security.Cryptography.SHA256]::Create()
        try {
            foreach ($name in 'BepInEx\core\BepInEx.Core.dll',$standardPaths['General.target_assembly'],'winhttp.dll') {
                $file = Join-Path $game $name
                if ((Test-ModBinary $file) -and (Get-ModDigest $file) -ne $origin.files.PSObject.Properties[$name].Value) { $custom = $name }
            }
        } finally { $hasher.Dispose() }
        if ($custom) {
            if (!$reason) {
                Write-Warning '사용자가 변경한 로더를 유지합니다. 로더 업데이트와 복구는 별도로 진행하세요.'
                return 'existing'
            }
        } else {
            if (!$reason) {
                foreach ($item in $origin.files.PSObject.Properties) {
                    # Documentation is optional at startup. Keep the original
                    # inventory intact for actual repair and loader removal.
                    if ($item.Name -in 'BepInEx\core\BepInEx.Core.xml','BepInEx\core\BepInEx.Unity.Common.xml',
                        'BepInEx\core\BepInEx.Preloader.Core.xml','BepInEx\core\BepInEx.Unity.IL2CPP.xml') { continue }
                    $file = [IO.FileInfo]::new((Get-ModIoPath "$game\$($item.Name)"))
                    if (!$file.Exists -or (($file.Extension -eq '.dll' -or $item.Name -eq '.doorstop_version') -and !$file.Length)) {
                        $reason = $item.Name
                        break
                    }
                }
            }
            if ($reason) {
                $shared = Get-ModSharedEntry
                if (!$shared) { $Details.reason = $reason; return 'repair' }
            }
        }
    }
    if ($reason) {
        $detail = if (!$origin) { '외부 로더이거나 최초 설치 기록을 확인할 수 없습니다.' }
            elseif ($custom) { "사용자 지정 로더 또는 경로가 있습니다. $custom" }
            else { "공유 로더로 판단한 항목을 확인하세요. $shared" }
        throw "기존 로더를 확인하세요. $reason 항목에 문제가 있습니다. $detail 기존 로더를 덮어쓰지 않았습니다."
    }
    return 'existing'
}

function Expand-ModLoader([string]$Archive,[string]$Folder) {
    Assert-ModLocation $Archive
    if ((Get-ModDigest $Archive) -ne 'f9d128e162269579b67e91a4923764f3d54fa8c8162a238ce6657d704084334c') {
        throw '동봉된 BepInEx 파일이 다릅니다. 설치 ZIP 전체를 다시 풀어 주세요.'
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = Invoke-ModIo { [IO.Compression.ZipFile]::OpenRead($Archive) }
    try {
        foreach ($entry in $zip.Entries) {
            $rel = $entry.FullName.Replace('/','\')
            if (!$rel -or $rel -match '(^\\|:|\\\\|(^|\\)\.{1,2}(\\|$)|[. ](\\|$))') { throw '로더 ZIP 경로 오류' }
            if (!$entry.Name) { continue }
            $dest = Get-ModIoPath "$Folder\$rel"
            $parent = [IO.Path]::GetDirectoryName($dest)
            [void](Invoke-ModIo { [IO.Directory]::CreateDirectory($parent) })
            $inputStream = $entry.Open()
            try {
                $output = Invoke-ModIo { [IO.File]::Open($dest,'CreateNew','Write','None') }
                try { $inputStream.CopyTo($output) } finally { $output.Dispose() }
            } finally { $inputStream.Dispose() }
        }
    } finally { $zip.Dispose() }
}

function Get-ModLoaderInventory([string]$Root,[switch]$AllowMissing) {
    $items = @{}
    $stack = [Collections.Generic.Stack[string]]::new()
    foreach ($part in $loaderParts) {
        $relative = $part.Replace('/','\')
        if ($AllowMissing -and !(Test-Path -LiteralPath "$Root\$relative")) { continue }
        $stack.Push($relative)
    }
    while ($stack.Count) {
        $rel = $stack.Pop()
        $path = Get-ModIoPath "$Root\$rel"
        $attr = [IO.File]::GetAttributes($path)
        if ($attr -band [IO.FileAttributes]::ReparsePoint) { Assert-ModReparse $path }
        if ($attr -band [IO.FileAttributes]::Directory) {
            foreach ($item in [IO.Directory]::EnumerateFileSystemEntries($path)) {
                $stack.Push([IO.Path]::Combine($rel,[IO.Path]::GetFileName($item)))
            }
        } else { $items.Add($rel, (Get-ModDigest $path)) }
    }
    return $items
}

function Test-ModLoaderRestore($Recorded,[switch]$RequireAll) {
    if (!$Recorded) { return $false }
    try {
        if (!(Test-ModExclusive)) { return $false }
        $current = Get-ModLoaderInventory $game -AllowMissing
        if ($RequireAll -and $current.Count -ne @($Recorded.PSObject.Properties).Count) { return $false }
        foreach ($key in $current.Keys) {
            if ($Recorded.PSObject.Properties[$key].Value -ne $current[$key]) { return $false }
        }
        return $true
    } catch { return $false }
}

# A repair never advances installation.id. Failed changes use the same undo
# stack as installation. A later plugin rollback keeps the repaired loader.
function Repair-ModLoader([string]$Stage) {
    $expected = Get-ModLoaderInventory $Stage
    $version = if ($origin.version -match '^\d+\.\d+\.\d+$') { " (MonmusuMod $($origin.version))" }
    $mismatch = "동봉 로더가 다릅니다. 처음 설치한 버전의 ZIP${version}으로 복구하세요."
    if ($expected.Count -ne @($origin.files.PSObject.Properties).Count) { throw $mismatch }
    foreach ($key in $expected.Keys) {
        if ($origin.files.PSObject.Properties[$key].Value -ne $expected[$key]) { throw $mismatch }
    }
    $current = Get-ModLoaderInventory $game -AllowMissing
    foreach ($key in $current.Keys) {
        if (!$expected.ContainsKey($key)) { throw "다른 로더 파일이 있어 중단했습니다. $key" }
    }
    # Compare with the pre-repair bytes, never relax the removal receipt.
    $ini = 'doorstop_config.ini'
    $paths = @{}
    if (!(Get-ModIniProblem $paths)) { $expected[$ini] = $current[$ini] }
    $emptyHash = [BitConverter]::ToString($hasher.ComputeHash([byte[]]@())).Replace('-','')
    foreach ($key in $current.Keys) {
        # Only the empty version marker is safe to replace. Preserve nonempty edits.
        if ($key -eq '.doorstop_version' -and $current[$key] -eq $emptyHash) { continue }
        if ($key -ne $ini -and $current[$key] -ne $expected[$key] -and
            ($key -notlike '*.dll' -or (Test-ModBinary "$game\$key"))) {
            throw "변경된 로더 파일을 보존했습니다. 기존 로더 구성을 확인하세요. $key"
        }
    }
    $changes = @($expected.Keys | Where-Object { $current[$_] -ne $expected[$_] } | Sort-Object)
    if (!$changes.Count -or !(Test-ModExclusive)) { throw '로더 상태가 바뀌었습니다. 다시 확인하세요.' }
    $store = "$backups\$($origin.id)\r-$([guid]::NewGuid().ToString('N').Substring(0,16))"
    $record = @{loader_origin=$origin.id; loader_repair=$changes; missing=@($changes | Where-Object { !$current.ContainsKey($_) })}
    [void](Invoke-ModIo { [IO.Directory]::CreateDirectory((Get-ModIoPath $store)) })
    [IO.File]::WriteAllText((Get-ModIoPath "$store\pending.json"),($record | ConvertTo-Json),$utf8)
    if (Get-Process -Name monster_musume_tdx -ErrorAction SilentlyContinue) { throw '게임을 완전히 종료하세요.' }
    foreach ($key in $changes) {
        $dest = "$game\$key"
        $saved = "$store\$key"
        if ($current.ContainsKey($key)) {
            [void](Invoke-ModIo { [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName((Get-ModIoPath $saved))) })
            Move-ModItem $dest $saved
        }
        [void](Invoke-ModIo { [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName((Get-ModIoPath $dest))) })
        Move-ModItem "$Stage\$key" $dest
    }
    $problem = Get-ModRuntimeProblem
    if (!$problem) {
        $shared = Get-ModSharedEntry
        if ($shared) { throw "복구 중 다른 로더 항목이 발견되었습니다. $shared" }
        $after = Get-ModLoaderInventory $game -AllowMissing
        foreach ($key in $expected.Keys) {
            if ($expected[$key] -ne $after[$key]) { $problem = $key; break }
        }
        foreach ($key in $after.Keys) {
            if (!$expected.ContainsKey($key)) { throw "복구 중 새 파일이 발견되었습니다. $key" }
        }
    }
    if ($problem) { throw "복구 파일 확인 실패. $problem 항목의 상태와 백신 격리 내역을 확인하세요." }
    Move-ModItem "$store\pending.json" "$store\loader_repair.json"
    @{status='REPAIRED'; loader_origin=$origin.id; backup=$store; files=$changes.Count} | ConvertTo-Json
}
