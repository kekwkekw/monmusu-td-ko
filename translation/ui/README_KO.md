# UI 전용 번역 운영

UI와 Master는 별도로 검수한다. 0.9.11의 원문 후보는 UI 2,824개, Master 85,731쌍이며, 배포본에는 각각 1,206개와 77,520개 번역 키가 있다. UI는 표시용 문구를 선정한 뒤 번역·검수하고 행별 HOLD를 기록한다. UI 배포 형식은 `{JP: KO}`다. 이미지 번역은 별도 절차를 따른다.

`tools/ui_selection.py`는 Text/TMP 문구에서 숫자·기호·약어·시험값·개발 표시를 제외하고, 코드 문자열에서는 로컬에서 고른 메뉴·상태·희귀도·안내·표시 서식만 포함한다. 코드 전용 문자열의 실제 호출 위치는 추출 자료에 없다. `cNgWordData` 등 이름 검사 기능의 존재와 문자열 내용을 참고해 입력 검사 어휘·내부 문자열은 로컬 분류에 보존한다. 모든 호출 경로를 역분석했다는 뜻은 아니다. 동적 서식의 화면 치환은 런타임 작업에서 확인한다.

아래 43건과 UI001/UI002, RESTART001은 초기 재검수 예시다. 기존 원문과 반환물은 보관하며, 이후 갱신에는 해당 회차의 입력 및 승인 기록을 사용한다.

| 위치 | 내용 |
| --- | --- |
| `source/ui/resources.json`, `bindings.jsonl` | 전체 고유 문자열과 등장 위치 |
| `work/ui/UI_RESTART001/selection.json` | 로컬 선정 결과와 행별 이유 |
| `work/ui/UI_RESTART001/SOURCE_ONLY.json` | Pro에 보내지 않는 원문 유지 항목 |
| `work/ui/UI_RESTART001/PREVIOUS_LOCAL_STATE.zip` | 재시작 전 적용 UI·판정·상태 |
| `work/ui/UI_RESTART001/INPUT_UI_RESTART001.zip` | 선정 원문, 문맥, Names·Knowledge, 빈 초벌, 실행 문서·검사 도구 |
| `translation/state/ui-returns/` | 반환 ZIP 원본, 초벌·검수·EVIDENCE·보고서·검사 결과 |
| `translation/state/ui-batches/` | 적용 영수증 |
| `translations/ko/ui/decisions.json` | 현행 승인 판정. 기존 Master 행 유지 |

명령은 모두 `D:\monmusu_workspace`에서 PowerShell을 연 기준이다.

```powershell
python -X utf8 tools/update/cli.py ui export
python -X utf8 tools/update/cli.py ui check --return-zip 'D:\Downloads\RETURN_UI_RESTART001.zip'
python -X utf8 tools/update/cli.py ui apply --return-zip 'D:\Downloads\RETURN_UI_RESTART001.zip'
python -X utf8 tools/update/cli.py ui status
```

새 Pro 채팅에 입력 ZIP과 [시작 프롬프트](../../docs/PRO_START_UI_KO.txt)를 제공한다. 같은 문서가 ZIP의 `START_HERE_KO.txt`에 들어간다. 게임 폴더나 이전 채팅 기억은 필요하지 않다. WORK_UNITS는 화면/기능별 작업 순서이며 관리 배치는 선정 UI 전체 하나다.

Pro는 Stage A를 작성하고 동봉 `ui_packet.py draft-check`로 구조를 확인한 뒤 `freeze`한다. freeze는 검수 템플릿과 초벌 해시 연결을 만든다. Stage B에서 모든 행을 원문과 다시 대조하고 `stageB/review.json`만 수정한다. 두 단계 파일은 따로 보존한다. `ui_packet.py check`와 로컬 `ui check`는 같은 검사 구현을 사용한다. 오류에는 행 ID와 태그·숫자의 expected/actual을 표시한다. 구조 검사는 의미 검수를 대신하지 않는다.

반환 ZIP은 manifest의 `RETURN_UI_RESTART001.zip`이다. 필수 파일은 `stageA/draft.json`, `stageB/review.json`, `EVIDENCE.json`, `REPORT_KO.txt`다. check는 다운로드 경로에서 ZIP을 직접 읽고 반환물을 보존하며 배포 번역은 바꾸지 않는다. `READY_TO_APPLY`이면 apply한다. PARTIAL은 재개용으로 보존한다. 빈 검수나 누락·미승인 행을 완료로 집계하지 않는다.

apply는 승인 번역·HOLD를 기존 transaction journal로 로컬 적용한다. status는 이번 UI 대상의 번역/HOLD/미처리만 집계하며 완료 시 `UI_COMPLETE`다. 원문 유지 항목은 `source_only_rows`로 별도 집계한다. 같은 반환 재적용은 `ALREADY_APPLIED`, 같은 export 반복은 기존 입력 경로를 반환한다. 완료 후 새 UI002를 만들지 않는다. Git/CDN 게시·게임 설치는 실행하지 않는다.

[폰트 계약](../../docs/FONT_SELECTION_KO.md)은 시나리오 RHR Medium, 일반 UI RHR Bold, 장식 UI 메이플스토리 Bold다. 번역에 새 폰트 태그를 넣지 않는다. 정식 번들 적용과 실제 게임 표시 확인은 별도다.

## Master와 기존 이력

최초 추출 당시의 82,503쌍은 `source/intake-report.json`의 2026-10-28 기준이다. 이후 변경분을 반영한 Master 원문은 `source/master.json`에 보존한다. 배포 형식은 `{table: {field: {JP: KO}}}`이며 `master-bindings.json`으로 native class를 연결한다. UI 사전에 합치지 않는다. 기존 식별자/조회 값 7,790쌍에 더해 조건 option 배열·searchName 등을 로컬 분류한다. Master는 별도 `master plan/export/check/apply/status` 명령으로 진행하며 [Master 운영 문서](../../docs/MASTER_BATCH_KO.md)를 따른다.

기존 `monmusu-ui-review-v1` 및 `--review`는 명시 검수 이력/교정용으로 유지한다. 새 UI 입력은 v2 형식이다. 과거 실기 표본 UI 43건·Master 8건은 Codex 검수이며, 2026-11-09 승인된 정책 이관 기록을 보존한다. 루트 HOLD_POLICY.md를 도구가 수정하거나 재동결하지 않는다. 공개 descriptor 갱신은 별도 manifests 명령이며 자동 게시하지 않는다.
