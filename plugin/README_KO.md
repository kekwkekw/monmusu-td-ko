# 몬타디 한국어 번역 플러그인

BepInEx 6 / IL2CPP용 MonmusuMod 0.9.8. 동봉 데이터는 4,262장면·164,090행(HOLD 0행), Names 825건, UI 1,204건, Master 번역 키 76,829건, 이미지 규칙 1,945개(PNG 1,253개)다. 갱신 후 수량은 기동 로그와 해당 판의 manifest를 따른다.

창 제목의 FPS는 최근 측정값이다. 전투와 리플레이 진입·복귀 시 새 표본이 모이면 다시 표시한다. 최초 다운로드 본문과 진행 문구는 게임이 계산한 용량·건수를 유지한다. 수신·전용 무기 설명은 표시 위치와 실제 수치가 일치하는 원문·번역 쌍으로 전환한다.

## 이미지 적용

`monmusu-images-v2`는 화면 경로와 캔버스를 확인하고 Common·Event 스프라이트 원본 영역 또는 독립 텍스처 전체의 RGBA 해시로 번역 PNG를 고른다. 등록되지 않은 Common 이름이라도 영역이 이동했을 뿐 원화와 여백·회전이 같으면 연결할 수 있다. 서로 다른 번역 후보가 남거나 근거가 없으면 원본을 표시한다. Battle·BattleResult는 전투 중 GPU 읽기를 피하려고 검토한 게임 자산 버전, 아틀라스 이름·크기, 영역·회전·여백이 모두 같을 때만 사전 검토한 원화를 사용한다.

독립 텍스처를 그대로 감싼 스프라이트는 투명 여백이 잘려 있어도 원래 캔버스 크기, 회전과 오프셋을 확인한 뒤 전체 텍스처로 대조한다. 이때도 실제 표시 영역은 별도로 추적한다. 아틀라스나 일부 영역을 따로 쓰는 스프라이트에는 이 경로를 적용하지 않는다.

버튼의 기본 그림과 강조·누름 그림이 같으면 같은 버튼에서 검증이 끝난 한글 스프라이트를 즉시 재사용한다. 원본이나 적용 경로가 달라지면 기존 판정 절차를 다시 거친다.

프레임당 최대 한 번, 262,144픽셀 이하로 나눠 읽는다. 전투 중에는 새로운 GPU 읽기를 시작하지 않는다. `MM_IMAGE_VERSION`은 게임과 카탈로그 버전, `MM_IMAGE_MATCH`는 원화별 판정, `MM_IMAGE_PROBE`는 읽기 횟수와 소요 시간이다. F2로 일본어를 켜면 진행 중인 조각 읽기를 취소한다.

배포판은 manifest의 `artwork_v2` 항목에서 검수 목록과 PNG를 읽는다. 별도 미리보기 폴더 없이 동작한다. 원본이 판별값과 다르면 일본어를 유지한다.

## 모드 설정과 단축키

| 조작 | 기능 |
|---|---|
| F1 | 모드 설정을 연다. 전투·리플레이 중에는 게임을 먼저 일시정지한다. 마이페이지의 **메뉴 → 모드 설정**도 같은 창을 연다. **저장**하면 다음 실행에도 적용된다. **취소**, ×, F1, Esc는 변경을 취소한다. |
| F2 | 현재 실행 중에만 한국어와 일본어를 전환한다. 화면 위쪽에 선택 언어가 잠시 표시된다. 다음 실행 언어는 F1에서 지정한다. |
| F3 | 비전투 화면의 제한을 게임 기본 → 30 → 60 → 120 → 240 FPS 순으로 바꾸고 저장한다. 초기값은 60이다. 전투와 리플레이 중에 고른 값은 비전투 화면으로 복귀하면 적용된다. |
| 휠 또는 숫자패드 + / - | 시나리오 그림을 1~3.5배로 확대·축소한다. F1에서 끄면 원래 휠 조작을 사용한다. |
| 왼쪽 드래그 또는 I / J / K / L | 확대 중 그림을 움직인다. I는 위, J는 왼쪽, K는 아래, L은 오른쪽이다. R 또는 휠 클릭으로 배율과 위치를 초기화한다. |
| Space, A, ↑ / ↓ | 대화창 숨김·표시, 자동 진행 전환, 로그 열기·닫기 |
| F12 | 게임 폴더의 `Screenshots`에 PNG를 저장한다. 시나리오 대사 화면에서는 촬영할 때만 대화창과 버튼을 숨긴다. |

