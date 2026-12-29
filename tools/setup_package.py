"""Build the offline Windows GUI from the same sources as the two PS entry points."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / 'plugin/Setup'
DEPS = ROOT / 'work/099/deps'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def loader_files():
    pins = json.loads((SETUP / 'loader.json').read_bytes())
    invalid = [name for name, item in pins.items()
               if not (DEPS / name).is_file() or digest(DEPS / name) != item['sha256']]
    if invalid:
        raise ValueError(f'Missing or mismatched loader files in {DEPS}: {", ".join(invalid)}. '
                         'Prepare them offline or run python -X utf8 tools/setup_package.py --fetch')
    for name in pins:
        yield DEPS / name, 'loader/BepInEx.zip' if name == 'BepInEx.zip' else 'notices/' + name
    for path in [SETUP / 'loader.json', SETUP / 'NOTICE.txt', *sorted((SETUP / 'licenses').glob('*.txt'))]:
        yield path, 'notices/' + path.relative_to(SETUP).as_posix()


def compile_setup(stage, version):
    windir = Path(os.environ['SystemRoot'])
    csc = windir / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    automation = (windir / 'Microsoft.NET/assembly/GAC_MSIL/System.Management.Automation'
                  / 'v4.0_3.0.0.0__31bf3856ad364e35/System.Management.Automation.dll')
    common = (stage / 'Install.Common.ps1').read_text('utf-8-sig')
    include = '. "$PSScriptRoot/Install.Common.ps1"'
    actions = {'plan': '''param([string]$GameDir,[string]$PackageDir,[switch]$Window)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/Install.Common.ps1"
Assert-ModSource $PackageDir
$origin = Get-ModOrigin
$details = @{}
$mode = Get-ModLoaderMode $details
if ($Window) { return [pscustomobject]@{loader=$mode; reason=$details.reason} }
@{loader=$mode; reason=$details.reason; update=[IO.Directory]::Exists($target); game=$game} | ConvertTo-Json''',
               'apply': (stage / 'Install.ps1').read_text('utf-8-sig'),
               'restore': (stage / 'Restore.ps1').read_text('utf-8-sig')}
    with TemporaryDirectory(dir=stage.parent) as tmp:
        folder = Path(tmp)
        # Compile the standalone script's native tag reader into the GUI too.
        helper = folder / 'Reparse.cs'
        prefix, sep, tail = common.partition("-TypeDefinition @'\n")
        source, close, rest = tail.partition("\n'@")
        if not sep or not close or 'class Reparse' not in source:
            raise ValueError('Missing reparse helper')
        helper.write_text(source, 'utf8')
        common = prefix.rsplit('Add-Type', 1)[0] + "throw 'Setup.exe 파일을 확인하세요.'" + rest
        meta = folder / 'Product.cs'
        meta.write_text(f'''[assembly:System.Reflection.AssemblyVersion("{version}.0")]
namespace MonmusuSetup {{
    static class Product {{
        public const string Version = "{version}";
        public const string Digest = "{digest(stage / 'BUILD.json').upper()}";
    }}
}}''', 'utf8')
        cmd = [str(csc), '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/codepage:65001',
               '/reference:' + str(automation), '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
               '/out:' + str(stage / 'Setup.exe')]
        for action, script in actions.items():
            if script.count(include) != 1:
                raise ValueError('Installer include changed')
            if action == 'apply':
                marker = '$embeddedSetup = $false'
                if script.count(marker) != 1:
                    raise ValueError('Installer mode marker changed')
                script = script.replace(marker, '$embeddedSetup = $true')
            if action == 'restore':
                script = script.replace('param(', 'param([string]$PackageDir,', 1)
            script = script.replace(include, common).replace('Assert-ModSource $PSScriptRoot', 'Assert-ModSource $PackageDir')
            resource = folder / (action + '.ps1')
            resource.write_text(script, encoding='utf8')
            cmd.append('/resource:' + str(resource) + ',' + action)
        subprocess.run([*cmd, str(helper), str(meta), str(SETUP / 'Setup.cs')], check=True)


if __name__ == '__main__':
    # Explicit developer fetch only. Build.ps1 and Setup.exe never fetch dependencies.
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--fetch', action='store_true', required=True)
    parser.parse_args()
    DEPS.mkdir(exist_ok=True, parents=True)
    for name, item in json.loads((SETUP / 'loader.json').read_bytes()).items():
        target = DEPS / name
        if target.exists() and digest(target) == item['sha256']:
            continue
        with TemporaryDirectory(dir=DEPS) as folder:
            temp = Path(folder) / name
            subprocess.run(['curl.exe','-fsSL',item['url'],'-o',str(temp)],check=True)
            if digest(temp) != item['sha256']:
                raise ValueError(f'Unexpected download: {name}')
            temp.replace(target)
