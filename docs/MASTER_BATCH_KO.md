# Master Pro 배치

UI 1,183행은 UI_RESTART001로 로컬 적용 완료했다. Master는 별도 `master` 명령과 `work/master/`에서 진행한다. 정본 출력은 기존 `translations/ko/master.json`과 `master-bindings.json` 형식을 유지한다. UI 사전과 Novel을 다시 번역하거나 게임·Git/CDN을 자동 변경하지 않는다.

로컬 `tools/master_selection.py`가 원문에서 표시 필드를 선정한다. ID·kana·scenario_name·helpId·mission target과 스킬 조건의 option 배열, charm searchName은 번역에서 제외한다. property_sheet는 원본 키 18의 로그인 보너스 표시, 키 16의 전용 무기 개방 안내만 포함하며 나머지 설정을 보존한다. JSON 이미지 참조, 리소스 경로, 숫자·기호·고정 약어도 별도로 보존한다. 표에 남아 있는 개발용 이름을 실제 게임에 노출된다고 단정하지 않으며, 선택한 name/text 필드의 번역을 준비한다.

`work/master/pro-plan/plan.json`은 현재 확정된 전체 계획이다. MASTER001의 대상과 기존 입력 ZIP은 그대로 유지하고, 이후는 용도·테이블별로 묶었다. 작은 묶음은 관련 용도끼리 합치고 배치당 약 40만 자를 목표로 나눈다. 묶음별 평균이 목표에 가까워지는 분할 수를 선택하며, 작은 테이블은 통째로 유지하고 큰 테이블은 원본 레코드 사이에서 나눈다. 40만 자는 목표 분량이며 실행 중 검사·차단 조건이 아니다. `master status`와 `master plan`에서 배치별 용도·행 수·글자 수를 확인할 수 있다.

`selection.json`의 대상 행과 `SOURCE_ONLY.json`의 제외 항목은 유지한다. 계획은 원문만 나누고 최신 Names·Knowledge·승인 Master 문맥은 각 export 시점에 담는다. 기존 Master 8건도 참고 자료를 제공해 새 Pro 배치에서 재검수하며 적용 전까지 기존 결과를 유지한다. MASTER001 ZIP에 적힌 총 8배치는 최초 생성 시점의 정보다. 현재 총 배치 수와 진행 순서는 로컬 plan.json을 따르며 이후 입력에는 변경된 수량을 담는다.

입력 ZIP에는 table/field/JP 식별자, 모든 원본 위치, 레코드의 부모 ID·이름·분류 문맥, 캐릭터 ID 대조표, 빈 Stage A, 최신 Names·Knowledge·승인 UI·승인 Master, 동결 정책과 폰트 계약, [시작 프롬프트](PRO_START_MASTER_KO.txt), portable 검사 도구가 들어간다. Pro는 분류를 다시 결정하지 않고 번역·자체 재검수·행별 HOLD만 수행한다.

`master_packet.py`는 UI에서 사용한 `ui_packet.py`의 동일한 검사·freeze 구현을 사용한다. Stage A와 Stage B를 따로 보존하고, 원문과 행 ID·순서, 초벌 해시, 명시적 승인, 태그·개행·숫자를 연결한다. 새로운 별도 승인 단계는 없다. 기계 검사는 의미 검수를 증명하지 않는다. 실제 게임 표시와 전체 번역 품질 확인도 별도다.

아래 명령은 `D:\monmusu_workspace`의 PowerShell 기준이다.

```powershell
python -X utf8 tools/update/cli.py master plan
python -X utf8 tools/update/cli.py master export
```

반환은 `D:\Downloads\RETURN_MASTER001.zip`처럼 배치 번호를 포함한다.

```powershell
python -X utf8 tools/update/cli.py master check --return-zip 'D:\Downloads\RETURN_MASTER001.zip'
```

`READY_TO_APPLY`이면:

```powershell
python -X utf8 tools/update/cli.py master apply --return-zip 'D:\Downloads\RETURN_MASTER001.zip'
```

`APPLIED_LOCAL` 또는 `ALREADY_APPLIED` 후 다음 입력을 만든다.

