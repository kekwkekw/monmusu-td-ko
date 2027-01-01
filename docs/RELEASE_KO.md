# MonmusuMod 배포 후보 만들기

## 다음 정식 배포의 소스와 고지

기존에 공개한 버전별 ZIP과 체크섬은 그대로 보관한다. 실제 릴리스 시에는 새 버전을 지정하고 [변경 이력](../CHANGELOG.md)에 배포 범위를 적는다.

1. Git이 설치된 깨끗한 체크아웃에서 빌드한다. 자체 코드 및 빌드 입력은 커밋된 파일을 기준으로 한다. 새 소스는 먼저 Git 추적 대상에 추가한다. 빌드 후 배포 태그가 그 소스와 같은 커밋을 가리키는지 확인한다.
2. [소스 수집기](../tools/release_sources.py)가 추적 파일 중 플러그인·설치기·빌더·도구·문서와 고지를 `notices/MonmusuMod-source.zip`에 담는다. 게임 참조 DLL, 로컬 설정, 작업 폴더와 번역 데이터는 이 소스 모음에 넣지 않는다. 전체 빌드에는 같은 태그의 공개 데이터와 폰트가 필요하다.
3. 설치 ZIP의 `notices/`에 `LICENSE`, `THIRD_PARTY.md`, `LICENSING_KO.md`, `SOURCE_KO.md`와 기존 로더 고지·소스 ZIP이 있는지 확인한다. 설치 후에도 `payload/THIRD_PARTY/LICENSE`가 플러그인 폴더에 남는다. 설치용 `payload/THIRD_PARTY/`와 소스 ZIP의 `plugin/THIRD_PARTY/`에 같은 폰트 고지와 안내문이 들어가는지 확인한다. 공통 목록은 `tools/release_sources.py`의 `PLUGIN_NOTICES`에 있다.
4. GitHub Release의 설치 파일 링크 옆에 같은 버전의 전체 소스와 빌드 안내 링크를 함께 게시한다. 배포본을 받을 수 있는 동안 해당 소스도 계속 받을 수 있도록 유지한다. 소스·태그가 달라지는 경우에는 새 버전으로 배포한다.

루트 README는 **공개된 최신 버전**을, 플러그인 안내는 **빌드 대상 버전**을 가리킨다. 배포 전 두 값이 다를 수 있다. 릴리스가 공개된 뒤 README의 설치 ZIP과 체크섬 링크를 동시에 변경한다.

### 업로드 직전 확인

`-Published`는 승인된 번역 데이터를 선택한다. 미커밋 변경이 있는 로컬 검증용 ZIP도 만들 수 있다. 이 경우 빌드에 경고가 표시되며 공개할 수 없다. 최종 커밋을 깨끗하게 체크아웃하고 같은 환경에서 다시 빌드한 뒤 아래 명령으로 확인한다.

```powershell
python -B -X utf8 tools/release_package.py --verify-release dist/MonmusuMod-0.9.12.zip
```

검사기는 ZIP 체크섬, BUILD.json의 git_commit과 git_dirty, 동봉 매니페스트, 대응 소스 ZIP의 source_archive_sha256과 소스별 실제 내용을 대조한다. 출력한 커밋과 배포 태그의 대상이 일치하는지 확인한다. 과거 ZIP을 재검증할 때는 해당 태그를 사용한다. 후속 문서 커밋이나 체크아웃의 줄바꿈 차이도 소스 바이트 대조에 영향을 준다. 공개 CDN 매니페스트가 동봉본과 일치한 뒤 자동 갱신을 켜고 두 번 기동해 확인한다.

## 0.9.12 통합 설치기

일반 사용자는 설치용 ZIP 전체를 게임 폴더 밖에 풀고 `Setup.exe`를 실행한다. [설치 및 복원 안내](../plugin/README_KO.md)를 참고한다.

빌드 PC는 Windows x64, .NET Framework 4.8과 Windows PowerShell 5.1이 필요하다. 빌드 전 `tools/setup_package.py --fetch`가 `plugin/Setup/loader.json`에 고정된 공식 배포본과 구성요소 소스 ZIP을 `work/099/deps/`에 준비한다. 이미 같은 파일이 있으면 다시 받지 않는다. 오프라인 빌드는 해당 폴더에 네 파일을 직접 준비하고 첫 명령을 생략한다. 게임 설치본의 로더나 생성된 interop은 패키지로 복사하지 않는다.

`tools/setup_package.py`는 설치·복원 스크립트를 공통 함수와 함께 Setup.exe 리소스로 컴파일한다. GUI와 명령행이 같은 코드를 실행한다. 사용자 셸이나 프로필, 정책 변경은 필요 없다. BepInEx 최초 실행 시 게임용 interop 생성과 Unity 라이브러리 다운로드에 시간이 걸릴 수 있다.