일반 대화창은 게임 설정을 따른다. **CG 대화창 투명도**를 **연동**으로 두면 같은 값을 사용한다. 슬라이더나 ± 버튼으로 1% 단위로 조정하면 CG 구간에만 적용하며 100%에서 배경이 투명해진다. **대사 가독성**을 **자동**으로 두면 배경 투명도 50% 이상에서 대사의 외곽선을 강조하고 이름은 밝은 굵은 글자와 짙은 테두리로 표시한다. 모드 설정은 `BepInEx/config/kekwkekw.monmusu.ko.cfg`에 저장한다.

F2는 시나리오의 승인행과 화면 표시를 연결하며 분기와 음성은 유지한다. Master 필드는 프레임별로 나누어 바꾼다. 여러 원문이 하나의 번역으로 겹치거나 화면에서 문장을 조합하면 갱신 후 해당 화면을 다시 열어야 할 수 있다. 번역이 없는 부분은 원문을 유지한다.

### 한글 장식 UI 자간

짧은 한 줄 장식 문구는 한국어로 표시할 때 일본어용 위치·폭 태그를 걷어내고 메이플스토리 Bold의 글자 여백과 버튼 폭에 맞춰 자간을 조절한다. 두 글자 버튼은 외곽선이 붙지 않도록 간격을 더 둔다. ‘육성&상세’나 ‘EX 스킬’처럼 기호나 약어가 들어간 표기도 지원한다. 숫자·아이콘·여러 줄 문구와 이미지에는 이 보정을 적용하지 않는다. 번역 파일은 그대로 유지하며 F2로 일본어를 켜면 원래 태그와 자간을 복원한다.

### 한글 UI 굵기

**F1 → 한글 UI 굵기**에서 일반·장식 UI의 글자와 테두리, 무테 UI의 글자를 조절한다. **화면 보기**로 설정창을 접어 결과를 보고, 우하단 **설정으로**를 눌러 돌아온다. 슬라이더와 ± 버튼은 0.01 단위로 움직이며 조절하면 **직접 설정**으로 전환된다. 아래 수치는 마지막 직접 설정값이며 프리셋을 바꿔도 유지된다.

| 모드 | 일반 글자 / 테두리 | 장식 글자 / 테두리 | 무테 글자 |
|---|---|---|---|
| 기존 | 0.7.0 표시 유지 | 기존 유지 | 기존 유지 |
| 균형 (기본) | 0.36 / 0.36 | 0.31 / 0.31 | 0.08 |
| 강조 | 0.40 / 0.36 | 0.35 / 0.33 | 0.10 |
| 직접 설정 | 0~0.45 / 0~0.40 | 0~0.45 / 0~0.40 | 0~0.20 |

표는 대표 재질의 TMP 설정값이다. 균형·강조에서는 테두리와 아래쪽 그림자가 있는 메이플스토리 장식 글자에 그림자 거리도 보정한다. 직접 설정은 이전에 저장한 값과 기본 그림자를 유지한다. 얇은 일반 테두리는 균형·강조에서 원래 비율을 살리고, 무테에는 테두리를 추가하지 않는다. `[UiWeight]` 설정에서 `Mode`는 표 순서대로 0~3이며 수치는 화면 표시값의 100배인 정수로 저장한다.

한국어 모드에서 한글 보조 글꼴이 그려지는 부분의 재질만 복제한다. 일본어 원본, 기본 글꼴의 숫자·영문, 이미지, 시나리오 대사에는 이 굵기를 적용하지 않는다. 도감의 한글 스토리 제목은 세로 공간을 확보하고 긴 제목에는 게임의 자동 축소를 유지한다. 프로필 소개문은 줄 간격을 줄인다. F2 일본어 전환과 **기존** 모드에서는 두 레이아웃 보정을 해제한다.

## 실행 환경

0.4.1부터 게임 업데이트로 달라지는 Master 코루틴을 소유 타입과 메서드 구조로 찾는다. Novel, ScenarioSettings, Master, UI, UiWeight, Images, ScenarioZoom, ModMenu, FrameLimit을 별도로 설치한다. 0.9.3 실기 환경에서 시작 로그 `MM_READY`는 `groups=9/9`와 `hooks=32`를 기록했다. `MM_HOOK_GROUP_FAILED`는 표시된 그룹이 설치되지 않았다는 뜻이다. `MM_UI_WEIGHT`는 처음 보정된 재질의 원래 값과 적용값을 모드와 용도별로 기록한다.

