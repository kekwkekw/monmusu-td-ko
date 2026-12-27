# Novel 원문 갱신과 백업

`novel-maintenance`는 네트워크·유료 API·Git·CDN·게임 쓰기를 하지 않는다. 동결 HOLD 정책과 기존 초벌/검수 파일을 수정하지 않으며, 원문이 바뀌면 이전 승인 범위를 그대로 확대하지 않는다. 실제 source switch는 검토한 계획 SHA를 지정하는 `update-apply`만 수행한다.

## 원문 갱신

먼저 [추출기 순서](../extractor/README.md)를 따라 새 스냅샷을 완성한다. `crawl --refresh-manifest` 뒤의 `finish_acquisition.py`를 생략하지 않는다. 기존 `extractor/output/`은 보존하고 새 결과는 `output-current/`를 사용한다.

```powershell
python -X utf8 tools/update/cli.py novel-maintenance update-plan --snapshot extractor/output-current --out work/novels/source-update-001
# plan.json의 added/changed/unchanged/removed와 승인 승계 범위를 확인
python -X utf8 tools/update/cli.py novel-maintenance update-apply --plan work/novels/source-update-001 --approve-plan <plan.json_SHA256>
python -X utf8 tools/update/cli.py novel verify
python -X utf8 tools/update/cli.py intake verify --snapshot extractor/output-current
```

- 계획은 새 입력을 별도 `input/`에 만들고 현재 원문·상태·초벌·검수본·출력 해시를 고정한다. 계획 후 기존 작업이 바뀌면 적용하지 않고 새 계획을 준비한다.
- **장면 전체** JP·화자·명령·셀·태그·행 위치·헤더가 같을 때만 기존 검수 승인을 승계한다. 번들 출처/row ID만 바뀐 경우 이전→현재 행 매핑과 원래 review_id를 영수증에 남긴다.
- 장면 내용이나 위치가 바뀌면 그 장면의 승인을 새 원문에 승계하지 않는다. 기존 결과는 `before/`에 보존하며 현재 로컬 출력에서는 제외한다. Git/CDN 게시 여부는 별도다.
- 같은 위치에서 보호 필드가 정확히 일치하는 이전 초벌·검수 번역 및 아직 import하지 않은 저장 API 결과는 continuation 배치의 **미검수 참고 후보**로 옮긴다. 이전 최종 검수본이 있으면 그 표현을 우선 참고 초벌로 준비하고, 그렇지 않으면 단일 후보만 drafted로 준비한다. approved로 만들지 않는다. 상충·미완료 후보는 메모와 함께 pending으로 보존하여 API가 빈 행으로 오인하지 않게 하고, 초벌 선택 후 PRO로 넘긴다. 모든 후보와 원래 장면 전체는 `source-update-candidates.json`에 남긴다.
- 위치만 이동한 대사도 같은 장면·헤더·그리드에서 원문 셀과 제어 정보가 모두 같고 전후에 걸쳐 두 행 이상 순서대로 유일하게 대응할 때 참고 초벌로 옮길 수 있다. 반복 문장, 단독 일치, 순서가 뒤바뀐 그리드, 분기나 명령이 들어간 그리드는 이동 후보에서 제외한다. `position-matches.json`에 이전·현재 행 ID와 대응 근거(`same_position`, `ordered_shift`)를 남긴다. 기존 승인은 승계하지 않으며 변경 장면 전체를 다시 대조한다. 런타임의 원문·좌표 일치 조건은 그대로다.
- 원래 `work/novels/<batch>`와 검수 rounds는 그대로 둔다. 현재 입력과 다른 배치는 status에 `stale_source:true`로 표시하고 `--next`의 배정 제외 목록에 넣지 않는다. 영수증의 continuation 경로에서 이어간다.
- 아직 apply하지 않은 PRO의 수정 번역도 binding·보호 필드를 확인해 참고 후보로 보존한다. 이전 초벌/API/PRO의 Names·Knowledge 제안과 당시 문맥은 `proposal_evidence`에 원래 판정과 함께 넣는다. **그 판정은 과거 자료일 뿐 새 입력의 승인이 아니다.** 새 검수본의 changes는 자동 승인하지 않으며, PRO가 현재 preimage·scope·review_id로 다시 확정한다. 인계 ZIP에 이 자료가 포함된다.
- continuation에 들어갈 미완료 행이 없더라도 `reference-evidence.json`에는 해당 장면의 후보와 지식 제안이 남는다. 필요하면 현재 입력의 명시적 correction 배치에서 검수한다. 과거 승인 표시는 새 current Knowledge에 자동 반영되지 않는다.
- 신규/삭제 장면을 명시적으로 기록하고 이전 원문·상태·출력·HOLD 이력을 보존한다. 폴더 전체 삭제 명령은 사용하지 않으며, 현재 입력에서 빠진 개별 파일의 제거도 preimage와 journal로 복구 가능하게 처리한다.
- 변경/삭제 장면을 근거로 삼던 Knowledge는 원본 current 파일을 고치지 않고 `knowledge-scope-overrides.json`의 record 해시로 **참고 전용** 표시를 적용한다. PRO가 새로운 근거와 review_id로 다시 승인하면 그 새 record에는 기존 표시가 적용되지 않는다. 역사적 source_ids는 `source-history.json`에 보존한다.
- source switch와 승인 상태·출력·HOLD·continuation·보관 사본·영수증은 하나의 journal에 기록한다. 중단 시 다음 정상 명령이 마저 복구하며, 외부 편집 충돌은 자동 덮어쓰지 않는다.