```powershell
python -X utf8 tools/update/cli.py master export
python -X utf8 tools/update/cli.py master status
```

export는 아직 적용하지 않은 첫 배치를 반환한다. 입력이 이미 있으면 그 파일을 그대로 돌려주며 새 중복 배치를 만들지 않는다. 받은 ZIP과 초벌·검수·EVIDENCE·보고서는 `translation/state/master-returns/`에 보존한다. apply는 해당 배치의 명시 승인 행만 기존 transaction으로 병합하고 다른 Master 배치와 UI 판정을 보존한다. 부분 반환은 재개용이며 최종 완료본으로 적용하지 않는다.

Master에서 확정한 번역은 다음 입력의 `reference/approved_master.json`으로 누적된다. Names·Knowledge 파일 자체의 변경은 이번 반환 형식에서 자동 승인하지 않는다. 용어/지식 후보는 보고서에 남기고, 원래 Names와 적용 범위가 맞는 Knowledge를 계속 참고한다. 전체 배치 완료 시 `MASTER_COMPLETE`이며 HOLD 수는 별도 표시한다.

## 게임 업데이트 후 Master 증분

`master plan`은 기존 계획을 다시 연다. 이전 배치가 모두 적용된 상태에서 원본 버전이 바뀌면 `master increment`로 새 작업 사본을 만든다. 두 버전의 `ablist.json`과 수집한 Master 번들을 사용한다. 번들 디렉터리가 여러 개면 `--bundles`를 반복해서 지정한다. 번들 읽기에는 추출기 가상환경이 필요하다.

다음은 `D:\monmusu_workspace` PowerShell에서 사용하는 예시다. 실제 저장 위치와 버전에 맞게 경로를 지정한다. 현재 목록의 상위 폴더 이름은 `버전_수집시각` 형식이다.

```powershell
$stage = 'work/master-staging/bbd7a4ae3c'
extractor/.venv/Scripts/python.exe -X utf8 tools/update/cli.py master increment `
  --previous-manifest 'work/update-20261221/remote/manifests/48d68e8c30_20261220T203710128665Z/ablist.json' `
  --manifest 'work/audit-1223/manifest/manifests/bbd7a4ae3c_20261226T041931684633Z/ablist.json' `
  --bundles 'work/audit-1223/manifest/missing3' `
  --bundles 'work/update-20261221/remote/bundles' --stage $stage
```

`MASTER_STAGED`의 `current`는 해당 게임 버전의 전체 원문 쌍이고 `cumulative`는 이전 버전에만 있던 쌍까지 보관하는 누적 계획이다. 사본의 `work/master/pro-plan/active.json`은 현재 테이블·클래스와 비활성 행 ID를, `increments/<버전>.json`은 추가·삭제·번역 대상·제외 사유·실제 위치를 기록한다. 이미 승인된 동일한 테이블·필드·원문이 다시 등장하면 이전 판정을 유지한다. 다른 테이블에서 승인된 원문은 새 위치에서 검수한다.

신규 표시 대상이 있을 때만 다음 배치가 생긴다. 이 예시에서는 MASTER015다. 반환본을 받으면 아래 명령을 순서대로 실행한다. `apply`는 `check`가 `READY_TO_APPLY`일 때 실행한다.

```powershell
python -X utf8 tools/update/cli.py master export --root $stage
python -X utf8 tools/update/cli.py master check --root $stage --return-zip 'D:\Downloads\RETURN_MASTER015.zip'
python -X utf8 tools/update/cli.py master apply --root $stage --return-zip 'D:\Downloads\RETURN_MASTER015.zip'
python -X utf8 tools/update/cli.py master status --root $stage
```

`--root $stage` 적용은 사본에서 끝난다. 정본 통합에서는 Master 원문·위치·작업 계획, 새 인계와 영수증, 승인된 Master 번역과 바인딩을 함께 반영한다. `translations/ko/ui/decisions.json`은 UI와 Master가 공유하므로 사본 생성 후 별도 UI 변경이 있었다면 최신 UI 행을 보존한다. 이전 반환 보관함은 정본에 그대로 둔다. 게임 설치, 공개 매니페스트와 CDN은 이 명령에서 수정하지 않는다.
