# 몬스터 소녀 TD X 한국어 패치 · MonmusuMod

[![최신 정식 버전](https://img.shields.io/github/v/release/kekwkekw/monmusu-td-ko?label=Release)](https://github.com/kekwkekw/monmusu-td-ko/releases/latest)
![Windows x64](https://img.shields.io/badge/Windows-x64-0078D4)
[![AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-267759)](docs/LICENSING_KO.md)
[![빌드 및 검사](https://github.com/kekwkekw/monmusu-td-ko/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/kekwkekw/monmusu-td-ko/actions/workflows/validate.yml)

Windows PC판을 위한 **비공식 한국어 패치**입니다. 시나리오, 메뉴, 캐릭터·장비·스킬 설명과 게임 내 이미지에 한국어를 적용합니다. 플레이 중 **F2**를 누르면 같은 화면에서 일본어 원문과 비교할 수 있습니다.

**[MonmusuMod 0.9.11 설치용 ZIP 다운로드 · 약 676 MiB](https://github.com/kekwkekw/monmusu-td-ko/releases/download/v0.9.11/MonmusuMod-0.9.11.zip)** · [릴리스 노트](https://github.com/kekwkekw/monmusu-td-ko/releases/tag/v0.9.11) · [SHA256SUMS](https://github.com/kekwkekw/monmusu-td-ko/releases/download/v0.9.11/SHA256SUMS)

**0.9.10 이하를 사용 중이라면 설치용 ZIP으로 업데이트해 주세요.** 새해 번역을 자동으로 받았더라도 미션 창의 F2 전환과 공용 이미지 표시 개선은 새 패치를 설치해야 적용됩니다. 기존 패치는 그대로 두세요.

**처음 설치할 때도 `Setup.exe` 하나면 됩니다.** BepInEx 6 IL2CPP가 포함되어 있어 따로 설치하거나 PowerShell 명령을 입력할 필요가 없습니다.

[설치 방법](#설치-방법) · [주요 기능](#주요-기능) · [단축키](#단축키) · [업데이트와 복원](#업데이트와-복원) · [문제 해결](#문제-해결) · [변경 이력](CHANGELOG.md)

## 설치 방법

Windows x64 PC판용입니다. 설치기는 .NET Framework 4.8에서 실행됩니다.

1. 게임을 완전히 종료하고 위의 **설치용 ZIP**을 받으세요. 릴리스의 `Source code`와 저장소의 `Code → Download ZIP`에는 설치기가 없습니다.
2. `MonmusuMod-0.9.11.zip` **전체**를 게임 폴더 밖의 새 폴더에 풀어 주세요. `Setup.exe`와 `payload`, `loader` 폴더는 함께 두세요.
3. 압축을 푼 폴더에서 **Setup.exe**를 더블클릭하세요. 게임 경로가 비어 있거나 다르면 **찾아보기**에서 `monster_musume_tdx.exe`를 선택하세요.
4. 처음이면 **설치**, 기존 사용자라면 **업데이트 / 다시 설치**를 누르세요. 개인 설정은 유지됩니다. **로더 복구**가 표시되면 창에 나온 파일명을 확인하고 [복구 안내](#문제-해결)에 따라 복구한 뒤 업데이트하세요.
5. 설치가 끝나면 평소처럼 게임을 실행하세요. **F1**로 설정창을 열고 **F2**로 한국어와 일본어를 전환할 수 있습니다.

BepInEx를 처음 설치한 경우 첫 실행 때 인터넷 연결이 필요합니다. 게임용 파일을 준비하는 동안 시작이 늦어질 수 있습니다.

<details>
<summary>선택 사항 · 다운로드한 ZIP의 SHA-256 확인하기</summary>

같은 릴리스의 ZIP과 `SHA256SUMS`를 한 폴더에 받고, 그 폴더에서 PowerShell을 열어 다음 명령을 실행하세요.

```powershell
Get-FileHash .\MonmusuMod-0.9.11.zip -Algorithm SHA256 | Select-Object -ExpandProperty Hash
Get-Content .\SHA256SUMS
```

첫 번째 출력과 두 번째 출력에서 파일명 앞의 해시가 대소문자를 제외하고 일치하는지 확인하세요. 다르면 설치를 중단하고 공식 릴리스에서 두 파일을 다시 받으세요.

</details>

## 주요 기능

- **한국어 번역** — 0.9.11에는 시나리오 4,296장면, UI 문구 1,206건, 게임 데이터 번역 77,520건과 이미지 1,308장이 들어 있습니다. F1에서 **이미지 번역**만 끄면 텍스트는 한글로, 그림은 원본으로 볼 수 있습니다.
- **가독성 조절** — 일반 UI와 장식 UI의 글자·테두리 굵기를 조절하고, 대화창 투명도에 맞춰 대사와 이름을 더 선명하게 표시할 수 있습니다.
- **시나리오 감상** — CG를 최대 3.5배로 확대하고, 대화창과 버튼을 숨긴 상태로 스크린샷을 찍을 수 있습니다.
- **프레임 설정** — 창 제목에 현재 FPS를 표시합니다. 비전투 화면은 FPS 제한을 선택할 수 있고, 전투와 리플레이는 게임 기본 설정을 따릅니다.

<details>
<summary><strong>게임 화면 보기</strong> · 시나리오, 능력치, 전투, 모드 설정</summary>

| 시나리오 | 능력치 및 스킬 설명 |
|:---:|:---:|
| ![토르스의 이름과 한국어 대사](docs/screenshots/story.jpg) | ![능력치와 EX 스킬 설명](docs/screenshots/status.jpg) |
| **전투 리플레이** | **F1 모드 설정** |
| ![전투 중 비용 및 출격 인원](docs/screenshots/battle.jpg) | ![비전투 FPS와 언어 설정](docs/screenshots/settings.jpg) |

개발 중 촬영한 실제 화면입니다. 버전에 따라 설정 항목과 배치가 다를 수 있습니다.

</details>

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

**이전 버전으로 돌아가려면** 게임을 종료하고 **Setup.exe → 이전 상태 복원**을 누르세요. 한 번에 한 단계씩 돌아갑니다. 최초 설치를 되돌릴 때는 다른 모드가 사용하지 않고 설치 기록과 일치하는 동봉 로더도 백업으로 옮깁니다.

**Setup.exe → 백업 관리**에서 날짜와 용량을 확인하고 **선택한 백업 옮기기**를 누르세요. 게임 폴더 밖의 폴더를 선택할 수 있습니다. 같은 드라이브 안에서는 위치만 바뀝니다. 여유 공간을 확보하려면 다른 드라이브를 선택하세요.

- **현재 단계**와 **보존**은 복원과 로더 관리에 필요한 기록입니다. 백업 폴더 전체를 삭제하지 마세요.
- **이전 버전**을 옮기면 설치 기록과 설정은 남습니다. 복원할 때는 보관 드라이브를 연결하고 기존 경로를 유지하세요.
- **이동 중단**이 표시되면 양쪽 사본을 그대로 두고 파일을 사용 중인 프로그램을 닫으세요. 복원 시 설치기가 사본을 다시 확인합니다. 내용이 다르면 자동 복원이 중단됩니다.
- **복원 완료**는 백업 전체를 옮길 수 있습니다. 드라이브가 하나라면 먼저 이 항목에 보관할 파일이나 설정이 남았는지 확인하세요. 다른 드라이브로 복사할 때는 진행률이 표시되고 파일을 검증한 뒤 이동이 완료됩니다.

백업은 게임 폴더의 `BepInEx\MonmusuMod-backups`에 보관됩니다. 설치 중 비활성화한 XUnity 모듈은 복원 후에도 비활성 상태로 남습니다.

[0.9.8 전용 수동 설치·복원 안내](https://github.com/kekwkekw/monmusu-td-ko/blob/v0.9.8/plugin/README_KO.md)

## 문제 해결

- **Windows에서 설치 파일을 차단해요.** 먼저 공식 릴리스에서 받은 ZIP인지 확인하고 위의 SHA-256 검사를 진행하세요. 출처와 해시가 일치하고 ZIP 속성에 **차단 해제**가 표시되면 해제한 뒤 새 폴더에 다시 풀어 주세요. SmartScreen 경고가 계속되거나 출처가 불분명하면 실행을 멈추고 경고 내용을 제보해 주세요. Windows 보안 기능을 끌 필요는 없습니다.
- **로더 복구가 표시돼요.** 백신의 격리 내역과 설치 ZIP 출처를 확인하세요. **로더 복구**는 이 설치기가 넣은 로더에서 변경된 파일을 백업하고 누락되거나 손상된 파일을 복구합니다. 정상적인 Doorstop 설정은 유지합니다. 패치 업데이트는 복구 후 별도로 진행하세요.
- **설치 파일을 찾지 못해요.** ZIP 안에서 바로 실행하지 말고 새 폴더에 전체 압축을 풀어 주세요.
- **F1이 열리지 않아요.** 게임 폴더의 `BepInEx\LogOutput.log`에서 `MM_READY`를 찾아보세요. 기록이 없다면 BepInEx 종류와 설치 경로를 확인하세요.
- **일부 이미지가 일본어로 보여요.** 처음 연 화면에서는 다운로드가 끝날 때까지 잠시 원본이 보일 수 있습니다. 계속 보인다면 F1의 **이미지 번역** 설정을 확인하세요. 게임 업데이트로 원본이 바뀌었거나 번역이 없는 이미지는 일본어로 남을 수 있습니다.

[상세 설정과 설치 오류 안내](plugin/README_KO.md) · [알려진 제약](docs/KNOWN_LIMITATIONS_KO.md) · [문제 제보](https://github.com/kekwkekw/monmusu-td-ko/issues/new/choose)

---

## 참여 및 라이선스

[기여 방법](CONTRIBUTING.md) · [보안 문제 제보](SECURITY.md) · [문서 목록](docs/README.md) · [개발자 안내](docs/DEVELOPER_KO.md)

Copyright (c) 2026 kekwkekw. 자체 코드·도구·설치 스크립트와 권리를 보유한 독자 작성 번역 기여분은 **[AGPL-3.0-only](LICENSE)**로 제공합니다.

게임 제작사·서비스사와 제휴하지 않은 팬 프로젝트입니다. 게임 원문, 고유 명칭, 캐릭터, 일러스트와 가공 UI 이미지의 원작 권리는 각 권리자에게 있으며 이 라이선스로 재허가하지 않습니다. 외부 코드·로더·폰트는 각각의 이용 조건을 따릅니다. [적용 범위](docs/LICENSING_KO.md) · [외부 구성요소와 고지](THIRD_PARTY.md)