BUILD.json에는 설치 대상과 로더, PS1 세 파일 및 안내문 해시가 있다. Setup.exe는 내장 스크립트를 사용하고 직접 실행하는 Install.ps1은 외부 스크립트 세 파일을 대조한다. Setup.exe가 BUILD.json의 해시를 포함하므로 자기 자신은 목록에서 제외한다. 공지와 대응 소스는 notices에 둔다. 패키징 시 Setup.exe와 notices를 포함해 최종 ZIP의 모든 파일을 대조하고 SHA256SUMS를 생성한다.

### 로더 복구와 회귀 시험

- 설치본의 `installation.id`에서 시작해 활성 설치 기록의 `loader_origin`을 찾는다. 구형 업데이트는 백업 내부 `previous/installation.id`로 추적한다. 최초 설치의 `loader`만 순정 복원의 제거 근거가 된다.
- `Setup.exe plan|apply|repair|restore <게임 폴더>`가 각각 상태 조회, 설치, 로더 단독 복구, 직전 설치 복원을 수행한다. 복구는 최초 설치본과 같은 로더 해시 목록이 필요하며 복구 이력을 최초 백업에 별도로 보존한다.
- 변경한 정상 INI는 복구 직전 해시로 재검증하며 최초 설치 기록은 수정하지 않는다. 사용자 로더는 실행하지 않고 핵심 파일의 PE 구조를 확인한다. 구조 확인만으로 손상 전체나 실행 호환성을 판정할 수 없다.
- 백업 보관은 현재 단계를 유지하며 과거 단계의 previous를 분리할 때 archived.json에 경로·파일 목록 해시·이전 ID를 남긴다. 복원 전에 전체를 재검증한다. 복원 완료된 기록은 통째로 보관할 수 있다.
- Windows에서 `python -X utf8 -m unittest discover -s tools -p test_setup.py -v`로 검사한다. 의존성이 준비되면 실제 로더를 사용한다. 오프라인 CI는 모의 로더와 임시 패키지로 Setup.exe를 컴파일해 검사한다.
- 정식 배포 시 루트 README의 직접 다운로드 링크와 SHA256SUMS 링크는 해당 릴리스 파일이 공개된 뒤 교체한다.

## 저장소 기준

빌드 입력은 저장소의 translations/ko, translation/images, plugin/Fonts와 plugin/THIRD_PARTY다. 작업자의 translation/state나 원본 게임 자료는 텍스트·이미지 내보내기에 필요하지 않다. 실제 DLL을 컴파일할 때만 게임과 BepInEx IL2CPP interop이 필요하다. 원본 게임 DLL은 묶지 않는다.

```powershell
python -X utf8 tools/setup_package.py --fetch
python -X utf8 tools/update/cli.py preflight --report reports/preflight.json
python -X utf8 tools/build_manifests.py --check
python -X utf8 tools/release_package.py
python -X utf8 -m unittest discover -s tools -p test_release_package.py -v
python -X utf8 tools/update/cli.py mod-package --published --out dist/check/data
pwsh -File plugin/Build.ps1 -Published -GameDir (Join-Path $HOME 'mnms_td_r18')
```

--published는 로컬에 체크아웃한 배포 파일과 manifest의 일치 여부를 확인한다. 생략하면 원본과 작업 상태가 있는 작업자용 경로로 간다. Build.ps1은 새 폴더에서 빌드하고 ZIP 내부 파일을 다시 읽어 대조한 뒤 dist/MonmusuMod, 버전별 ZIP과 SHA256SUMS를 함께 교체한다. 이전 결과는 dist/.previous-*에 남긴다. BUILD.json은 설치용 파일과 스크립트의 SHA-256을 담고, SHA256SUMS에는 최종 ZIP의 해시와 파일명을 기록한다. 두 파일 모두 무결성을 비교하는 용도다. 전자서명을 제공하지 않는다.

공개 전에는 버전별 ZIP과 SHA256SUMS를 한 쌍으로 보관한다. Release 빌드에서는 두 DLL에 디버그 심볼 경로를 내장하지 않는다. 플러그인 선언, 두 프로젝트 버전, 배포 안내의 버전이 일치해야 한다. 배포 경로 교체 실패 시 완료한 이동을 역순으로 취소한다. 잠금이 계속되면 오류에 표시된 이전 경로를 보존하고 확인한다.

## 작업 폴더 정리

빌드 과정에서는 이전 산출물을 자동 삭제하지 않는다. 빌드가 끝나면 저장소 루트에서 아래 첫 명령으로 후보를 확인한다. 두 번째 명령은 새 ZIP의 설치·복원과 해시 확인을 마친 뒤 별도로 실행한다. 검사와 정리 중에는 빌드나 대상 폴더 편집을 멈춘다.

~~~powershell
python -B -X utf8 tools/release_package.py --list-previous --keep 2
python -B -X utf8 tools/release_package.py --prune-previous --keep 2
~~~