출력이 바뀐 뒤 manifest 재생성·검사는 기존 게시 준비 절차에서 수행한다. `update-apply`가 원격 CDN을 바꾸거나 manifest 생성과 게시를 자동 실행하지 않는다.

새 clone의 최초 입력에는 기존 `intake generate → novel init`을 사용한다. **기존 작업의 업데이트에는 위 maintenance 절차**를 사용한다. manifest나 catalog 해시를 수동 교체하여 오류를 넘기지 않는다.

## 작업 백업과 복구

GitHub의 코드/승인 게시물만으로는 초벌·API 호출 원장·검수 rounds를 복구할 수 없다. 아래 백업은 Novel 입력과 상태, work/novels 전체, 승인 출력과 지식 변경 이력, 관련 운영 코드를 담고 모든 항목의 SHA-256을 검증한다. 프로세스/사용자 환경 변수를 내보내지 않는다. 백업은 비공개로 보관한다.

```powershell
python -X utf8 tools/update/cli.py novel-maintenance backup --out work/translation-backups/novel-001.zip
python -X utf8 tools/update/cli.py novel-maintenance restore --archive work/translation-backups/novel-001.zip --destination work/restore-check-001
python -X utf8 tools/update/cli.py novel --repo work/restore-check-001 verify
```

복원 대상은 **새 빈 폴더**여야 한다. 기존 Git clone 위로 덮어쓰지 않는다. ZIP 전체의 경로·해시·정책을 먼저 검증하고 경로 탈출, 링크, 중복 경로를 거절한다. 복원 후 승인 상태와 출력도 다시 대조한다.

이 백업은 원본 번들/전체 extractor 스냅샷과 게임 파일을 포함하지 않는다. 원본 추출 스냅샷은 별도로 보존해야 한다. 같은 드라이브의 복원 시험 사본은 장치 고장에 대비한 외부 백업을 대신하지 않는다. 실제 외부 보관 위치는 사용자가 정한다.

기본 명령과 API 실행 범위는 [OPERATOR_KO.md](OPERATOR_KO.md), [NOVEL_API_KO.md](NOVEL_API_KO.md)를 따른다. UI/master API 초벌·플러그인·폰트·이미지 작업은 이 도구의 변경 범위가 아니다.