0.9.3부터 `FrameLimit`은 장면 전환과 전투 시작 시 모드가 변경한 FPS와 수직동기화 설정을 해제한다. 전투 인스턴스가 살아 있거나 장면을 확인하지 못하면 게임의 설정을 따른다. 로그에서 `MM_FPS_SCENE`은 화면 전환을, `MM_FPS`의 `requested=0`은 모드 제한 해제를 뜻한다. `MM_FPS_SAMPLE`은 전환 직후 약 1초간의 평균이므로 로딩 지연이 포함될 수 있다.

0.9.6에서는 유닛·EX 스킬·수신 상세의 시간 표시를 구성하는 동안 게임의 원래 목표 FPS를 사용한다. 게임이 프레임 수를 초로 환산할 때 비전투 FPS에 따라 값이 잘리던 현상을 막는다. 표시가 끝나면 선택한 FPS로 즉시 복귀한다. 이 처리는 F2 양쪽 언어에 적용되며 전투 스킬 데이터는 변경하지 않는다.

버튼이 같은 그림을 다시 지정하거나 눌림 상태를 해제했다가 복원할 때는 이미 판별해 둔 한글 그림을 같은 프레임에 다시 연결한다. 원본이나 사용 위치가 달라지거나 캐시에 그림이 없으면 기존 이미지 판별 절차를 따른다. 버튼 상태 변경 중에는 픽셀을 읽거나 PNG를 디코딩하지 않는다.

시나리오의 **설정** 버튼은 Log와 같은 배경을 사용하며 F2로 원문을 표시하면 **Config**로 바뀐다. 대화·음량·CG 투명도·한글 UI 굵기의 슬라이더는 게임 음량 옵션의 양쪽 버튼과 눈금을 사용한다. 첫 눈금과 마지막 눈금은 손잡이 중심이 이동하는 양 끝에 맞춘다.

시나리오에서 Skip 왼쪽의 **설정**을 누르면 대화·음량·모드 설정·한글 UI 굵기가 한 목록에 나온다. 마우스 휠, 드래그, 오른쪽 스크롤바로 이동하거나 상단에서 원하는 항목을 누른다. **저장**은 원래 시나리오 설정의 복귀 동작으로 게임 설정을 저장하고 바뀐 모드 옵션은 모드 설정 파일에 기록한다. **시나리오 기본값 복원**은 게임의 기본값을 불러온다. **선택지에서 스킵 해제**를 켜면 선택지에서 자동으로 건너뛰기를 멈춘다.

`ScenarioSettings`는 `AdvScene`에서 원래 설정을 읽기 직전에 `AdvConfig.dontUseSystemSaveData=false`를 적용한다. 대사 속도와 대화창 투명도는 게임의 Utage 시스템 파일에 저장된다. `MM_ADV_SETTINGS`에서 설정 버튼과 저장 사용 여부, 투명도와 출력 속도를 확인할 수 있다. 음량과 전체 화면의 별도 저장 정책, 시나리오 진행 저장·불러오기 버튼은 그대로 둔다.

0.5.0에서는 로컬 패키지로 먼저 기동하고, 일반 이미지 파일과 장면은 필요할 때 불러온다. 이미지 6개 후크는 기본 Sprite, override, RawImage와 UV 변경을 감시한다. PNG 읽기와 검증은 별도 작업자 최대 4개에서 처리하고, Unity 메인 스레드에서 프레임당 최대 2개를 디코딩한다. 바이트 캐시 목표는 16 MiB, 디코딩된 텍스처 목표는 64 MiB다. 표시 중이거나 읽는 중인 항목은 한도를 초과할 수 있다. 별도로 `Images.LocalDirectory`를 지정한 경우에만 로컬 시각 검토본을 사용할 수 있다. 미리보기 데이터와 게시용 데이터는 같은 검수 상태로 간주하지 않는다. [크롤러 연결과 이미지 구성](../docs/IMAGE_REBIND_KO.md)을 참고한다.

원본과 화면을 다시 대조하는 로컬 회귀 테스트는 `dotnet run --project plugin/ImagePresentation.Tests -c Release`로 실행한다. 가상 Unity 객체를 사용하므로 실제 디코딩과 화면 표시는 별도 확인한다.

