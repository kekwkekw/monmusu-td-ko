# Novel 효율 이식 R1

2026-11-05. 모델/effort 기본값은 `gpt-5.6-sol / standard / xhigh`, 청크는 32행, wire 기본값은 legacy다. compact는 미검증 모델 행동을 운영 기본값에 곧바로 넣지 않도록 선택형으로 제공한다. 원문/정책/승인본/Names/Knowledge/검수 스키마는 변경하지 않는다.

## 구현

- `novel_wire.py`: scene snapshot별 1부터 시작하는 정수 ID, 고정 JSON schema, sparse holds/notes, 정본 복원, 청크 계획, PRO 경고.
- `novel_api.py`: `--wire-format compact_v2`, `--wire-layout compact|stable`. compact는 출력/ID 변경 효과를 분리하는 T1 입력, stable은 전체 장면의 의미 필드를 한 번만 포함하는 T2 입력이다. 정본 row_id/source_cells 등은 controller가 계속 보관한다.
- stable: developer 지침+동결 HOLD, user 장면/Names/scoped Knowledge, user target suffix. 지침·장면 끝에 explicit cache breakpoint를 둔다. 같은 snapshot에서 target만 바꾸면 prefix/schema는 같다. 다른 scope/승인 문맥은 같은 map으로 재사용할 수 없다.
- map은 plan/state와 같은 journal transaction으로 `maps/<job>.json`에 저장한다. raw 전 request와 map/request/target binding을 저장한다. compact 배열 순서는 ID로 복원한다. bool/unknown/문맥 전용 ID, 누락, 중복, rows/holds 충돌, 빈 ko, 잘못된 note는 성공으로 보정하지 않는다.
- `changes_json` 후보는 기존 validator에 전달한다. 오류는 raw+검사 오류에 남으며 유효 후보를 자동 승인하거나 다음 chunk 지식으로 승격하지 않는다. technical failure/refusal은 콘텐츠 HOLD가 아니다.
- `novel_usage.py`: ordinary/cache read/TTL write/output을 분해한다. reasoning은 output에 포함한다. 알 수 없는 값은 범위와 unknown으로 남기고 live 원장은 최악 예약을 유지한다.
- `api-review-warnings.json`: 이름 후보 충돌·승인 표기 literal 누락·호칭 변화를 검수 힌트로 제공한다. 행 연결, 멈춤, 끊긴 말, 반박되는 주장, 중복 선택지 등은 의미검수 체크리스트다. 자동 교정/자동 HOLD는 하지 않는다.

`--chunk-rows 48`/`55`는 목표 최대치다. 실제 JP 문자 수, 직렬화 크기, 출력 headroom, 연속 선택지, 선택적 `--spans`를 함께 본다. 현재 오프라인 추정식은 `1000 + 485 * 행 수`(과거 긴 장면 388 output/행 × 1.25)다. 25k 출력 상한에서 55를 강제하지 않고 최대 49로 줄인다. token 계수나 확률적 보장이 아니다. span은 exact scenario별 canonical ID 배열이며 서로 겹치지 않는 연속 구간이어야 한다. 단일 행/원자적 span조차 넘으면 문맥을 자르지 않고 blocked로 남긴다. 장면은 합치지 않는다.

## 실행 명령

workspace 루트에서 다음 Python을 사용한다. 이 문서의 모든 명령은 오프라인이다. 출력 경로는 기존 것이 없는 새 경로로 정한다.

```powershell
extractor/.venv/Scripts/python.exe -X utf8 -m unittest discover -s tools -p test_novel_efficiency.py -v
extractor/.venv/Scripts/python.exe -X utf8 tools/preflight.py
extractor/.venv/Scripts/python.exe -X utf8 tools/novel_efficiency_replay.py --out work/novels/replay-new/report.json
extractor/.venv/Scripts/python.exe -X utf8 tools/novel_api.py plan --comparison --scenario 10109C0_Nml --run work/novels/compact-offline-new --wire-format compact_v2 --wire-layout stable --chunk-rows 32 --budget-usd 0 --max-calls 4
extractor/.venv/Scripts/python.exe -X utf8 tools/novel_batch.py export --run work/novels/compact-offline-new --out work/novels/batch-offline-new
extractor/.venv/Scripts/python.exe -X utf8 tools/novel_batch.py import-fixture --out work/novels/batch-offline-new --phase pending
```

Batch 어댑터는 로컬 export/import만 구현한다. JSONL과 opaque custom_id manifest는 동일 request builder/map/plan에 binding한다. 역순 결과는 ID로 연결하고 중복·다른 run·변조를 거절한다. `import-fixture --file <로컬 output.jsonl> --file <로컬 error.jsonl> --phase completed|expired|cancelled|failed`로 성공/실패/미완료를 구분한다. raw 저장 후 중단하면 같은 명령 또는 file 없는 명령으로 재생한다. 성공 기록은 재수입하지 않으며 실패·미완료 custom_id만 unfinished에 남긴다. 자동 재제출은 없다. 취소·오류는 무료라고 추정하지 않는다.

Batch의 실제 비용은 항상 0으로 표시하고 **fixture의 가정 비용/예약**은 별도 simulated 필드에 기록한다. 실제 원장을 흉내 내는 fixture로 운영 draft를 만들 수 없다. `stage-fixture --destination <새 run>`은 `--root <격리 workspace>`와 그 루트의 `OFFLINE_FIXTURE_ONLY` 표시가 필요하며 실제 workspace에서는 차단한다. 격리 fixture에서는 기존 import→review→handoff→check/apply를 시험할 수 있다. 업로드/submit/poll/download/cancel 명령은 R1에 없다. live Batch 운영은 별도 승인과 전송·비용 정산 연결 작업이 필요하다.

