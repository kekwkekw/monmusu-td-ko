# 게임 업데이트 영향 분석

저장된 Windows R18 목록 두 개를 비교해 변경 번들, 그 번들을 참조하는 화면 후보, 현재 확보한 근거를 나눈다. `update-impact`는 로컬을 읽어 지정한 출력 폴더에만 쓴다. 수집, 번역, 승인, 설치, 게시를 실행하지 않는다.

## 새 목록을 받을 때

작업 루트의 PowerShell에서 실행한다. [수집기 안내](../extractor/README.md)의 `crawl`을 이용해 새 회차의 `remote`에 수집한다. 단계별로 명령이 성공한 뒤 다음 명령을 실행한다. 아래 예시에서 이전 버전은 12월 21일 전체 수신본이다. 실제 적용한 기준선이 바뀌면 이전 목록과 이전 색인을 함께 바꾼다. `--reuse-inventory`는 실제 파일 경로가 담긴 기존 수신 기록을 가리킨다.

```powershell
$py = 'extractor/.venv/Scripts/python.exe'
$prev = 'work/update-20261221'
$next = 'work/update-next'
& $py -X utf8 tools/update/cli.py crawl --remote "$next/remote" --refresh-manifest --reuse-inventory "$prev/remote/acquisition-final.jsonl"
```

`acquisition-final.jsonl`과 같은 회차의 `ablist.json`이 있으면 다음 명령으로 기존 색인을 재사용한다. `--emit-index`는 추가 및 변경된 번들만 기존 `index_remote.inspect_bundle`로 연다. 이 파싱에는 수집기 전용 가상환경의 UnityPy 버전이 필요하다. `finish-acquisition`은 별도 원격 입력 파일을 만들 때 사용한다.

```powershell
& $py -X utf8 tools/update/cli.py update-impact --previous "$prev/remote" --previous-index "$prev/containers.jsonl" --current "$next/remote" --emit-index --out "$next/impact"
```

두 회차 모두 `index-remote` 전체 색인이 있다면 `--emit-index` 대신 `--current-index "$next/containers.jsonl"`을 준다. 첫 색인이 없으면 수집기의 `index-remote`로 만든다. 이전 색인이 `impact`에 있다면 `--previous-index "$prev/impact/containers.jsonl"`을 쓴다. 부분 수집을 담은 목록을 승인된 번역 기준으로 자동 승격하지 않는다.

## 목록만 비교하거나 조사 자료를 연결할 때

- `--previous`와 `--current`는 수집 폴더 또는 `ablist.json` 파일이다. 둘과 `--out`만 있어도 경로별 비교와 이전 및 현재의 역방향 의존 관계를 계산한다. 버전은 같은 폴더의 `manifest-source.json`에서 읽는다. 필드가 없으면 `null`로 남긴다.
- `--watch <논리경로.bytes>`를 반복해 불변 항목의 참조 현황도 볼 수 있다. 색인에 있는 SpriteAtlas는 자동으로 포함한다. 실제로 바뀐 번들만 영향 추적의 출발점이다.
- `--cache <게임_Data/Caches>`는 현행 목록의 `hash+path` 폴더와 그 아래 해당 해시의 `__data`를 찾는다. 변경분 실물에 대해서만 크기와 SHA-256을 계산한다. 수정 시각과 과거 캐시는 판정에 쓰지 않는다. 해시를 검증할 이전 기록이 없으면 `key_and_size_only`로 남긴다.
- `--audit <조사폴더>`는 12월 26일 조사 형식에 맞춘 입력이다. `manifest/summary.json`의 이전·현재 버전과 `manifest/assets.json`의 번들 키를 대조한다. `manifest/missing3.json`이 있으면 별도 수신본도 확인한다. 실제 파일과 기록의 해시가 일치한 변경분만 영수증 없이 새 색인에 보탤 수 있다. `text`와 `images`의 기존 대조 결과를 별도로 요약한다.
- `--image-results <회차폴더>`는 해당 회차의 `common/decisions.json`, `texture/evidence.json`, `catalog/summary.json`, `catalog/changes.json`, `catalog/bindings.json`을 해시와 함께 연결한다. 다른 조사 파일은 `--comparison <파일>`로 반복해서 연결할 수 있다. 회차 결과가 바뀐 뒤 다시 실행해 기록을 갱신한다.

## 회차 단위 실행

저장소 루트의 PowerShell에서 수집기용 Python 환경을 사용한다. 이전 폴더에는 `remote/`와 `containers.jsonl`이 필요하다. 이전에 `round prepare`로 만든 폴더라면 `report.json`의 수집 위치와 `impact/containers.jsonl`을 사용한다. 외부 수집본을 재사용했다면 해당 폴더도 보존한다.

```powershell
$python = '.\extractor\.venv\Scripts\python.exe'
& $python -X utf8 tools/update/cli.py round prepare --previous work/update-previous --out work/update-next
```

