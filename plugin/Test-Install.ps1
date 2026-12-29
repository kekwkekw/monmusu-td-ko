#requires -Version 5.1
# Isolated Windows fixtures only. No real game, loader, CDN or changes to the registry.
param([string]$PackageDir, [switch]$KeepArtifacts)
$ErrorActionPreference = 'Stop'
foreach ($name in 'Install.Common.ps1','Install.ps1','Restore.ps1','Test-Install.ps1') {
  $tokens = $errors = $null
  $path = Join-Path $PSScriptRoot $name
  [void][System.Management.Automation.Language.Parser]::ParseFile($path,[ref]$tokens,[ref]$errors)
  if ($errors) { throw ($errors -join [Environment]::NewLine) }
}

$base = [IO.Path]::GetFullPath("$PSScriptRoot/../work/phase14")
$runId = [guid]::NewGuid().ToString('N')
$root = Join-Path $base $runId
$tempBase = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$offsite = Join-Path $tempBase "mm-archive-$runId"
function Assert-FixturePath([string]$Path) {
    $dir = [IO.DirectoryInfo]::new($Path)
    while ($dir) {
        if ($dir.Exists -and ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Linked test folder: $dir"
        }
        $dir = $dir.Parent
    }
}
function Remove-FixtureTree([string]$Path) {
    $absolute = [IO.Path]::GetFullPath($Path)
    if ($runId -notmatch '^[a-f0-9]{32}$' -or $absolute -notin @(
        (Join-Path $base $runId), (Join-Path $tempBase "mm-archive-$runId")
    )) { throw "Unexpected test folder: $absolute" }
    Assert-FixturePath $absolute
    if (![IO.Directory]::Exists($absolute)) { return }
    $safe = if ($absolute.StartsWith('\\')) { '\\?\UNC\' + $absolute.Substring(2) } else { '\\?\' + $absolute }
    $stack = [Collections.Generic.Stack[IO.DirectoryInfo]]::new()
    $stack.Push([IO.DirectoryInfo]::new($safe))
    while ($stack.Count) {
        foreach ($item in $stack.Pop().GetFileSystemInfos()) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Linked test entry: $item" }
            if ($item -is [IO.DirectoryInfo]) { $stack.Push($item) }
        }
    }
    [IO.Directory]::Delete($safe, $true)
    Write-Host "CLEANED $absolute"
}
foreach ($dir in $root,$offsite) {
    Assert-FixturePath $dir
    if (Test-Path -LiteralPath $dir) { throw "Test folder already exists: $dir" }
}
$game = Join-Path $root '게임 폴더 [모의]'
$bep = "$game\BepInEx"
$plugins = "$bep\plugins"
$target = "$plugins\MonmusuMod"
$config = "$bep\config\kekwkekw.monmusu.ko.cfg"
$utf = [Text.UTF8Encoding]::new($false)
function Put-Fixture([string]$Path,[string]$Value) {
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Path))
    [IO.File]::WriteAllText($Path,$Value,$utf)
}
function Check-Fixture($Result,[string]$Message) {
    if (!$Result) { throw "FAIL $Message" }
    Write-Host "PASS $Message"
}
function Fail-Fixture([scriptblock]$Action,[string]$Match) {
    try { & $Action | Out-Null }
    catch {
        if ($_.Exception.Message -notmatch $Match) { throw }
        Write-Host "PASS expected failure ($Match)"
        return
    }
    throw "Expected failure ($Match)"
}
function Get-FixtureHash([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}
function Test-DataEncoding([string]$Path) {
    $bytes = [IO.File]::ReadAllBytes($Path)
    return [BitConverter]::ToString($bytes,0,3) -ne 'EF-BB-BF'
}
function Install-Fixture {
    & $install -GameDir $game -PackageDir $pkg -CdnBaseUrl '' | ConvertFrom-Json
}
function Restore-Fixture {
    & $restore -GameDir $game @args | ConvertFrom-Json
}
function Test-InterruptedTransfer([string]$Case) {
    # Inject a real file lock only after detaching the disposable local tree.
    $mock = "$root\transfer-$Case"
    $bank = "$mock\BepInEx\MonmusuMod-backups"
    $live = "$mock\BepInEx\plugins\MonmusuMod"
    $id = [guid]::NewGuid().ToString('N')
    $mid = "$bank\$id"
    $latest = 'c'*32
    $away = "$offsite\$Case"
    $lock = @{stream=$null}
    function Write-Progress($Activity,$Status,$PercentComplete) {
        if ($Status -ne '삭제 전 원본 변경 확인') { return }
        $file = "$Root\sample.txt"
        if (!$Root.StartsWith("$mid.offload-") -or $Root -notmatch '\.offload-[a-f0-9]{32}$') { throw 'Unexpected test path' }
        if ($Case -eq 'changed') {
            $time = [IO.File]::GetLastWriteTimeUtc($file)
            [IO.File]::WriteAllText($file,'4321')
            [IO.File]::SetLastWriteTimeUtc($file,$time)
        }
        $lock.stream = [IO.File]::Open($file,'Open','Read','None')
    }
    [void][IO.Directory]::CreateDirectory($away)
    Put-Fixture "$mock\monster_musume_tdx.exe" ''
    Put-Fixture "$live\installation.id" $latest
    Put-Fixture "$bank\$latest\previous\installation.id" $id
    Put-Fixture "$mid\previous\installation.id" ('a'*32)
    Put-Fixture "$mid\previous\sample.txt" '1234'
    foreach ($step in $mid,"$bank\$latest") { Put-Fixture "$step\install.json" '{"previous":true,"config":false}' }
    try { Fail-Fixture { & $restore -GameDir $mock -ArchiveTo $away -BackupId $id } '백업 이동 중단' }
    finally { if ($lock.stream) { $lock.stream.Dispose() } }
    $info = [IO.File]::ReadAllText("$mid.transfer.json") | ConvertFrom-Json
    $local = "$mid.offload-$($info.token)\sample.txt"
    $copy = "$away\$id\previous\sample.txt"
    Check-Fixture ([IO.File]::Exists("$mid\archived.json") -and [IO.File]::ReadAllText($copy) -eq '1234') 'archive survives persistent lock'
    if ($Case -eq 'offline') { [IO.Directory]::Move($away,"$away.unplugged") }
    if ($Case -eq 'external') { [IO.File]::WriteAllText($copy,'4321') }
    $first = & $restore -GameDir $mock | ConvertFrom-Json
    Check-Fixture ($first.status -eq 'RESTORED') 'first restore after interrupted move'
    if ($Case -in 'changed','external') {
        Fail-Fixture { & $restore -GameDir $mock } '변경'
        Check-Fixture ([IO.File]::ReadAllText($local) -ne [IO.File]::ReadAllText($copy) -and
            [IO.File]::ReadAllText("$live\installation.id") -eq $id) "preserve divergent copies $Case"
    } else {
        $second = & $restore -GameDir $mock | ConvertFrom-Json
        Check-Fixture ($second.status -eq 'RESTORED' -and [IO.File]::ReadAllText("$live\sample.txt") -eq '1234' -and
            ![IO.File]::Exists("$mid.transfer.json")) "second restore after interrupted move $Case"
    }
}
function Invoke-FixtureTests {
Write-Host "PowerShell $($PSVersionTable.PSVersion) $root"
Put-Fixture "$game\monster_musume_tdx.exe" ''
function New-LoaderFixture($Base) {
    Put-Fixture "$Base/doorstop_config.ini" "[General]`nenabled=true`ntarget_assembly=BepInEx/core/BepInEx.Unity.IL2CPP.dll`n[Il2Cpp]`ncoreclr_path=dotnet/coreclr.dll`ncorlib_dir=dotnet"
    foreach ($file in 'BepInEx/core/BepInEx.Core.dll','BepInEx/core/BepInEx.Unity.IL2CPP.dll','winhttp.dll','dotnet/coreclr.dll','dotnet/System.Private.CoreLib.dll') {
        Put-Fixture "$Base/$file" ''
        [IO.File]::Copy("$env:SystemRoot/System32/where.exe","$Base/$file",$true)
    }
}
New-LoaderFixture $game
$full = !!$PackageDir
if ($full) {
    $pkg = (Get-Item -LiteralPath $PackageDir).FullName
} else {
    $pkg = Join-Path $game '_mod_setup'
    [void][IO.Directory]::CreateDirectory($pkg)
    foreach ($script in 'Install.ps1','Restore.ps1','Install.Common.ps1') {
        [IO.File]::Copy("$PSScriptRoot\$script","$pkg\$script")
    }
    $files = @{}
    foreach ($script in 'Install.ps1','Restore.ps1','Install.Common.ps1') { $files[$script] = Get-FixtureHash "$pkg/$script" }
    $png = 'data/images/' + ('a'*64) + '.png'
    foreach ($name in @('MonmusuMod.dll','MonmusuMod.Core.dll','data/manifest.json','data/images.json',
        'fonts/rhr-medium-novel.bundle','fonts/rhr-bold-ui.bundle','fonts/rhr-bold-novel.bundle','fonts/maple-bold-ui.bundle',
        'fonts/rhr-bold-ui.bundle.metrics.json','fonts/maple-bold-ui.bundle.metrics.json',$png)) {
        $file = "payload/$name"
        Put-Fixture "$pkg/$file" $name
        $files[$file] = Get-FixtureHash "$pkg/$file"
    }
    Put-Fixture "$pkg/BUILD.json" (@{sha256=$files; manifest_sha256=$files['payload/data/manifest.json']; version='test'} | ConvertTo-Json)
}
$install = "$pkg\Install.ps1"
$restore = "$pkg\Restore.ps1"
foreach ($script in $install,$restore,"$pkg\Install.Common.ps1") {
    Check-Fixture (!(Test-DataEncoding $script)) "BOM $([IO.Path]::GetFileName($script))"
}
Check-Fixture (Test-DataEncoding "$pkg/BUILD.json") 'no BOM on BUILD.json'
Put-Fixture "$target\old.txt" '기존 모드'
Put-Fixture "$plugins\XUnity.AutoTranslator\old" 'A'
Put-Fixture "$plugins\XUnity.ResourceRedirector\old" 'R'
Put-Fixture "$plugins\XUnity.AutoTranslator.Legacy.dll" 'standalone'
Put-Fixture "$plugins\ThirdParty.dll" 'keep'
$original = "[Translation]" + [Environment]::NewLine + "CdnBaseUrl = https://example.org/" + [Environment]::NewLine + "[General]" + [Environment]::NewLine + "FrameRate = 120" + [Environment]::NewLine + "# 사용자 설정"
[void][IO.Directory]::CreateDirectory("$bep\config")
[IO.File]::WriteAllText($config,$original,[Text.UTF8Encoding]::new($true))
$oldHash = Get-FixtureHash $config
if (!$full) {
    Fail-Fixture { & $install -GameDir $game -PackageDir $game } '별도 폴더'
    Fail-Fixture { & $install -GameDir $game -PackageDir $plugins } '별도 폴더'
    Put-Fixture "$pkg/payload/$png" 'damaged'
    Fail-Fixture { Install-Fixture } '해시 불일치'
    Put-Fixture "$pkg/payload/$png" $png
    Check-Fixture (!(Get-ChildItem -LiteralPath $bep -Filter '.mm-*' -Force)) 'failed stage removed'
    $lock = [IO.File]::Open($config,'Open','Read','Read')
    try { Fail-Fixture { Install-Fixture } '.+' } finally { $lock.Dispose() }
    Check-Fixture ((Get-FixtureHash $config) -eq $oldHash -and [IO.File]::Exists("$target/old.txt") -and
        [IO.File]::Exists("$plugins/XUnity.AutoTranslator/old") -and [IO.File]::Exists("$plugins/XUnity.ResourceRedirector/old")) 'locked config rolls back plugin and both XUnity moves'
}
$first = Install-Fixture
Check-Fixture ($first.status -eq 'INSTALLED' -and $first.manifest_sha256 -eq (Get-FixtureHash "$target/data/manifest.json")) 'bundled identity'
Check-Fixture ((Test-DataEncoding "$target/installation.id") -and (Test-DataEncoding "$($first.backup)/install.json") -and (Test-DataEncoding $config)) 'BOM-free new files'
$cfg = [IO.File]::ReadAllText($config,$utf)
Check-Fixture ($cfg.Contains('# 사용자 설정') -and $cfg.Contains('FrameRate = 120') -and !$cfg.Contains('example.org') -and ([regex]::Matches($cfg,'\[Translation\]')).Count -eq 1) 'configuration retained, CDN off'
Check-Fixture ([IO.File]::Exists("$plugins/ThirdParty.dll") -and [IO.File]::Exists("$plugins/XUnity.AutoTranslator.Legacy.dll") -and
    [IO.File]::Exists("$bep/disabled-plugins/$($first.id)/XUnity.ResourceRedirector/old")) 'only named directories moved'
if (!$full) {
    $second = Install-Fixture
    $outer = Install-Fixture
    [void][IO.Directory]::CreateDirectory($offsite)
    & {
        . $restore -GameDir $game -ListBackups | Out-Null
        $hasher = [Security.Cryptography.SHA256]::Create()
        $folder = "$($second.backup)\previous"
        $inventory = Get-ModTree $folder
        $block = [IO.File]::Open("$folder\MonmusuMod.dll",'Open','Read','None')
        try { Fail-Fixture { New-ModArchiveCopy $folder "$offsite\retry" $inventory 'unused' } '백업 복사' }
        finally { $block.Dispose() }
        Fail-Fixture { New-ModArchiveCopy $folder "$offsite\retry" $inventory 'invalid' } '보관본 비교 실패'
        $hasher.Dispose()
        Check-Fixture (![IO.Directory]::GetFileSystemEntries($offsite).Length) 'incomplete copies cleaned after lock and digest mismatch'
    }
    $lock = [IO.File]::Open("$($second.backup)/previous/MonmusuMod.dll",'Open','Read','None')
    try { Fail-Fixture { & $restore -GameDir $game -BackupId $second.id -ArchiveTo $offsite } '백업 파일' }
    finally { $lock.Dispose() }
    Check-Fixture (![IO.Directory]::Exists("$offsite/$($second.id)") -and ![IO.File]::Exists("$($second.backup)/archived.json")) 'failed inventory can retry to the same folder'
    $arch = & $restore -GameDir $game -BackupId $second.id -ArchiveTo $offsite | ConvertFrom-Json
    Check-Fixture ($arch.status -eq 'ARCHIVED' -and [IO.File]::Exists("$($second.backup)/archived.json") -and
        ![IO.Directory]::Exists("$($second.backup)/previous")) "offload older plugin to $offsite"
    Check-Fixture ((Restore-Fixture).status -eq 'RESTORED') 'restore latest without archive'
    $savedId = "$($arch.backup)/installation.id"
    $savedBytes = [IO.File]::ReadAllBytes($savedId)
    Put-Fixture $savedId 'changed'
    Fail-Fixture { Restore-Fixture } '보관본'
    Check-Fixture ([IO.File]::ReadAllText("$target/installation.id") -eq $second.id) 'changed archive leaves current plugin intact'
    [IO.File]::WriteAllBytes($savedId,$savedBytes)
    Check-Fixture ($second.id -ne $first.id -and $second.manifest_sha256 -eq $first.manifest_sha256) 'same data reinstall'
    $lock = [IO.File]::Open($config,'Open','Read','Read')
    try { Fail-Fixture { Restore-Fixture } '.+' } finally { $lock.Dispose() }
    Check-Fixture ([IO.File]::ReadAllText("$target/installation.id") -eq $second.id) 'restore rollback'
    Check-Fixture ([IO.File]::Exists("$($second.backup)/previous/installation.id") -and
        ![IO.Directory]::GetDirectories($second.backup,'previous.partial-*').Length -and
        !([IO.Directory]::GetFiles($second.backup) -match '\\[0-9a-f]{32}\.(json|cfg)$')) 'verified local copy survives, no transfer or marker debris'
    [IO.Directory]::Move($arch.backup,"$($arch.backup)-offline")
    Check-Fixture ((Restore-Fixture).status -eq 'RESTORED' -and [IO.File]::ReadAllText("$target/installation.id") -eq $first.id) 'restore previous installation ID'
    $store = Join-Path $root '보관'
    [void][IO.Directory]::CreateDirectory($store)
    $listed = @(& $restore -GameDir $game -ListBackups | Where-Object Id -eq $second.id)
    Check-Fixture ($listed.Count -eq 1 -and $listed[0].Restored) 'backup inventory'
    Fail-Fixture { & $restore -GameDir $game -BackupId $first.id -ArchiveTo $store } '복원 완료'
    # The same-volume path has no hasher. An accidental content read would fail here.
    $moved = & $restore -GameDir $game -BackupId $second.id -ArchiveTo $store | ConvertFrom-Json
    Check-Fixture ($moved.status -eq 'ARCHIVED' -and [IO.File]::Exists("$store/$($second.id)/restored.json")) 'opt-in restored archive'
    Put-Fixture "$pkg/payload/data/manifest.json" 'new data'
    $files['payload/data/manifest.json'] = Get-FixtureHash "$pkg/payload/data/manifest.json"
    Put-Fixture "$pkg/BUILD.json" (@{sha256=$files; manifest_sha256=$files['payload/data/manifest.json']; version='test'} | ConvertTo-Json)
    $third = Install-Fixture
    $details = [IO.File]::ReadAllText("$($third.backup)/install.json",$utf) | ConvertFrom-Json
    Check-Fixture ($third.version -eq $first.version -and $third.manifest_sha256 -ne $first.manifest_sha256 -and
        $details.manifest_sha256 -eq (Get-FixtureHash "$target/data/manifest.json")) 'different data at same version'
    Check-Fixture ((Restore-Fixture).status -eq 'RESTORED' -and (Get-FixtureHash "$target/data/manifest.json") -eq $first.manifest_sha256) 'previous data restored'
    [IO.File]::Move("$target/installation.id","$root/lost.id")
    Fail-Fixture { Restore-Fixture } 'BackupId'
    Put-Fixture "$($first.backup)/installed/leftover" 'retain'
    Check-Fixture ((Restore-Fixture -BackupId $first.id).status -eq 'RESTORED' -and [IO.File]::Exists("$($first.backup)/installed/leftover")) 'explicit recovery with occupied destination'
    Check-Fixture ((Restore-Fixture -BackupId $first.id).status -eq 'ALREADY_RESTORED') 'repeated explicit restore'
} else {
    Check-Fixture ((Restore-Fixture).status -eq 'RESTORED') 'restore from release'
}
Check-Fixture ((Get-FixtureHash $config) -eq $oldHash -and [IO.File]::Exists("$target/old.txt") -and ![IO.Directory]::Exists("$plugins/XUnity.AutoTranslator")) 'byte exact previous configuration and XUnity remains disabled'

if ($full) { return }

# Existing backups carry no newer metadata. Do not require an active target or a receipt.
$oldId = 'b'*32
$old = "$bep\MonmusuMod-backups\$oldId"
Put-Fixture "$old\install.json" '{"version":"0.9.8","previous":true,"config":true}'
Put-Fixture "$old\previous\old-version" '13'
Put-Fixture "$old\previous.cfg" 'old'
[IO.Directory]::Move($target,"$root/removed")
Check-Fixture ((Restore-Fixture -BackupId $oldId).status -eq 'RESTORED' -and [IO.File]::Exists("$target/old-version") -and
    [IO.File]::ReadAllText($config) -eq 'old') 'legacy backup without active installation'

$outside = "$root\unrelated"
$linked = "$root\linked"
Put-Fixture "$outside\sentinel" 'test'
Put-Fixture "$linked\monster_musume_tdx.exe" ''
New-LoaderFixture $linked
$link = "$linked\BepInEx\plugins"
[void](New-Item -ItemType Junction -Path $link -Target $outside)
try {
    Fail-Fixture { & $install -GameDir $linked -PackageDir $pkg } '연결된'
    Check-Fixture (![IO.Directory]::Exists("$outside\MonmusuMod")) 'junction target untouched'
} finally {
    if ((Get-Item -LiteralPath $link).LinkType -eq 'Junction') { [IO.Directory]::Delete($link) }
}

$deep = Join-Path $root ('d' * [Math]::Max(1,154 - $root.Length))
Put-Fixture "$deep\monster_musume_tdx.exe" ''
New-LoaderFixture $deep
$long = & $install -GameDir $deep -PackageDir $pkg | ConvertFrom-Json
$actual = "$deep\BepInEx\plugins\MonmusuMod\$png".Replace('/','\')
Check-Fixture ($actual.Length -ge 260 -and [IO.File]::ReadAllText("\\?\$actual") -eq $png) "deep path ($($actual.Length) characters)"
Check-Fixture (([IO.File]::ReadAllText("$($long.backup)\install.json") | ConvertFrom-Json).loader_origin -eq $null) 'external loader stores null owner'
$middle = & $install -GameDir $deep -PackageDir $pkg | ConvertFrom-Json
$latest = & $install -GameDir $deep -PackageDir $pkg | ConvertFrom-Json
$listed = & $restore -GameDir $deep -ListBackups | Where-Object Id -eq $middle.id
Check-Fixture ($listed.Kind -eq 'Previous' -and $listed.MiB -gt 0) 'deep previous listed'
$far = Join-Path $offsite ('z' * [Math]::Max(1,155 - $offsite.Length))
[void][IO.Directory]::CreateDirectory($far)
$movedDeep = & $restore -GameDir $deep -ArchiveTo $far -BackupId $middle.id | ConvertFrom-Json
$rel = $png.Replace('/','\')
$farPng = "$($movedDeep.backup)\$rel"
Check-Fixture ($farPng.Length -ge 260 -and [IO.File]::ReadAllText("\\?\$farPng") -eq $png) 'deep archive payload'
Check-Fixture ((& $restore -GameDir $deep | ConvertFrom-Json).status -eq 'RESTORED') 'deep latest restored'
Check-Fixture ((& $restore -GameDir $deep | ConvertFrom-Json).status -eq 'RESTORED' -and
    [IO.File]::ReadAllText("\\?\$actual") -eq $png -and
    [IO.File]::ReadAllText("$deep\BepInEx\plugins\MonmusuMod\installation.id").Trim() -eq $long.id) 'deep archived previous restored'
$result = & $restore -GameDir $deep | ConvertFrom-Json
Check-Fixture ($result.status -eq 'RESTORED' -and ![IO.Directory]::Exists("$deep/BepInEx/plugins/MonmusuMod") -and
    ![IO.File]::Exists("$deep/BepInEx/config/kekwkekw.monmusu.ko.cfg")) 'first install restored with no previous config'
$nested = "$($long.backup)\installed\linked"
[void](New-Item -ItemType Junction -Path $nested -Target $outside)
try {
    Fail-Fixture { & $restore -GameDir $deep -BackupId $long.id -ArchiveTo $store } '연결된'
    Check-Fixture (![IO.Directory]::Exists("$store/$($long.id)") -and
        [IO.File]::ReadAllText("$outside/sentinel") -eq 'test') 'metadata-only move rejects nested junction'
} finally {
    if ((Get-Item -LiteralPath $nested).LinkType -eq 'Junction') { [IO.Directory]::Delete($nested) }
}

$real = Join-Path $root '실제 위치'
$aliasGame = Join-Path $root 'DMM Link'
Put-Fixture "$real\monster_musume_tdx.exe" ''
New-LoaderFixture $real
$cfgPath = "$real\BepInEx\config\kekwkekw.monmusu.ko.cfg"
Put-Fixture $cfgPath ''
[void](New-Item -ItemType Junction -Path $aliasGame -Target $real)
try {
    foreach ($enc in [Text.Encoding]::Unicode,[Text.Encoding]::BigEndianUnicode,$utf) {
        [IO.File]::WriteAllText($cfgPath,$original,$enc)
        $hashBefore = Get-FixtureHash $cfgPath
        $r = & $install -GameDir $aliasGame -PackageDir $pkg | ConvertFrom-Json
        Check-Fixture ($r.status -eq 'INSTALLED' -and [IO.File]::ReadAllText($cfgPath,$utf).Contains('사용자 설정')) "game junction install $($enc.WebName)"
        $r = & $restore -GameDir $aliasGame | ConvertFrom-Json
        Check-Fixture ($r.status -eq 'RESTORED' -and (Get-FixtureHash $cfgPath) -eq $hashBefore) 'junction restore preserved bytes'
    }
    [IO.File]::WriteAllBytes($cfgPath,[byte[]]@(35,32,176,161))
    $hashBefore = Get-FixtureHash $cfgPath
    Fail-Fixture { & $install -GameDir $aliasGame -PackageDir $pkg } 'UTF-8'
    Check-Fixture ((Get-FixtureHash $cfgPath) -eq $hashBefore) 'undecodable config unchanged'
} finally {
    if ((Get-Item -LiteralPath $aliasGame).LinkType -eq 'Junction') { [IO.Directory]::Delete($aliasGame) }
}
if ([IO.Path]::GetPathRoot($root) -ne [IO.Path]::GetPathRoot($offsite)) {
    foreach ($caseName in 'locked','offline','changed','external') { Test-InterruptedTransfer $caseName }
}
Put-Fixture "$pkg/Restore.ps1" 'changed'
Fail-Fixture { Install-Fixture } '스크립트 해시 불일치'
}

try {
    Invoke-FixtureTests
} catch {
    Write-Warning "Test failed. Retained fixtures: $root $offsite"
    throw
}
if (!$KeepArtifacts) {
    if (!$PackageDir) { Remove-FixtureTree $offsite }
    Remove-FixtureTree $root
}