실제 Responses 호출은 별도 사용자 승인 후에만 새 양수 예산 `plan --enable-live`와 `run --live --approve-plan <정확한 해시>`로 가능하다. 과거 $10 승인은 R1에 적용되지 않는다. 코드·입력·문맥·단가가 바뀌면 새 계획을 만든다. implicit/explicit 캐시 적중, Batch 할인, 추론 감소를 예약액에서 미리 차감하지 않는다.

## 호환성과 검증 한계

legacy v1/v2 request builder, 저장 응답, status, recover-results를 유지한다. 새로운 plan은 기존 v2에 선택형 필드를 추가한다. 코드 해시가 바뀐 옛 계획의 live 재개는 차단하지만 파일을 고쳐 재고정하지 않는다. compact의 정상 행은 controller가 hold=false/reason=""/notes=""/translation_status=drafted로 복원한다. 검수 승인 플래그는 모델에게 받지 않는다.

저장된 응답의 compact 변환은 parser fixture다. byte 감소를 token/가격 절감률로 해석하지 않는다. 새 모델 의미 품질과 실제 캐시는 NOT_RUN이다. 전체 장면/승인 문맥이 그대로라도 prompt/schema 변경이 추론량에 미치는 영향은 실측해야 한다.

## Rollback

새 계획에 `--wire-format legacy`를 선택하면 기존 형식으로 돌아간다. 실행 중 계획의 wire/map/schema를 수정하지 않는다. 코드 자체 rollback은 결과 ZIP의 `R1_ONLY.patch` 반대 적용 또는 결과에 포함된 R1 직전 파일을 사용한다. 그 전에 AFTER 해시와 현재 파일을 대조해야 한다. 이후 변경이 있으면 자동 rollback을 중단하고 수동 병합한다. Git HEAD로 전체 reset/restore하면 R1 이전의 미커밋 보완과 다른 채팅 작업을 잃으므로 사용하지 않는다. 정책/승인본/Names/Knowledge/과거 runs는 rollback 대상이 아니다.

공식 문서 확인: [Prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching), [Structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [Batch](https://developers.openai.com/api/docs/guides/batch). 문서상 기능을 구현했지만 이 작업에서는 원격 유효성·토큰 수·요금을 시험하지 않았다.

## R1.1 보완 (2026-11-05)

PRO의 CHANGES_REQUESTED에 따라 예외 경로만 보완했다. 종료 상태는 `OFFLINE_FIXES_VERIFIED`이며 live/의미검수 승인을 뜻하지 않는다.

- 미확정 `Names: null`과 빈/비문자열 값은 승인 이름의 literal 누락 경고에서 제외한다. 이름을 생성·승인하거나 KO/HOLD/후보를 수정하지 않는다.
- import/recover는 공통 fixture 가드를 사용한다. `api-provenance.json`/`api-recovery.json`의 표시는 반복 복구·후속 plan·PRO handoff에도 유지한다. 표시가 있는 자료를 읽는 batch 진입점은 실제 운영 root 또는 마커 없는 root에서 차단한다. fixture는 원문 갱신의 후보 근거에도 수집하지 않는다.
- `inspect_saved_response()`는 저장 request/hash/payload, wire map/target/schema, raw 응답 hash(기존 기록이 있으면), model/effort/mode/tier, EXACT 회계, 30분 TTL과 상한을 읽기 전용으로 검사한다. finish와 raw recovery가 함께 사용한다. recovery는 원본 run/state/result/회계 기록을 쓰지 않는다. legacy에는 존재하지 않았던 wire 필드를 만들어 넣지 않는다.
- compact 요청의 input/output 상한 초과는 **자동 재분할하지 않고 blocked/replan**으로 남긴다. 초기 span/선택지 계약을 잃는 재시도를 피하는 최소 수정이다. 다른 처리 가능한 work는 계속하며 정상 행은 재생성하지 않는다. legacy 자동 분할은 유지한다. 과거 plan 파일은 수정하지 않는다.
- campaign은 선택형 누적 `--max-generation-calls`/`--max-http-calls`를 지원한다. 설정하면 등록된 모든 run의 원장을 합산해 다음 count/generation 전에 검사한다. 이전 비용 전용 campaign은 그대로 읽는다. CLI의 workspace 잠금 안에서 순차 실행한다.

T1 제안은 같은 승인 문맥의 53행, fresh legacy/compact 두 run, 기본4생성·추가포함6생성·계수포함12HTTP·제안$4를 **두 run 전체의 공통 한도**로 유지한다. 예산 승인 상태는 false/$0이다. 승인 후 새 campaign을 만들 때만 `campaign-create --budget-usd 4 --max-generation-calls 6 --max-http-calls 12`를 사용하고 두 plan에 같은 campaign을 지정한다. T1은 지침/입력/출력 구성을 함께 바꾼 실용 비교이며 short ID만의 인과 효과로 해석하지 않는다.

```powershell
extractor/.venv/Scripts/python.exe -X utf8 -m unittest discover -s tools -p test_novel_r1_1.py -v
extractor/.venv/Scripts/python.exe -X utf8 tools/preflight.py
```

새 결과의 rollback은 `assert` 대신 명시적 검사로 작성하여 기본/-O 모두 전체 사전검증을 수행한다. 다른 workspace 쓰기를 중단한 상태에서 사용한다. R1.1 rollback과 보강한 R1 rollback은 별도 manifest를 사용한다. R1.1→R1 순서 없이 기존 R1 rollback으로 현재 코드를 되돌리려 하면 이후 편집으로 감지하여 중단한다. 원래 R1 ZIP과 과거 rollback 파일은 증거로 보존한다.
