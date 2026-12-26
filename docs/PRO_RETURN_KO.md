# Pro 반환 계약 v1

`tools/pro_packet.py freeze`가 실제 Stage A 파일에 연결된 빈 검수 양식을 만든다. 승인값, 검수 완료 선언, 단위별 완료 범위는 Pro가 실제 작업 후 작성한다. 동일 Pro의 두 단계 작업이며 독립 검수가 아니다. 입력 ZIP 루트의 `draft.json`과 `INPUT_MANIFEST.json`은 그대로 두고, 편집용 초벌은 `RETURN/stageA/draft.json`으로 복사한다.

## 필수 반환 파일

| 파일 | 내용 |
| --- | --- |
| `stageA/draft.json` | 고정한 실제 초벌, 기존 native 형식, `changes[].approved:false` |
| `stageB/review_delta.json` | 행별 최종 결과와 검수 승인 지식 |
| `EVIDENCE.json` | 입력·초벌 해시, 같은 Pro의 두 단계 작업과 실제 처리 범위 |
| `REPORT_KO.txt` | 처리 수, HOLD, 미완료, 기술 오류, 지식 변경, 한계 |

ZIP 루트에 위 파일을 둔다. `STAGE_A_LOCK.json`, `CHECKPOINT.json`, `KNOWLEDGE_CANDIDATES.jsonl`, `RETROFIX_CANDIDATES.jsonl`은 선택 파일이다. 부분 반환은 보존·재개용이며 이 보조 도구로 자동 부분 적용하지 않는다.

## 반환 ZIP 이름과 최종 응답

완료본 파일명은 `INPUT_MANIFEST.json`의 `batch`에 있는 배치 번호로 정한다. `work/novels/pro-b009`는 **`RETURN009.zip`**, B010은 `RETURN010.zip`, 이후도 같은 규칙이다. ZIP 내부의 `stageA/`, `stageB/`와 작업 디렉터리 `RETURN/` 이름은 그대로다. 이미 생성된 INPUT.zip의 안내에 `RETURN.zip`이라고 적혀 있어도, 별도 첨부된 최신 운영 문서의 이 파일명·후속 명령 규칙을 적용한다.

최종 응답에는 다운로드 링크와 함께 **import → READY_TO_APPLY이면 apply → apply 완료 후 다음 배치 export** 순서로 세 명령을 모두 제공한다. 배치 경로와 다운로드 파일명은 실제 반환물에 맞춘다. 아래는 B009 예시이며 명령 실행 위치는 `D:\monmusu_workspace`다.

```powershell
python -X utf8 tools/update/cli.py pro-batch import --batch work/novels/pro-b009 --return-zip 'D:\Downloads\RETURN009.zip'
```

import 결과가 `READY_TO_APPLY`이면:

```powershell
python -X utf8 tools/update/cli.py novel apply --batch work/novels/pro-b009 --round pro001
```

apply 완료 후 다음 배치 입력 생성:

```powershell
python -X utf8 tools/update/cli.py pro-batch export --plan work/novels/pro-plan-20261105/plan.json
```

## review_delta.json

헤더 필드는 정확히 `schema`, `export_id`, `batch_sha256`, `context_sha256`, `stage_a_file_sha256`, `review_id`, `pro_review_complete`, `knowledge_review`, `notes`, `rows`, `changes`다. schema는 `monmusu-pro-review-delta-v1`이다. freeze가 채운 식별값은 변경하지 않는다. 실제 재검수 후 고유 review_id, true 완료 선언, 비어 있지 않은 Knowledge 검토 결과를 적는다. `notes`에는 자체 재검수와 필요한 운영 메모를 기록한다.

각 행은 원래 순서대로 다음 키를 가진다. 아래는 **형식 예시**로 실제 승인이 아니다.

```json
{
  "row_id": "입력의 exact row_id",
  "ko": "검수한 최종 한국어",
  "hold": false,
  "reason": "",
  "review_status": "pending",
  "review_note": ""
}
```

실제 완료 후 `review_status`를 `approved`로 바꾼다. 미처리는 `pending`, 수정 필요는 `changes_requested`다. `notes` 교정만 선택적으로 추가할 수 있다. 다른 키, 원문/ID/순서 변경은 차단한다. HOLD는 ko가 빈 문자열이고 구체적 reason이 있어야 한다. 구조 오류는 HOLD가 아니다. 네이티브 검수행의 translation_status는 importer가 원래 drafted 값으로 유지한다.

## EVIDENCE.json

