# 몬스터 소녀 TD X 한국어 패치 · MonmusuMod

Windows PC판의 시나리오, 메뉴, 캐릭터·장비·스킬 설명과 게임 내 이미지에 한국어를 적용합니다. 플레이 중 **F2**를 누르면 같은 화면에서 일본어 원문과 비교할 수 있습니다.

**[최신 릴리스 받기](https://github.com/kekwkekw/monmusu-td-ko/releases/latest)** · [0.9.8 설치용 ZIP 바로 받기](https://github.com/kekwkekw/monmusu-td-ko/releases/download/v0.9.8/MonmusuMod-0.9.8.zip) · [0.9.8 파일 확인용 SHA256SUMS](https://github.com/kekwkekw/monmusu-td-ko/releases/download/v0.9.8/SHA256SUMS)

릴리스의 **Assets**에서 `MonmusuMod-버전.zip`을 받으세요. `Source code`와 저장소의 `Code → Download ZIP`에는 설치용 DLL이 없습니다.

[설치 방법](#설치-방법) · [주요 기능](#주요-기능) · [단축키](#단축키) · [업데이트와 복원](#업데이트와-복원) · [문제 해결](#문제-해결)

## 설치 방법

Windows PowerShell 5.1 또는 PowerShell 7을 사용하세요. Python과 .NET SDK는 필요 없습니다.

### 1. BepInEx 준비

게임을 완전히 종료하세요. 아래에서 **게임 폴더**는 `monster_musume_tdx.exe`가 있는 폴더입니다.

- 이미 게임 폴더에 BepInEx 6 IL2CPP가 설치되어 있다면 2단계로 넘어가세요.
- 처음이라면 [BepInEx 공식 설치 안내](https://docs.bepinex.dev/master/articles/user_guide/installation/unity_il2cpp.html)를 따라 **Unity.IL2CPP-win-x64** 빌드를 게임 폴더에 풀어 주세요. 게임을 한 번 실행한 뒤 완전히 종료하세요. BepInEx는 한국어 패치에 포함되어 있지 않습니다.

### 2. 한국어 패치 압축 풀기

**한국어 패치 ZIP은 게임 폴더와 BepInEx 밖의 별도 폴더에** 전부 풀어 주세요. `Install.ps1`, `Install.Common.ps1`, `Restore.ps1`, `BUILD.json`과 `payload` 폴더가 함께 있어야 합니다.

<details>
<summary>압축을 풀기 전에 다운로드한 파일 확인하기</summary>

같은 릴리스의 ZIP과 `SHA256SUMS`를 한 폴더에 받고, 그 폴더에서 PowerShell을 여세요. 0.9.8 기준 명령입니다.

```powershell
Get-FileHash .\MonmusuMod-0.9.8.zip -Algorithm SHA256 | Select-Object -ExpandProperty Hash
Get-Content .\SHA256SUMS
```

두 해시가 대소문자를 제외하고 일치하는지 확인하세요. 출처와 해시를 확인한 ZIP의 속성에 **차단 해제**가 보이면 압축을 풀기 전에 적용하세요.

</details>

### 3. 설치하고 확인하기

`Install.ps1`이 보이는 폴더에서 PowerShell을 열고 아래 두 줄을 실행하세요. 게임을 다른 위치에 설치했다면 첫 줄을 `$game = 'D:\Games\mnms_td_r18'`처럼 실제 경로로 바꾸세요.

```powershell
$game = Join-Path $HOME 'mnms_td_r18'
.\Install.ps1 -GameDir $game
```

**`INSTALLED`**가 표시되면 평소처럼 게임을 실행하세요. **F1**으로 설정창을 열고 **F2**로 한국어와 일본어가 전환되는지 확인하세요.

## 주요 기능

- **한국어 번역** — 0.9.8에는 시나리오 4,262장면, UI 문구 1,204건, 게임 데이터 번역 76,829건과 이미지 1,253장이 들어 있습니다. F1에서 **이미지 번역**만 끄면 텍스트는 한글로, 그림은 원본으로 볼 수 있습니다.
- **가독성 조절** — 일반 UI와 장식 UI의 글자·테두리 굵기를 조절하고, 대화창 투명도에 맞춰 대사와 이름을 더 선명하게 표시할 수 있습니다.
- **시나리오 감상** — CG를 최대 3.5배로 확대하고, 대화창과 버튼을 숨긴 상태로 스크린샷을 찍을 수 있습니다.
- **프레임 설정** — 창 제목에 현재 FPS를 표시합니다. 비전투 화면은 FPS 제한을 선택할 수 있고, 전투와 리플레이는 게임 기본 설정을 따릅니다.

## 단축키

| 조작 | 기능 |
|---|---|
| **F1** | 모드 설정 열기. 마이페이지의 **메뉴 → 모드 설정**에서도 열 수 있습니다. |
| **F2** | 한국어 ↔ 일본어 전환. 다음 실행의 시작 언어는 F1에서 저장하세요. |
| **F3** | 비전투 FPS 제한을 게임 기본 → 30 → 60 → 120 → 240 순으로 변경 |
| **F12** | 게임 폴더의 `Screenshots`에 PNG 저장 |
| 휠 또는 숫자패드 **+ / −** | 시나리오 CG 확대·축소 |
| 왼쪽 드래그 또는 **I / J / K / L** | 확대된 그림 이동 |
| **R** 또는 휠 클릭 | 배율과 위치 초기화 |
| **Space** / **A** | 대화창 숨김·표시 / 자동 진행 전환 |
| **↑** / **↓** | 대사 로그 열기 / 닫기 |

## 업데이트와 복원

**번역 데이터**는 기본적으로 게임을 시작할 때 자동으로 확인하고, 새 번역을 받으면 다음 실행부터 적용합니다. **모드 DLL이나 폰트**가 바뀌면 [최신 릴리스](https://github.com/kekwkekw/monmusu-td-ko/releases/latest)의 ZIP을 새 폴더에 풀고 설치 절차를 반복하세요. 기존 FPS, 글자 굵기, 자동 갱신 주소 설정은 유지됩니다.

**이전 상태로 복원**하려면 게임을 종료하고 설치에 사용한 폴더에서 아래 명령을 실행하세요. 설치할 때와 같은 게임 경로를 지정하세요.

```powershell
$game = Join-Path $HOME 'mnms_td_r18'
.\Restore.ps1 -GameDir $game
```

처음 설치한 경우에는 모드가 백업 폴더로 이동합니다. 백업은 게임 폴더의 `BepInEx\MonmusuMod-backups`에 보관됩니다. 설치 중 비활성화한 XUnity 모듈은 복원 후에도 비활성 상태로 남습니다.

## 문제 해결

- **F1이 열리지 않아요.** 게임 폴더의 `BepInEx\LogOutput.log`에서 `MM_READY`를 찾아보세요. 기록이 없다면 BepInEx 종류와 설치 경로를 확인하세요.
- **일부 이미지가 일본어로 보여요.** 처음 연 화면에서는 다운로드가 끝날 때까지 잠시 원본이 보일 수 있습니다. 계속 보인다면 F1의 **이미지 번역** 설정을 확인하세요. 게임 업데이트로 원본이 바뀌었거나 번역이 없는 이미지는 일본어로 남을 수 있습니다.

[상세 설정과 설치 오류 안내](plugin/README_KO.md) · [문제 제보](https://github.com/kekwkekw/monmusu-td-ko/issues)

---

번역 작업에 참여하거나 직접 빌드하려면 [개발자 안내](docs/DEVELOPER_KO.md)를 참고하세요.
