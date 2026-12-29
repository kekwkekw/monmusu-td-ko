#requires -Version 5.1
param(
    [Parameter(Mandatory)][string]$GameDir,
    [string]$PackageDir,
    [AllowEmptyString()][string]$CdnBaseUrl,
    [switch]$RepairLoader
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/Install.Common.ps1"
$embeddedSetup = $false
# Windows PowerShell 5.1 can evaluate param defaults before PSScriptRoot is set.
if (!$PackageDir) {
    $PackageDir = if (Test-Path -LiteralPath "$PSScriptRoot/BUILD.json") { $PSScriptRoot } else { "$PSScriptRoot/../dist/MonmusuMod" }
}
$package = Get-ModDirectory $PackageDir
Assert-ModSource $package
Assert-ModSource $PSScriptRoot
Assert-ModLocation $package
Assert-ModLocation "$package/BUILD.json"
$origin = Get-ModOrigin
$details = @{}
$loaderMode = Get-ModLoaderMode $details
if ($RepairLoader -and $loaderMode -ne 'repair') { throw '복구할 수 있는 동봉 로더가 없습니다.' }
if (!$RepairLoader -and $loaderMode -eq 'repair') { throw "동봉 로더 복구가 필요합니다. $($details.reason) 항목을 확인하고 Setup.exe에서 로더 복구를 선택하세요." }
$loaderFiles = $null

$disabled = "$bep/disabled-plugins"
Assert-ModLocation $disabled
$xunity = @('XUnity.AutoTranslator','XUnity.ResourceRedirector')
foreach ($name in $xunity) { Assert-ModLocation "$plugins/$name" }
if ([IO.Directory]::Exists($plugins)) {
    try {
        foreach ($dll in [IO.Directory]::EnumerateFiles($plugins,'*.dll')) {
            if ([IO.Path]::GetFileName($dll) -match '^(XUnity\.(AutoTranslator|ResourceRedirector).*|GCMod)\.dll$') {
                Write-Warning "기존 모드가 충돌할 수 있습니다. 자동으로 이동하지 않았습니다. $dll"
            }
        }
    } catch { Write-Warning "기존 모드 확인 실패. $_" }
}

$build = [IO.File]::ReadAllText("$package/BUILD.json",$utf8) | ConvertFrom-Json
$prefix = 'payload/'
$files = @{}
foreach ($field in $build.sha256.PSObject.Properties) {
    $name = $field.Name
    if ($name -match '(^/|\\|:|//|(^|/)\.\.?(/|$)|[. ](/|$))' -or
        (!$name.StartsWith($prefix,[StringComparison]::Ordinal) -and $name -notin 'Install.ps1','Restore.ps1','Install.Common.ps1','README_KO.md','loader/BepInEx.zip') -or
        $field.Value -notmatch '^[0-9a-f]{64}$') { throw "잘못된 패키지 항목입니다. $name" }
    $files.Add($name,$field.Value)
}
foreach ($file in @('MonmusuMod.dll','MonmusuMod.Core.dll','data/manifest.json','data/images.json','fonts/rhr-medium-novel.bundle',
        'fonts/rhr-bold-ui.bundle','fonts/rhr-bold-novel.bundle','fonts/maple-bold-ui.bundle','fonts/rhr-bold-ui.bundle.metrics.json','fonts/maple-bold-ui.bundle.metrics.json')) {
    if (!$files.ContainsKey($prefix + $file)) { throw "필수 파일이 목록에 없습니다. $file" }
}
if ($build.manifest_sha256 -ne $files['payload/data/manifest.json']) { throw '동봉 데이터 해시가 일치하지 않습니다.' }
$values = [ordered]@{
    Translation = @{ DataDirectory = 'data' }
    Images = @{ LocalDirectory = '' }
    Font = @{ TmpBundle = 'fonts/rhr-bold-ui.bundle'; DecorativeTmpBundle = 'fonts/maple-bold-ui.bundle'
              MenuBundle = 'fonts/rhr-bold-novel.bundle'; NovelBodyBundle = 'fonts/rhr-medium-novel.bundle' }
}
if ($PSBoundParameters.ContainsKey('CdnBaseUrl')) {
    if ($CdnBaseUrl -and (![Uri]::IsWellFormedUriString($CdnBaseUrl,[UriKind]::Absolute) -or ([Uri]$CdnBaseUrl).Scheme -ne 'https' -or ([Uri]$CdnBaseUrl).Query -or ([Uri]$CdnBaseUrl).Fragment)) {
        throw 'CDN은 쿼리와 조각이 없는 HTTPS 주소 또는 빈 값이어야 합니다.'
    }
    $values.Translation.CdnBaseUrl = $CdnBaseUrl
}
$lines = [Collections.Generic.List[string]]::new()
if ([IO.File]::Exists($config)) { $lines.AddRange([string[]]@(Read-ModConfig $config)) }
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
$backup = Join-Path $backups $id
# Keep the transient copy outside plugins and the deeply nested backup tree.
$stage = Join-Path $bep ('.mm-' + $id.Substring(0,16))
if (Test-Path -LiteralPath $stage) { throw "임시 폴더가 이미 있습니다. $stage" }
$loaderStage = Join-Path $game ('.ml-' + $id.Substring(0,16))
if (Test-Path -LiteralPath $loaderStage) { throw "임시 경로가 이미 있습니다. $loaderStage" }
$hasher = [Security.Cryptography.SHA256]::Create()
$directories = @{}
$isolated = [Collections.Generic.List[string]]::new()
try {
    if (!$embeddedSetup) {
        foreach ($name in 'Install.ps1','Install.Common.ps1','Restore.ps1') {
            Assert-ModLocation "$package/$name"
            if ((Get-ModDigest "$package/$name") -ne $files[$name]) {
                throw "설치 스크립트 해시 불일치. 같은 ZIP에서 전체를 다시 풀어 주세요. $name"
            }
        }
    }
    try {
        Assert-ModLocation "$package/README_KO.md"
        if ((Get-ModDigest "$package/README_KO.md") -ne $files['README_KO.md']) { throw 'README' }
    } catch { Write-Warning 'README_KO.md가 없거나 변경되었습니다. 설치를 계속합니다.' }
    if ($RepairLoader) {
        Assert-ModLocation "$package/loader"
        Expand-ModLoader "$package/loader/BepInEx.zip" $loaderStage
        Repair-ModLoader $loaderStage
        return
    }
    $payloadFiles = @($files.Keys | Where-Object { $_.StartsWith($prefix,[StringComparison]::Ordinal) })
    [long]$required = if ($loaderMode -eq 'new') { 100MB } else { 0 }
    foreach ($name in $payloadFiles) {
        $info = [IO.FileInfo]::new((Get-ModIoPath "$package/$name"))
        if (!$info.Exists) { throw "파일 누락. ZIP 전체 압축 해제와 백신 격리 내역을 확인하세요. $name" }
        $required += $info.Length
    }
    $free = $null
    try { $free = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($bep)).AvailableFreeSpace } catch { }
    if ($null -ne $free -and $free -lt $required) {
        throw "설치 공간이 부족합니다. 게임 드라이브에서 최소 $([Math]::Ceiling($required/1MB)) MiB를 확보하세요."
    }
    if ($loaderMode -eq 'new') {
        Assert-ModLocation "$package/loader"
        Expand-ModLoader "$package/loader/BepInEx.zip" $loaderStage
        $loaderFiles = Get-ModLoaderInventory $loaderStage
    }
    [void](Invoke-ModIo { [IO.Directory]::CreateDirectory($stage) })
    $copied = 0
    foreach ($name in $payloadFiles) {
        if (($copied++ % 100) -eq 0) {
            Write-Progress -Activity '한국어 패치 설치' -Status '파일 복사 및 확인' -PercentComplete ([int](95 * $copied / $payloadFiles.Count))
        }
        $path = Get-ModIoPath "$package/$name"
        if ($name.StartsWith($prefix,[StringComparison]::Ordinal)) {
            $relative = $name.Substring($prefix.Length)
            $dir = [IO.Path]::GetDirectoryName($relative)
            if (!$directories.ContainsKey($dir)) {
                $parent = "$package/payload"
                Assert-ModLocation $parent
                foreach ($part in $dir.Split('\')) {
                    $parent += "\$part"
                    Assert-ModLocation $parent
                }
                [void](Invoke-ModIo { [IO.Directory]::CreateDirectory((Get-ModIoPath "$stage/$dir")) })
                $directories[$dir] = $true
            }
            if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) { Assert-ModReparse $path }
            $copy = Get-ModIoPath "$stage/$relative"
            Invoke-ModIo { [IO.File]::Copy($path,$copy) }
            $path = $copy
        }
        if ((Get-ModDigest $path) -ne $files[$name]) { throw "파일 해시 불일치. ZIP을 다시 확인하고 전체를 새 폴더에 풀어 주세요. $name" }
    }
    if (Get-Process -Name monster_musume_tdx -ErrorAction SilentlyContinue) { throw '게임을 완전히 종료하세요.' }
    [IO.File]::WriteAllText("$stage/installation.id",$id,$utf8)
    [void](Invoke-ModIo { [IO.Directory]::CreateDirectory($backup) })
    [void](Invoke-ModIo { [IO.Directory]::CreateDirectory($plugins) })
    [void](Invoke-ModIo { [IO.Directory]::CreateDirectory("$bep/config") })
    $hadConfig = [IO.File]::Exists($config)
    $hadPlugin = [IO.Directory]::Exists($target)
    [IO.File]::WriteAllLines((Get-ModIoPath "$backup/next.cfg"),$lines,$utf8)
    foreach ($name in $xunity) {
        if ([IO.Directory]::Exists("$plugins/$name")) {
            [void](Invoke-ModIo { [IO.Directory]::CreateDirectory("$disabled/$id") })
            Move-ModItem "$plugins/$name" "$disabled/$id/$name" -Directory
            $isolated.Add($name)
        }
    }
    $ownerId = if ($loaderFiles) { $id } elseif ($origin) { $origin.id } else { $null }
    $state = @{loader_origin=$ownerId; loader=$loaderFiles; version=$build.version; previous=$hadPlugin; config=$hadConfig; disabled=$isolated.ToArray()
        manifest_sha256=$build.manifest_sha256}
    [IO.File]::WriteAllText((Get-ModIoPath "$backup/pending.json"),($state | ConvertTo-Json),$utf8)
    if ($hadPlugin) { Move-ModItem $target "$backup/previous" -Directory }
    Move-ModItem $stage $target -Directory
    if ($hadConfig) { Move-ModItem $config "$backup/previous.cfg" }
    Move-ModItem "$backup/next.cfg" $config
    if ($loaderMode -eq 'new') {
        foreach ($part in $loaderParts) {
            Move-ModItem "$loaderStage/$part" "$game/$part" -Directory:([IO.Directory]::Exists("$loaderStage/$part"))
        }
    }
    Move-ModItem "$backup/pending.json" "$backup/install.json"
} catch {
    Undo-ModMoves
    if ([IO.Directory]::Exists($stage) -and [IO.Path]::GetDirectoryName($stage) -eq $bep -and
        [IO.Path]::GetFileName($stage) -ceq ('.mm-' + $id.Substring(0,16))) {
        try { Assert-ModLocation $stage; [IO.Directory]::Delete((Get-ModIoPath $stage),$true) }
        catch { Write-Warning "임시 폴더 정리 실패. $stage / $_" }
    }
    throw
} finally {
    $hasher.Dispose()
    if ([IO.Directory]::Exists($loaderStage) -and [IO.Path]::GetDirectoryName($loaderStage) -eq $game -and
        [IO.Path]::GetFileName($loaderStage) -ceq ('.ml-' + $id.Substring(0,16))) {
        try { Assert-ModLocation $loaderStage; [IO.Directory]::Delete((Get-ModIoPath $loaderStage -Extended),$true) }
        catch { Write-Warning "로더 임시 경로 정리 실패. $loaderStage" }
    }
}
try {
    $count = @([IO.Directory]::EnumerateDirectories($backups) | Where-Object { [IO.Path]::GetFileName($_) -match '^[0-9a-f]{32}$' }).Count
    if ($count -ge 3) { Write-Warning "설치 백업 ${count}개 보존 중. 현재 설치 용량 $([Math]::Ceiling($required/1MB)) MiB. Setup.exe의 백업 관리에서 용량을 확인하세요. 같은 드라이브로 옮기면 여유 공간은 늘지 않습니다." }
} catch { Write-Warning '설치는 완료됐지만 백업 수를 확인하지 못했습니다.' }
@{status='INSTALLED'; loader=$loaderMode; version=$build.version; backup=$backup; id=$id; manifest_sha256=$build.manifest_sha256} | ConvertTo-Json
