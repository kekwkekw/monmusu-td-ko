"""Collect project sources from the tracked tree, never from the game or build output."""
import os
from pathlib import Path
import shutil
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
NOTICES = ('LICENSE', 'THIRD_PARTY.md', 'docs/LICENSING_KO.md')
PLUGIN_NOTICES = ('Maple-notice.txt', 'RHR-OFL.txt', 'README.md')
CODE = {'.cs', '.csproj', '.cpp', '.py', '.ps1', '.psm1', '.props', '.targets'}
# Private migration scripts explicitly excluded from the public project.
PRIVATE_TOOLS = {'tools/audit_project_data.py', 'tools/audit_transfer.py', 'tools/finalize_transfer.py'}


def git_output(*args):
    windows_git = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Git/cmd/git.exe'
    git = str(windows_git) if os.name == 'nt' and windows_git.is_file() else 'git'
    return subprocess.check_output([git, '--no-optional-locks', *args], cwd=ROOT)


def git_state():
    commit = git_output('rev-parse', '--verify', 'HEAD').decode('ascii').strip()
    dirty = bool(git_output('status', '--porcelain=v1', '-z', '--untracked-files=normal'))
    return dict(git_commit=commit, git_dirty=dirty)


def source_paths():
    raw = git_output('ls-files', '-z', '--', 'plugin', 'tools',
                                   'docs', 'README.md', 'HOLD_POLICY.md', 'LICENSE', 'THIRD_PARTY.md',
                                   'CHANGELOG.md', 'SECURITY.md', 'CONTRIBUTING.md')
    names = raw.decode('utf-8').split('\0')
    # An unstaged deletion remains in ls-files until the next commit.
    return [name for name in names if name and not name.startswith(('plugin/Fonts/Runtime/', 'docs/screenshots/'))
            and (not name.startswith('plugin/THIRD_PARTY/') or (ROOT / name).exists())
            and Path(name).suffix.lower() in CODE | {'', '.json', '.md', '.txt', '.sha256', '.gitignore'}]


def check_coverage(root, names):
    # SDK source globs see working files even before git add. Never silently
    # publish untracked sources. Reject an incomplete inventory instead.
    missing = set()
    for base in ('plugin', 'tools'):
        for directory, children, files in os.walk(root / base):
            children[:] = [d for d in children if d.lower() not in {'bin', 'obj', '__pycache__', '.venv'}]
            for filename in files:
                if Path(filename).suffix.lower() in CODE:
                    rel = (Path(directory) / filename).relative_to(root).as_posix()
                    if rel not in names and rel not in PRIVATE_TOOLS:
                        missing.add(rel)
    if missing:
        raise ValueError(f'Missing release sources. Check Git tracking: {sorted(missing)}')


def verified_sources():
    names = source_paths()
    notices = {n for n in names if n.startswith('plugin/THIRD_PARTY/')}
    expected = {'plugin/THIRD_PARTY/' + name for name in PLUGIN_NOTICES}
    if notices != expected:
        raise ValueError(f'Plugin notice inventory mismatch: {sorted(notices ^ expected)}')
    forbidden = {'tools/ui_intake.py', 'tools/update/impact.py', 'tools/update/round_inputs.py',
                 'tools/image_texture_evidence.py', 'tools/image_fixed_atlas.py', 'tools/image_intake.py'}
    if git_output('ls-files', '-z', '--', 'extractor') or forbidden.intersection(names):
        raise ValueError('Local collection tools cannot enter a public checkout')
    check_coverage(ROOT, set(names))
    required = {*NOTICES, 'plugin/Setup/Setup.cs', 'plugin/Build.ps1', 'tools/setup_package.py',
                'tools/release_package.py', 'tools/release_sources.py', 'plugin/Install.Common.ps1',
                'plugin/Install.ps1', 'plugin/Restore.ps1', 'plugin/MonmusuMod/Plugin.cs',
                'plugin/Fonts/Editor/NovelFontBuilder.cs', 'plugin/MonmusuMod.Core/TranslationPackage.cs'}
    if missing := required.difference(names):
        raise ValueError(f'Missing release sources: {sorted(missing)}')
    for name in names:
        src = ROOT / name
        if src.resolve() != src or not src.is_file():
            raise ValueError(f'Expected regular source file: {name}')
    return names


def write_sources(folder, version):
    names = verified_sources()
    folder.mkdir(parents=True, exist_ok=True)
    for name in NOTICES:
        shutil.copyfile(ROOT / name, folder / Path(name).name)
    with ZipFile(folder / 'MonmusuMod-source.zip', 'w', ZIP_DEFLATED) as archive:
        for name in names:
            archive.write(ROOT / name, name)
    with ZipFile(folder / 'MonmusuMod-source.zip') as archive:
        if archive.namelist() != names:
            raise ValueError('Release source inventory mismatch')
        for name in names:
            if archive.read(name) != (ROOT / name).read_bytes():
                raise ValueError(f'Release source changed during packaging: {name}')
    (folder / 'SOURCE_KO.md').write_text(f"""# MonmusuMod {version} 소스

자체 코드와 설치기·빌드 스크립트는 이 폴더의 `MonmusuMod-source.zip`에 있습니다.
`LICENSE`, `LICENSING_KO.md`, `THIRD_PARTY.md`의 상대 링크는 소스 트리 기준입니다.
로더의 원본 소스 ZIP 세 개와 개별 이용 조건은 `NOTICE.txt`를 참고하세요.

정식 배포판 전체 소스와 공개 빌드 입력은 [v{version}](https://github.com/kekwkekw/monmusu-td-ko/tree/v{version})에 있습니다.
해당 태그를 Git으로 받아 `docs/RELEASE_KO.md`의 절차대로 빌드하세요.
동봉한 소스 모음에는 중복되는 번역·이미지·폰트 바이너리와 게임 파일이 없습니다.
게임 DLL과 interop 참조는 로컬에 설치한 게임과 BepInEx에서 준비합니다.
""", encoding='utf-8', newline='\n')