freeze가 입력 manifest와 초벌 파일의 실제 SHA-256 및 연결값을 채운다. translator와 reviewer는 `ChatGPT Pro`, review_mode는 `same-model-two-pass`, independent_review는 `false`다. 이 값들은 기록이며 신원 인증이 아니다. 모델 버전·시점을 추정하지 않는다.

각 `units` 항목은 `unit_id`, `stage_a_row_ids`, `stage_b_row_ids`로 구성된다. 두 목록에 실제 수행한 행만 WORK_UNITS 순서대로 기록한다. 완성본은 모든 단위의 두 목록이 대상 전체를 정확히 덮어야 한다. freeze는 이 목록을 비워 둔다. 완료 범위를 형식 검사만으로 채우지 않는다.

## Names와 Knowledge changes

Names는 `kind:"name", jp, old_ko, ko, approved`다. old_ko는 current/names.json의 실제 값이며 신규는 null이다. 이미 존재하는 이름을 문맥 없이 덮어쓰지 않는다.

Knowledge는 `kind:"knowledge", id, old_sha256, value, approved`다. 신규는 old_sha256:null이고 갱신은 `current/knowledge-hashes.json`의 실제 값이다. 폐기는 `operation:"retire"`, old_sha256, 구체적 reason, approved를 사용한다. 승인되지 않은 후보는 false 또는 별도 후보 파일에 남긴다. 같은 대상에 중복 변경을 넣지 않는다.

value record의 필수 항목은 `id`, `kind`, `status:"approved"`, `content_available:true`, `scope`, `source_ids`, 실제 내용이 있는 `value`, `origin`이다. scope는 `"global"` 또는 `{"source_ids":["exact scenario_name"]}`만 허용한다. 관찰 장면과 적용 장면을 구분하고 전역 사용을 실제 검수한 경우에만 global을 쓴다. `origin.review_id`는 이 검수의 review_id와 같아야 하며, `origin.evidence` 등에는 장면·row_id·구체적 관찰 근거를 기록한다. 번들 source_id는 장면명이 아니다.

허용 kind: entity, term, profile, profile_observation, relationship, speech, claim_guard, claim_development, reference, evidence_link, preference_evidence, editorial_preference, conflict, contextual_term, narration, display_alignment, candidate_gap. 임의의 캐릭터 scope 객체를 추가하지 않는다. 선택지/연출 Arg1을 화자로 학습시키지 않는다.

새 표기가 앞 배치에도 영향을 주면 이전/새 표기, 근거와 영향 후보를 RETROFIX_CANDIDATES에 남긴다. 전체 과거 번역을 문자열 치환하지 않는다. 승인 preview 파일이 있어도 current를 통째로 교체하지 않으며 기존 apply가 승인 changes만 합친다.

## 검사와 중단

전체 관리 배치를 한 응답에서 완결하는 것이 기본이다. WORK_UNIT은 내부 문맥·저장 단위이며 응답 종료 기준이 아니다. PARTIAL은 실제 중단 시 재개용으로 사용하고, B001에서 마친 첫 200~300행 시험은 반복하지 않는다. 배치 크기가 커졌다는 이유로 추가 검사나 승인 단계를 만들지 않는다.

`python -X utf8 tools/pro_packet.py status --packet . --draft RETURN/stageA/draft.json`은 초벌 상태와 구조 오류를 계산한다. 전체 초벌 구조 검사 후 freeze하고, 고정 초벌에 오류가 발견되면 기존 파일을 보존한 새 RETURN 버전을 만든 뒤 영향 범위를 다시 검수한다. 최종 KO를 Stage A에 역복사하지 않는다.

로컬 importer는 입력·초벌 해시와 보호 필드, 명시적 완료 범위를 확인한 뒤 기존 native review snapshot/binding을 만든다. native snapshot은 rows만 담으므로 Stage A 전체 파일 해시와 다르다. 별도로 행 digest와 실제 행 내용을 대조한다. 사후 binding은 내용의 동일성을 연결하며 검수 시점이나 검수자 신원을 증명하지 않는다.

REPORT_KO에는 총 대상, 정상 번역 승인, 승인 HOLD, pending, changes_requested, 구조 오류, Names/Knowledge 추가·수정·보류, 교정 후보, 검수 출처와 한계, 로컬 check/apply 및 게임 확인 수행 여부를 적는다. 수치는 실제 파일에서 계산한다. 한국어 번역 완료 수에 HOLD를 더하지 않는다.
