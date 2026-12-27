# Pro 전체 Novel 번역 운영

2026-11-05부터 API 작업은 보류한다. **일반 Pro 채팅에서 초벌과 별도 자체 재검수를 수행**하고, 이 저장소의 오프라인 도구로 입력 준비·반환 검사·로컬 반영을 진행한다. 매 배치마다 Codex를 호출할 필요가 없다. 실제 언어 판단은 Pro의 작업이며 기계 검사 통과와 구분한다.

현재 계획은 `work/novels/pro-plan-20261105/plan.json`이다. **B001~B005는 로컬 적용을 완료했다.** B005의 14,980행과 Names 84건을 반영했으며 Knowledge 추가·변경은 없었다. **B006 이후는 약 10,000행 계획을 유지한다.** 장면 경계를 유지하므로 실제 행 수는 배치마다 다르다. 업로드 파일은 export 명령이 출력한 최신 `INPUT.zip`이며, 작업할 배치 번호는 그 안의 `INPUT_MANIFEST.json`을 따른다. 최초 3천 행 계획과 이전 배치의 입력·검수·적용 기록은 그대로 보존한다. 명령은 `D:\monmusu_workspace`에서 Python 3.14 이상으로 실행한다.

## 매 배치의 반복 절차

1. **다음 입력 생성.** 아래 명령이 아직 적용하지 않은 첫 배치를 선택한다. 같은 배치를 다시 실행하면 기존 ZIP을 보존한다. 다음 배치는 앞 배치의 로컬 apply가 끝난 뒤에만 준비한다.

   ```powershell
   python -X utf8 tools/update/cli.py pro-batch export --plan work/novels/pro-plan-20261105/plan.json
   ```

2. **새 일반 Pro 채팅에 출력된 INPUT.zip 업로드.** [시작 프롬프트](PRO_START_KO.txt)를 사용한다. 최소 요청은 다음과 같다.

   > 첨부 ZIP의 START_HERE_KO.txt와 RETURN_CONTRACT_KO.md를 읽고 전체 배치를 한 응답에서 완결해줘. 전체 Stage A → freeze → 전체 Stage B 원문 재대조 → Names/Knowledge 확정 → 배치 번호를 붙인 최종 RETURN009.zip(B009 예시)까지 계속해줘. WORK_UNIT은 내부 문맥·저장 단위이며 응답 종료 기준이 아니야. 첫 200~300행 시험은 B001에서 끝났으니 반복하지 마. 실제 중단이 발생한 경우에만 PARTIAL과 재개 파일을 반환해줘.

3. **전체 배치 완결.** 내부 단위마다 저장하면서 같은 응답에서 계속한다. 실제 도구·환경 오류, 플랫폼 중단, 입력 손상·누락, 사용자 중단 등으로 계속할 수 없을 때만 재개 ZIP을 사용한다. 단위 행 수 도달이나 작업 시간 경과는 종료 사유가 아니다. 마지막에는 ZIP 루트에 stageA/, stageB/, EVIDENCE.json, REPORT_KO.txt가 있어야 한다.

   완료본 파일명은 B009 → `RETURN009.zip`, B010 → `RETURN010.zip`처럼 입력 manifest의 배치 번호를 붙인다. Pro의 최종 응답에는 실제 파일명에 맞춘 **import → READY_TO_APPLY이면 apply → apply 완료 후 다음 배치 export** 세 명령을 순서대로 모두 제시한다. 기존 ZIP 안에 `RETURN.zip` 안내가 남아 있어도 별도 첨부한 최신 문서의 이 규칙을 적용한다. 아래 명령의 B009는 예시다.

4. **가져오기·검사.** 아래의 배치 이름과 다운로드 파일 경로를 실제 값으로 바꾼다. 이 명령은 번역 정본을 적용하지 않는다.

   ```powershell
   python -X utf8 tools/update/cli.py pro-batch import --batch work/novels/pro-b009 --return-zip 'D:\Downloads\RETURN009.zip'
   ```

5. **READY_TO_APPLY이면 로컬 반영.** importer가 출력하는 apply_command를 실행한다. 사용자의 명령 실행으로 진행하며 매번 별도 채팅 승인을 받을 필요가 없다.

   ```powershell
   python -X utf8 tools/update/cli.py novel apply --batch work/novels/pro-b009 --round pro001
   ```

6. **apply 완료 후 다음 입력 생성.** 최신 Names/Knowledge로 다음 입력을 만든다. apply는 Git/CDN/게임에 쓰지 않는다. 최종 게임 표시 검증과 게시 작업은 별도다.

   ```powershell
   python -X utf8 tools/update/cli.py pro-batch export --plan work/novels/pro-plan-20261105/plan.json
   ```

## 상태와 재개

| 결과 | 뜻과 다음 행동 |
| --- | --- |
| `EXPORTED` / `EXPORT_PRESERVED` | 입력 ZIP 경로 확인 후 Pro 작업 |
| `PARTIAL` (종료 코드 3) | ZIP과 실제 상태 보고만 보존. 정본·초벌·native round는 설치하지 않음. Pro에서 잔여 범위 진행 |
| `READY_TO_APPLY` | 구조·문맥·승인 연결 검사 통과. 출력된 native apply 실행 |
| `ALREADY_APPLIED` | 같은 검수본의 기존 적용 영수증 확인. 중복 반영 없음 |
| `ERROR` (종료 코드 2) | 보고한 ID·원문·태그·지식·외부 편집 충돌 확인. 승인이나 해시를 덮어써 우회하지 않음 |