- `--keep`은 풀어 둔 이전 빌드 중 보관할 개수다. 기본은 상위 폴더 수정 시각이 최신인 두 개다. 0이면 모두 검사한다.
- 대상은 `dist/.previous-<32자리 소문자 16진수>/MonmusuMod/`에 한정한다. 같은 폴더의 버전별 ZIP을 우선하고, 없으면 `dist/`의 해당 버전 ZIP을 대조한다. 모든 파일의 경로·크기·SHA-256이 같아야 정리한다. 링크, 추가 파일, 누락, 손상 등으로 검증하지 못한 폴더는 `SKIP` 사유를 확인하고 보존한다.
- ZIP, 체크섬과 현재 빌드는 유지한다. 설치 백업은 게임 폴더에 별도로 보관한다. [설치기 백업 관리](../plugin/README_KO.md)에서 확인한다.
- 작업 폴더에서는 승인 장부, 원문과 검수 이력, HOLD와 사용자 제외 기록, 원본·제작 근거, 진행 중인 작업, 최신 검증 회차와 그 보고서가 참조하는 원격 목록을 유지한다. 검증용 복제본은 미커밋·무시 파일을 점검하고 고유 기록과 Git 이력을 보관한 뒤 정리한다.

## 이미지 갱신

translation/images/reviews.json의 규칙 ID, 원래 검수 ID, 검수 근거, 규칙 전체 해시와 PNG 해시가 일치하는 항목만 담는다. 새 검수 결과는 근거를 확인한 후 목록에 명시적으로 반영한다. 로컬 검수 상태는 그대로 보존한다. exclusions.json은 사용자가 제외한 해당 판의 01·06·17번 원본 세 장에만 적용한다. 이름, 등장인물, 다른 일러스트로 확대하지 않는다.

```powershell
python -X utf8 tools/image_release.py --catalog $reviewedDirectory
python -X utf8 tools/build_manifests.py
```

위 두 명령은 검수된 변경을 저장소에 준비할 때만 사용한다. 일반 빌드에서는 실행하지 않는다. PNG는 translations/ko/images/ 아래 SHA-256별로 하나씩 보관하고 manifest가 참조하는 파일만 패키지로 내보낸다. v1 텍스트 필드는 유지한다. artwork_v2에는 images.json과 PNG별 해시를 둔다. 구버전은 확장 필드를 건너뛴다. 새 클라이언트는 이전 캐시와 별도 경로를 쓰며 현재 선택본에 v2가 있으면 이를 누락한 원격 판으로 교체하지 않는다. 시작할 때는 이미지 목록을 읽고 PNG는 실제 요청 시 판별하고 검증한다.

## 폰트와 설치

plugin/Fonts/Runtime의 네 번들 및 두 메트릭과 THIRD_PARTY의 고지를 ZIP에 포함한다. 문자 집합이 달라지면 [빌드 안내](../plugin/Fonts/README_KO.md)에 따라 두 TMP 아틀라스를 확인한 뒤 bundles.json, corpus.sha256, 메트릭을 함께 갱신한다. 번들과 DLL은 ZIP으로 교체하고 텍스트와 이미지는 실행 중 선택한 manifest를 따른다.

ZIP의 `payload/`에는 설치할 모드 파일만 둔다. 루트에는 `Setup.exe`, `loader/`, `notices/`, `Install.ps1`, `Restore.ps1`, `Install.Common.ps1`, `README_KO.md`, `BUILD.json`을 둔다. 세 PowerShell 스크립트는 Windows PowerShell 5.1의 한글 호환을 위해 UTF-8 BOM을 포함한다. 새로 생성하는 JSON, 설치 ID, 설정은 BOM 없는 UTF-8로 쓰고 복원할 기존 파일은 원본 바이트를 보존한다.

`install.json`의 `manifest_sha256`은 동봉한 `payload/data/manifest.json` 원본 바이트의 SHA-256이다. 런타임의 `TranslationPackage.Identity`와 같은 기준이며 DLL·폰트 변경이나 버전의 선후 관계를 나타내지 않는다.

모의 설치·실패·복원은 저장소 루트에서 다음과 같이 시험한다. 두 번째 쌍은 ZIP을 별도 폴더에 푼 뒤 실제 동봉 파일로 설치와 복원을 시험한다. 실제 게임은 종료해 둔다. 각 시험이 성공하면 해당 실행에서 만든 `work/phase14/<실행 ID>`와 임시 보관 폴더만 정리한다. 실패 시 또는 `-KeepArtifacts`를 지정한 경우 조사용으로 보존한다.

```powershell
powershell.exe -NoProfile -File plugin/Test-Install.ps1
pwsh -NoProfile -File plugin/Test-Install.ps1
$testPackage = Join-Path 'work' ('release-check-' + [guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath 'dist/MonmusuMod-0.9.12.zip' -DestinationPath $testPackage -ErrorAction Stop
powershell.exe -NoProfile -File plugin/Test-Install.ps1 -PackageDir $testPackage
pwsh -NoProfile -File plugin/Test-Install.ps1 -PackageDir $testPackage
```

[설치와 복원](../plugin/README_KO.md)을 따른다. 게시 전에는 동봉본으로 기동해 F2 전환을 확인한다. 공개 후에는 커밋 고정, 다음 실행에서 새 판 선택, 변경된 PNG만 지연 취득하는 동작을 따로 확인한다. 빌드와 CI는 PR, 태그, 릴리스 또는 CDN 갱신을 실행하지 않는다.
