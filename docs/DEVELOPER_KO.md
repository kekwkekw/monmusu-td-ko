# MonmusuMod 개발자 안내

[한국어 패치 설치와 단축키](../README.md) · [번역 운영](OPERATOR_KO.md) · [배포 절차](RELEASE_KO.md)

아래 명령은 저장소 루트에서 실행한다. 문서 안의 파일 경로도 저장소 루트를 기준으로 한다.

게임 원본을 받는 도구는 별도 로컬 환경에서 관리한다. [오프라인 인계](UPDATE_IMPACT_KO.md)와 [이미지 재연결](IMAGE_REBIND_KO.md)을 참고한다.

## 작업 경로

- 빌드와 배포는 [통합 설치기 절차](RELEASE_KO.md), 게임 점검 뒤에는 [변경분 조사](UPDATE_IMPACT_KO.md)를 참고한다.
- 시나리오는 [Pro 배치 운영](PRO_BATCH_KO.md)을 기본으로 하며 API 작업은 보류 중이다. 초벌과 별도 의미검수, 승인 후 적용 단계를 유지하고 실제 담당자를 기록한다.
- [기여 안내](../CONTRIBUTING.md) · [과거 실기 기록](HISTORY_INDEX_KO.md) · [공개 데이터의 용도](PUBLIC_DATA_KO.md)

운영 정본은 **[docs/OPERATOR_KO.md](OPERATOR_KO.md)**다. 원문·제어 태그·화자 원값·행 위치·중복 행을 보존하고, HOLD는 해당 행만 보류한다. 초벌·검수·반영 상태를 나누어 중단 후 이어갈 수 있다.

## 새 환경 구성

Python **3.14 이상**을 사용한다. 기본 사전 검사는 표준 라이브러리만 사용한다.

```powershell
git clone https://github.com/kekwkekw/monmusu-td-ko.git
cd monmusu-td-ko
py -3.14 -m venv .venv
& '.venv/Scripts/Activate.ps1'
python -X utf8 tools/update/cli.py preflight
```

## 정상 Novel 흐름

새 작업 폴더에 정규화된 전체 입력을 전달받았을 때 사용한다. 이미 번역하는 중이라면 기존 배치에서 이어간다.

```powershell
python -X utf8 tools/update/cli.py novel init --snapshot local-input/novel
python -X utf8 tools/update/cli.py novel prepare --batch work/novels/first --scenario 10001A0_Nml
# TASK.md, source/, context.json, HOLD_POLICY.md를 읽고 draft.json에 초벌 작성
python -X utf8 tools/update/cli.py novel checkpoint --batch work/novels/first
python -X utf8 tools/update/cli.py novel review --batch work/novels/first --round 001
# PRO가 실제 의미검수 후 reviews/001/review.json의 행별 판정과 지식 변경안을 확정
python -X utf8 tools/update/cli.py novel check --batch work/novels/first --round 001
python -X utf8 tools/update/cli.py novel apply --batch work/novels/first --round 001
python -X utf8 tools/update/cli.py novel verify
```

기계 검사는 의미검수를 대신하지 않는다. `apply`는 승인된 행과 Names/Knowledge 변경만 로컬에 반영한다. Git 쓰기, 번역 API 호출, CDN 게시, 게임 설치를 자동으로 수행하지 않는다.

선택적인 [API 초벌](NOVEL_API_KO.md)은 `novel-api plan → run → import`로 같은 초벌 형식에 연결한다. `run`만 네트워크를 사용하며 모델·행·비용·호출 상한이 고정된 계획 SHA의 명시적 확인이 필요하다. 기본 실행과 오프라인 검사는 API를 호출하지 않는다.

기존 작업의 새 원문 갱신은 [유지보수 절차](NOVEL_MAINTENANCE_KO.md)의 `novel-maintenance update-plan → update-apply`로 수행한다. 장면 전체가 동일한 승인만 승계하고 변경 장면의 이전 번역은 새 PRO 검수용 참고 초벌로 보존한다. 전체 실행 전에는 작업 백업·빈 폴더 복원과 공통 API campaign 예산을 준비한다.

## 저장소 구조

| 경로 | 역할 |
| --- | --- |
| [docs/OPERATOR_KO.md](OPERATOR_KO.md) | 정상 운영과 중단·재개 방법 |
| [HOLD_POLICY.md](../HOLD_POLICY.md) | 사용자 승인으로 동결한 프로젝트 HOLD 정본 |
| `tools/update/cli.py`, `tools/novel_workflow.py` | gctrans 방식의 작업·검수·반영 진입점 |
| `translation/knowledge.jsonl`, `translation/holds.jsonl` | 현재 승인 지식과 확정된 행별 HOLD |
| `translations/ko/names.json`, `translations/ko/novels/` | 검수 승인된 로컬 결과 |
| `knowledge-layer/provenance/current-changes/` | 지식 변경 전후 근거 |
| `local-input/` | 로컬 전용 인계 자료. 공개판 빌드에 필요하지 않음 |
| `plugin/` | IL2CPP/BepInEx 플러그인, 독립적인 행 치환 core, 오프라인 검사 및 빌드 |
| `tools/mod_package.py` | 검수된 행과 Names를 해시 manifest가 있는 로컬 runtime 패키지로 export |
| [translation/ui/README_KO.md](../translation/ui/README_KO.md) | UI 원문 선정, 검수와 배포 운영 |
| [Master 배치 운영](MASTER_BATCH_KO.md) | Master 분류, 배치와 반영 절차 |
| `translations/ko/master.json`, `translations/ko/ui.json` | gctrans 형식의 승인된 master/UI exact 치환 |

원본 번들, 추출 스냅샷, `translation/novel/`, `translation/state/`, `work/novels/`, 로컬 설정과 보관 자료는 Git에서 제외한다. 새 clone에는 이 데이터가 없으며, 기존 workspace의 원본과 작업 파일은 그대로 유지한다. [기존 추출 결과](EXTRACTION_SNAPSHOT_KO.md) · [gctrans 참조와 몬타디 차이](UPSTREAM_KO.md)

CI는 Windows와 Linux에서 동결 정책과 합성 데이터 테스트를 검사한다. 실제 게임 검사는 원본 설치와 로컬 표본이 있는 환경에서 별도로 실행한다.

## 게임 적용 준비

[통합 설치기 빌드와 검증](RELEASE_KO.md)에 필요한 로더 의존성을 먼저 준비한다. 0.9.11 동봉본에는 시나리오 4,296장면·165,378행, UI 1,206건, Master 77,520키, Names 831건과 이미지 2,008개 규칙·PNG 1,308개, 폰트 번들 4개가 있다. 이후 데이터 갱신분은 해당 판의 manifest를 확인한다.

```powershell
python -X utf8 tools/build_manifests.py --check
python -X utf8 tools/update/cli.py mod-package --published --out dist/check/data
python -X utf8 tools/setup_package.py --fetch
pwsh -File plugin/Build.ps1 -GameDir (Join-Path $HOME 'mnms_td_r18') -Published
```

배포용 파일만으로 빌드할 때 -Published를 지정한다. 게임 DLL은 로컬에서 참조한다. 위 명령은 게임 설치, Git 쓰기, CDN 게시를 수행하지 않는다. [플러그인 설치와 복원](../plugin/README_KO.md) · [배포 절차](RELEASE_KO.md)