원본 RETURN ZIP은 `work/novels/<batch>/pro-returns/<ZIP SHA>/RETURN.zip`에 보존된다. 부분 초벌만 있는 반환도 실제 pending 수와 누락 파일을 보고한다. 완성본 가져오기는 `pro-import.json`으로 재개 위치를 연결한다. 초벌 설치 후 중단됐으면 **같은 내용의 RETURN**으로 같은 import 명령을 다시 실행한다. ZIP 압축 정보가 달라도 내부 파일 바이트가 같으면 같은 반환으로 인식한다. 다른 반환이나 외부 편집으로 기존 round를 덮어쓰지 않는다.

내용 수정이 필요하지만 이미 native round가 생겼다면 그 기록을 보존한다. 기존 [운영 절차](OPERATOR_KO.md)에 따라 최신 문맥의 새 배치/검수 회차를 준비한다. `context.json`, `old_sha256`, `old_ko`, review ID를 임의로 바꿔 통과시키지 않는다. 적용된 행의 수정은 기존 `--correction`, HOLD 재시도는 `--retry-holds` 경로다.

초벌은 draft.json과 native reviews/pro001/draft.json에 보존되고, 최종값은 review.json에만 들어간다. 승인 결과는 기존 transaction과 영수증으로 반영된다. 의미검수는 같은 Pro의 재대조이며 다른 모델/사람의 독립 검수가 아니다. 해시는 내용의 연결을 확인하며 검수 수행 자체를 인증하지 않는다.

## 계획과 지식

전체 계획에서 B001~B005의 배정은 유지하고, B006 이후는 약 10,000행으로 분할한다. 마지막 배치는 남은 행을 담는다. 배치 크기에 따른 추가 시험·검증·승인 대기·자동 축소·롤백은 없다. 큰 장면은 한 관리 배치로 두고 내부 작업만 나눈다. 정확한 scenario_name·row_id를 사용하며 중복 JP도 다른 행으로 유지한다. 계획에는 원문 해시와 정확한 대상/문맥 행 목록이 있어 입력을 재현할 수 있다. source 전체를 미리 복제하거나 모든 배치를 미리 native prepare하지 않는다.

기존 미완료 배치는 existing_resume으로 분리한다. 일부 행이 이미 배정된 장면의 잔여 미배정 행은 reserved_unassigned로 표시하며 같은 장면의 새 배치로 중복 배정하지 않는다. 기존 배치 재개 후 필요하면 새 prefix와 새 계획 경로로 plan을 만든다. fixture/별도 workspace와 보관용 입력 패킷은 활성 배치로 세지 않는다. 이름 패턴에서 사건 순서를 추정하지 않으며 기존 catalog 순서를 사용한다.

```powershell
# 새 계획이 필요한 경우만 실행. 기존 계획을 덮어쓰지 않는다.
python -X utf8 tools/update/cli.py pro-batch plan --out work/novels/pro-plan-new --prefix next-b --target 10000
```

기본 WORK_UNIT은 약 200행의 내부 문맥·저장 단위이며 응답 종료 주기가 아니다. 장면 전체를 읽을 수 있다. `export --unit-size 150`처럼 첫 export에서 조정할 수 있다. 이미 만든 입력을 다시 export해서 context를 갱신하지 않는다. source/는 장면 전체, reference/는 기존 승인 행, views/는 대상/문맥 구분을 담은 읽기용 JSONL이다. native row_id를 그대로 사용하여 다른 배치의 짧은 번호와 혼동하지 않는다.

Names/Knowledge의 정본은 파일이다. context projection을 기본으로 사용하고 current/ 전체 스냅샷은 필요한 항목 조회용이다. 이번 배치의 후보는 Stage A에서 미승인으로 남기고 Pro가 마지막에 승인 changes로 정리한다. apply가 기존 지식과 합친 뒤 다음 export가 최신 정본을 읽는다. 지식을 매번 채팅 기억에 의존해 재작성하지 않는다. 이전 배치 영향 후보는 별도로 Pro가 검토하며 전체 번역을 일괄 치환하지 않는다.

## Pro 환경에 파일 도구가 없을 때

일반 Pro 채팅에 파일 쓰기 도구가 없다면 구조화된 Stage A 값을 받아 로컬에서 기존 draft.json의 허용 필드만 채운다. `novel checkpoint`로 초벌 구조를 확인하고, `novel review --round 001` 및 `novel-api handoff`로 만든 **오프라인** 검수 ZIP을 같은 Pro에 다시 제공한다. Pro가 native review.json을 실제로 검수하여 반환하면 기존 check/apply로 반영한다. `novel-api handoff`는 네트워크 호출을 하지 않으며 `run`은 실행하지 않는다. 이 수동 대안은 pro-batch import를 거치지 않으므로 별도 작업 이력을 남긴다.

## 확인한 범위

최초 도구 준비 때 합성 테스트와 기존 회귀·원문 대조를 수행했다. 이후 **B001~B005의 Pro 초벌·자체 재검수 반환을 로컬 apply했다.** B005는 PARTIAL 초벌 10,918행을 보존해 재개한 14,980행 완료본이다. B001의 첫 파일 절차 시험은 반복하지 않는다. B006 준비에서는 기존 1만 행 계획을 유지하며 검증 요소를 추가하지 않는다. 게임 표시 확인은 별도다.