## 빌드

저장소 루트에서 PowerShell 7.2+, Python 3.14+, .NET SDK와 .NET 6 런타임을 사용한다. BepInEx 6 IL2CPP가 게임의 interop을 생성한 상태여야 한다.

```powershell
pwsh -File plugin/Build.ps1 -Published -GameDir $game
```

$game은 게임 설치 폴더다. -Published는 저장소의 배포 파일을 읽으며 인터넷 게시 동작은 없다. -Offline은 로컬 NuGet 캐시를 사용한다. dist/MonmusuMod/와 버전별 ZIP이 생성된다.

## 적용 방식

- `StoryDataBase.PlayStoryAdv`에서 대상 장면을 준비하고, `AdvChapterData.BootInit`과 `AdvScenarioData.Init`에서 함께 컴파일할 장면을 확인한다. `AdvImportScenarioSheet.CreateCommandList` 직전에 exact grid 이름, 헤더, 배열 행 위치, serialized rowIndex, 원문 셀 전체를 대조한다. 실기에서 호출되지 않은 `AdvImportBook.BootInit`에는 의존하지 않는다.
- 승인된 Text 셀만 메모리에서 치환한다. 같은 JP의 다른 행은 합치지 않으며, 재초기화는 중복 적용하지 않는다. HOLD/미검수/원문 불일치는 현재 게임 텍스트를 유지한다.
- 문자열 배열 기록은 native `Il2CppSystem.Array.SetValue`를 사용한다. 설치 interop의 `Il2CppStringArray` 인덱서에는 GC write barrier가 없어 직접 포인터 쓰기를 사용하지 않는다.
- 이름은 대사창/백로그의 표시 Text에서만 exact Names로 바꾼다. 캐릭터 ID인 Arg1, 선택지 분기, Voice, PageCtrl은 바꾸지 않는다.
- 원본 book 파일을 고치지 않는다. Utage의 본문 파싱, 타자 표시, 백로그, 저장 과정에는 변환된 Text가 전달되는 구조다. 해당 경로의 실제 호출과 저장/로드 동작은 실기 확인 항목이다.
- 한글이 있는 Utage 본문·이름·선택지·백로그에는 설치된 전용 폰트를 사용하고, 지정되지 않은 경우 설정된 동적 폰트를 사용한다.
- master는 게임의 `ntd.database.DataBaseManager.Preload`/`PreloadBeforeTitle` 코루틴 완료 시 등록된 ScriptableObject의 exact asset name·native class·field·JP를 모두 대조한다. UI 설치 후 가챠 상세, 도감 설명, 보조 스킬, EX 스킬의 지원되는 설명 필드는 원문을 유지하고 해당 화면에서 번역한다. EX 수치는 게임이 산출한 값을 사용한다. 그 외 필드는 기존 방식으로 일치한 캐시 문자열만 바꾼다. ID, kana, 연결 키는 번역하지 않는다. Unity AssetBundle getter 자체는 hook하지 않는다.
- 일반 UI는 exact JP만 치환한다. 입력 필드와 Utage 본문/이름/백로그/선택지는 별도 경로로 보호한다. Unity Text에는 동적 한글 폰트를, TMP에는 원래 폰트를 유지하면서 별도 TMP 번들의 한글 fallback을 적용한다. 이미지 글자는 이 경로로 변경되지 않는다.

## 설치와 복원

게임을 종료하고 ZIP을 게임 폴더 밖에 압축 해제한다. 압축 해제한 디렉터리에서 다음을 실행한다.

```powershell
$game = Join-Path $HOME 'mnms_td_r18'
./Install.ps1 -GameDir $game
```

동봉본만 사용할 때는 설치 명령 끝에 -CdnBaseUrl '' 를 붙인다. 생략하면 기존 CDN 설정을 유지하고 새 설정은 기본 GitHub 주소를 쓴다. 설치 시 data와 fonts를 동봉 경로로 지정하고 Images.LocalDirectory를 비운다. 이전의 개인 설정 중 FPS와 UI 굵기 등은 유지한다.

기존 플러그인과 설정은 BepInEx/MonmusuMod-backups/ 아래 설치 ID별로 보관한다. 복원하려면 게임을 닫고 같은 디렉터리에서 다음을 실행한다.

```powershell
./Restore.ps1 -GameDir $game
```