- 새 회차는 새 출력 폴더에서 시작한다. 이미 수집한 자료를 오프라인에서 분석하려면 `--current work/update-next/remote`를 지정한다. 내장 파일과 메타데이터는 설정에 지정한 현재 게임에서 읽는다.
- 분석이 중단되면 같은 명령을 다시 실행한다. 완료된 `remote/`는 재수집하지 않는다. `pending.json`이 남은 경우 기본 수집기는 기존 스냅샷부터 이어받으며, 명시한 `--current`가 미완료이면 중단한다.
- 미완료 분석의 `impact/`, `inputs/`, `common/`, `battle/`와 작업표는 `.interrupted-<ID>/`에 보존한 뒤 새로 만든다. 검수 파일은 이들 폴더 밖에 보관한다. 마지막에 `report.json`이 생성된 회차는 검토 필요 상태여도 덮어쓰지 않는다.
- `REPORT_KO.md`에서 변경 범위와 분야별 `inputs/*-todo.json`을 확인한다. 시나리오는 같은 그리드·헤더·원문 셀이 양쪽에서 유일하게 일치한 이동 행에만 기존 번역을 제안한다. HOLD와 승인 기록은 유지한다. Master는 테이블·클래스·필드·원문을 대조한다. UI는 변경 번들의 표시 필드와 설치된 코드 문자열을 분류한다.
- 독립 이미지의 모든 위치는 `inputs/images.json`에 남긴다. 번들 또는 객체 ID가 바뀐 전체 텍스처는 이름·크기·압축 원본·표시 픽셀이 일치하고 화면 경로 제한 없이 한 가지 번역만 연결될 때 `known_texture_hash`로 분류한다. 새 번들에 포함된 공용 아이콘은 다른 번들에서 같은 종류·이름·크기·픽셀이 유지된 경우에만 `same_as`로 연결한다.
- 같은 번들에서 여러 이름으로 반복되던 그림에 새 이름이 붙으면 `existing_alias`로 기록한다. 기존 이름에 다른 그림이 들어오면 이 분류를 적용하지 않는다. `observed_original`은 `translation/images/observations.json`에 기록된 원본 유지 의견과 일치한 위치다. 스프라이트는 연결된 텍스처와 잘라낸 그림을 함께 확인한다. 두 분류의 근거는 `inputs/image-observations.json`에서 검토한다. 이 기록은 승인 장부, 사용자 제외 결정, 게임에 배포할 데이터에 반영되지 않는다.
- 사용자 제외는 기존 원본 해시에만 적용한다. 다른 아틀라스의 경로는 `inputs/atlases.json`, 삭제는 `inputs/removed.json`에 남긴다.
- Common 변경 시 `common/index.html`에서 비교한다. 최신 파일·객체 ID·텍스처·영역·픽셀이 기존 승인 규칙과 일치하는 `registered` 항목은 종전 연결을 보존한다. 원본이 달라지면 캔버스와 검토 기록을 대조한다. 같은 원본 쌍과 한글 PNG에 대한 기록만 `--reviews 경로`로 다시 사용한다. 기존 규칙 밖의 캔버스 차이는 `common/unbound.json`에서 확인한다. 재압축 차이도 포함된다. [전투 판정 절차](IMAGE_REBIND_KO.md)에 따른 `battle/catalog`는 로컬 검토용이다.
- 종료 코드 2이면 오류 출력 또는 `inputs/issues.json`, `common/decisions.json`, `battle/report.json`을 확인한다. 정상 종료는 입력 준비까지 의미한다. 번역 및 의미검수, 승인본 반영은 분야별 기존 절차에서 수행한다.

승인 데이터로 로컬 실행용 폴더를 만들 때는 다음 명령을 사용한다. 비어 있는 `dist/` 하위 폴더를 지정한다.

```powershell
& $python -X utf8 tools/update/cli.py round assemble --out work/update-next --destination dist/update-next
```

`assembly.json`에는 실제 포함한 매니페스트 해시와 이미지 버전, 수집 버전, 준비 이후 승인본 변경 여부가 기록된다. 승인 매니페스트에 없는 로컬 후보는 포함하지 않는다. 두 명령은 게임 설치나 Git·CDN 게시를 수행하지 않는다.

## 결과 해석

|파일|확인할 항목|
|---|---|
|`delta.json`|목록·영수증·색인의 버전과 해시, 직접 변경마다 이전/현재 키·크기·CRC·의존성, 컨테이너 내부 경로와 Unity 객체 종류별 개수 차이|
|`impact.json`|변경 원인별 이전·현재 참조 관계, 간접 영향만 받은 번들, 프리팹·장면 후보 경로|
|`coverage.json`|분모와 미확인 자료, 캐시와 수신 증거, 기존 번역·이미지 비교 자료 링크 및 파일 해시|
|`containers.jsonl`|선택적으로 생성하는 현행 전체 색인. 원본 목록 순서와 LF를 사용한다. 수신 영수증은 따로 관리한다.|

`changed`는 해시·크기·CRC 중 하나 이상이 다른 경우다. 의존성이나 배포 속성만 달라졌으면 `metadata_only`에 포함한다. 각 번들에서 `via`를 따라가면 변경된 원인 번들까지의 최단 참조 경로 하나가 나온다. `distance=1`은 직접 참조다. 삭제된 원인 번들의 이전 참조도 남긴다. 순환 참조와 여러 경로로 도달한 번들은 같은 버전과 원인 안에서 한 번 센다. 이전·현재 그래프를 서로 이어 붙이지 않는다.

영향을 받은 화면 후보 수만으로 번역 누락이나 오표시를 판정할 수 없다. 원화 대조는 연결된 이미지 검토 결과, 텍스트 판단은 영역별 비교와 승인 기록을 따른다. `client_version_changed`는 목록에 기록된 클라이언트 버전의 변화만 나타낸다. 내장 파일·실행 후크·실기 화면은 별도 확인 대상이다.