기존 설치가 없었다면 새 모드를 백업 폴더로 옮긴다. 설치 중 비활성화한 XUnity 두 모듈은 복원 후에도 비활성 상태를 유지한다.

`BepInEx/LogOutput.log`에서 확인할 항목:

- `MM_READY`: 선택한 패키지, 등록 시나리오 수와 실제 로드 수, 이름/UI/master 수. 시작의 `loaded_scenarios=0 rows=0`은 정상이다.
- `MM_EDITION`에 이번 실행에서 사용하는 manifest 해시와 CDN 사용 여부가 기록된다. `MM_CDN_PIN`은 조회한 GitHub 커밋, `MM_CDN_STAGED`는 다음 실행용 준비 결과다. `for_next_launch=True`이면 재실행 시 새 데이터를 사용한다.
- `MM_CDN_REQUEST` / `MM_CACHE_HIT` / `MM_CACHE_REUSE`: 실제 요청과 해시가 일치하는 캐시 재사용.
- `MM_NOVEL_READY` / `MM_NOVEL_FAILED` / `MM_NOVEL_DEADLINE`: 개별 장면 준비, 실패 또는 진입 대기 만료. 만료된 진입에서는 해당 grid를 원문으로 컴파일한다.
- `MM_MASTER_SCAN`에서 탐색한 객체 수, 테이블 선택 수, 변경 필드 수를 확인한다. 개별 `MM_MASTER_APPLIED`는 디버그 로그에 남긴다. `MM_MASTER_FIELD_MISSING`과 `MM_MASTER_FAILED`는 필드 누락이나 적용 실패를 표시한다.
- `MM_UI_APPLIED`: UI renderer와 exact JP 해시. `MM_TMP_FONT_READY`는 TMP 한글 fallback 준비.
- `MM_GRID`: 첫 로드에서 `applied=26`, `mismatch=0`; 다음 준비 경로에서는 `already=26`이 정상이다.
- `MM_FONT_READY`: 한국어 폰트 준비. `MM_FONT_GLYPH_MISSING`은 누락 글리프를 표시한다.
- `MM_FONT_FAILED`/`MM_FONT_MISSING`: 폰트를 준비하지 못해 게임의 기존 폰트를 유지함.
- `MM_SOURCE_MISMATCH`: 게임 버전/위치/셀이 달라 치환하지 않은 행. `LogUnmatchedGrids=true`이면 발견한 다른 grid 이름도 기록한다.
- `MM_HEADER_MISMATCH`: 원본 헤더가 달라 해당 grid를 치환하지 않음.

반복 검증 항목은 첫/마지막 행, 이름, 한글 글리프·줄바꿈·잘림, 음성, 타자 표시·스킵, 재진입, 백로그, 저장/로드다. 첫 장면에는 선택지가 없으므로 선택지 경로는 별도 표본이 필요하다. 현재 실기에서는 XUnity가 로드되지 않은 것을 로그로 확인했다.

설치된 IL2CPP interop의 `Font.CreateDynamicFontFromOSFont(string, int)`는 unstripping 실패 stub이고 배열 overload는 없는 생성자를 참조했다. 실제로 남아 있는 `Internal_CreateDynamicFont`에 IL2CPP Font wrapper를 전달하도록 수정했고 실기에서 `MM_FONT_READY`를 확인했다. 빌드 전 검사도 이 native initializer를 확인한다. 해당 초기화 순서는 [Unity 2022.3 Font 소스](https://github.com/Unity-Technologies/UnityCsReference/blob/2022.3/Modules/TextRendering/TextRendering.bindings.cs)를 참고했다.

## 데이터 갱신 / CDN

```powershell
python -X utf8 tools/update/cli.py mod-package --published
```

승인된 로컬 결과만 runtime manifest와 함께 export한다. 행 기반 JSON을 그대로 사용하며 JP dictionary로 다시 합치지 않는다. 각 파일의 SHA-256과 행별 원문/제어 토큰을 검증한다.

`Translation.CdnBaseUrl` 기본값은 `https://raw.githubusercontent.com/kekwkekw/monmusu-td-ko/main/translations/ko/`다. CDN을 켜면 캐시의 현재 판, 이전 판, 동봉 데이터 순으로 유효한 공통 패키지를 선택하고 즉시 후크를 설치한다. manifest와 Names/UI/Master/이미지 목록을 먼저 검증하며 Novel 본문과 PNG는 사용할 때 읽는다. 모든 로컬 패키지를 열 수 없을 때만 시작 중 최대 15초간 CDN 복구를 시도한다. 이 경우 `MM_LOCAL_FAILED`와 복구 성공 시 `MM_CDN_RECOVERED`가 남는다.

일반 갱신은 백그라운드에서 수행하고 검증된 결과를 다음 실행에 적용한다. 갱신 전체 상한은 30초, 각 HTTP 요청은 10초다. GitHub raw 브랜치 주소를 쓰면 `api.github.com`에서 공개 커밋을 조회하고 해당 커밋 주소로 manifest와 파일을 받는다. 토큰은 사용하지 않는다. 40자리 커밋을 직접 지정하면 브랜치 조회를 생략한다. 별도 HTTPS 서버는 운영자가 지정한 디렉터리를 사용하고 모든 파일은 선택한 manifest의 SHA-256과 대조한다.

`BepInEx/cache/MonmusuMod/artwork-v2/`에 manifest 해시별로 판을 보관하고 GitHub 커밋을 함께 기록한다. 실행 중 새 판이 준비돼도 현재 장면과 이미지 요청은 원래 판의 커밋을 쓴다. 커밋 기록이 없는 구형 캐시도 로컬 파일을 사용할 수 있다. 이 경우 누락 파일은 같은 manifest의 커밋을 확인한 뒤 받는다. 갱신 실패나 GitHub 요청 제한은 `MM_CDN_FAILED`로 기록하고 실행 중인 로컬 패키지를 유지한다.

선택한 manifest·Names·정책은 게임 실행 동안 고정한다. Novel은 필요한 장면만 선택한 해시로 읽고, 없거나 손상된 파일만 받는다. 같은 장면의 동시 요청은 하나로 합치고 실패 후 30초 동안 반복 요청을 억제한다. 재생 진입마다 모든 grid가 최대 10초의 대기 예산을 공유한다. 시간 내 준비하지 못한 grid는 원문을 유지하며, 늦게 완료된 결과로 이미 생성한 명령을 덮어쓰지 않는다. 다시 진입하면 준비된 메모리/디스크 캐시를 사용한다. 같은 세션의 저장 복원은 이미 컴파일된 명령을 사용하므로 초기화 후크 재호출에 의존하지 않는다. 차가운 프로세스에서 저장 파일만으로 장면을 준비하는 기능은 추가하지 않았다.

manifest의 선택적 `grid_names`는 검수 행이 참조하는 원본 전체 grid 이름이다. 공백·대소문자·Unicode를 정규화하지 않으며 중복 소유자는 거부한다. 이 필드가 없는 기존 v1 manifest도 지원한다. 이 경우 실제 `StoryData.scenario_name`과 `AdvScenarioData.name`으로 파일을 준비한 뒤 검증된 본문의 전체 grid 이름을 등록한다. 다른 세대 파일의 해시가 다르면 이전 번역으로 대체하지 않는다. 정책 불일치, 원문 변경, HOLD 검증은 지연 로드에서도 동일하게 적용한다.

CDN 설정을 비우면 기존 다운로드 캐시보다 `DataDirectory`의 로컬 패키지를 사용한다. 따라서 설치용 데이터를 새로 복사한 뒤 오래된 캐시가 그 결과를 덮어쓰지 않는다.

## TMP 폰트 의존성

fonts 폴더에 UI용 RHR Bold와 MapleStory Bold TMP 번들 및 각각의 메트릭, 본문용 RHR Medium과 설정용 RHR Bold Unity Font를 동봉한다. 정적 TMP 2,949자는 한글 음절 2,803자, 호환 자모 51자, ASCII 95자다.

번들과 게임에서 `m_PointSize`의 직렬화 형식이 달라 크기가 0으로 읽힐 수 있다. `tools/font_bundle_metadata.py`가 원래 point size와 번들 SHA-256을 `.bundle.metrics.json`에 보존한다. 런타임은 필요한 경우 번들 해시와 에셋 이름을 대조한 뒤 크기를 복원한다. 실기용 두 UI 번들의 원래 크기는 60이다. 누락 문자는 `MM_TMP_GLYPH_MISSING`으로 확인한다.

폰트 출처와 고지는 플러그인의 THIRD_PARTY 폴더에 포함한다. 폰트와 DLL 변경 시에는 새 버전의 ZIP을 설치한다.
