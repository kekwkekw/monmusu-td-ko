# 이미지 번역본을 최신 게임 에셋에 연결하기

## 0.9.11 Common 정책

처음 보는 Common 아틀라스에서만 `images.json`의 선택 필드 `common_policy.fixed`를 사용한다. 95개 이름의 허용 목록에 승인 ID, 검수 ID, PNG 해시, 크기, 영역 크기·여백·회전, 경로 조건을 고정했다. 같은 이름·크기에 서로 다른 출력이 있으면 허용하지 않는다. 등록된 아틀라스와 정책이 없는 구판은 기존 픽셀 검증을 유지한다. 번역 PNG의 파일 검증은 두 경로에서 동일하다.

월간 패스, 목장, 스타트 대시 2종, 메인·서브 스토리, 비밀, 육성 재료, 던전 디펜스는 그림이 바뀐다. 육성 분류 배지는 승인본이 두 종류다. 이 10종과 새 이름은 자동 허용하지 않는다. 전투·이벤트 아틀라스와 독립 배너도 기존 기준을 따른다.

1. 회차별 `common/index.html`에서 고정 연결과 과거 픽셀 일치를 구별한다. 둘 다 원본 승인 기록을 새로 만들지 않는다. 과거 일치는 이름, 크기, 영역 구조와 기존 픽셀 해시가 같은 경우다.
2. 고정 후보도 매번 병렬 비교한다. 경로·객체·영역 변화와 픽셀 차이의 평균, 최댓값 및 국소 변화를 검사한다. `common/retire-fixed.json`의 이름은 해당 회차 미리보기에서 고정 허용을 철회한다. 자동 판정은 의미 검수가 아니다. 같은 크기로 문구만 바뀌면 검사 전에 과거 이미지가 표시될 수 있다. 신규 관측이 적은 참과 금기의 신전을 우선 확인한다.
3. 실제 변경을 확인하면 `python -X utf8 tools/common_policy.py --retire 이름`으로 해당 이름만 로컬에서 해제한다. 이어서 `python -X utf8 tools/build_manifests.py`와 같은 명령의 `--check`를 실행한다. 승인 장부와 기존 PNG는 보존한다. 검토한 변경을 별도 배포하고 클라이언트가 새 매니페스트를 받아 재시작해야 적용된다. 오프라인 사용자는 기존 판을 유지한다.
4. 고정 등록은 자동으로 늘리지 않는다. 새 항목을 검토할 때는 `common_policy.pin`으로 같은 이름의 전체 스프라이트 후보와 승인 ID를 대조한다. 기존 고정 이미지의 번역 PNG나 경로 조건을 변경하는 경우에도 다시 검토한다.

로컬 제작본을 크롤러가 찾은 원본과 대조하고 실기용 폴더를 만든다. 두 명령 모두 원본 번들, 번역 PNG, 검수 기록과 게임 설치 폴더를 읽기만 한다. GitHub와 CDN에 접근하지 않는다.

## 입력

- 같은 수집 회차의 `acquisition-final.jsonl`과 `index-remote`가 작성한 `containers.jsonl`을 사용한다. 새 수집은 [추출기 문서](../extractor/README.md)를 따른다. 폴더 경로에는 세션별 값을 넣는다.
- 기존 [이미지 추출기](../tools/image_intake.py)가 만든 `catalog.sqlite`와 `pixels/`, 작업 회차별 `ready/index.json`과 PNG가 필요하다. 이 자료는 로컬 작업용이다. 번들 분석에는 UnityPy와 Pillow를 사용한다.
- `--base`에는 기존 검수본을 지정한다. 원본 아틀라스 이름이 바뀌어도 기존 화면 경로와 출처 이력은 보존한다. `--aliases`는 원본 변형을 비교한 기록이 있을 때 사용한다.

## 실행

아래는 12월 12일 전체 수집 자료와 이후 로컬 캐시를 사용한 예시다. 작업 폴더 루트의 PowerShell에서 실행한다. 게임 설치 위치가 다르면 `$gameData`를 변경한다.

```powershell
$scan = 'work/astra-audit-20261212'
$work = 'work/canvas-port'
$gameData = Join-Path $HOME 'mnms_td_r18/monster_musume_tdx_Data'
python -X utf8 tools/update/cli.py image-rebind `
  --containers "$scan/containers.jsonl" --remote "$scan/remote" `
  --inventory work/images/20261202/catalog.sqlite `
  --ready work/images/20261202/production/ready/index.json `
  --ready work/translation-20261212/images/ready/index.json `
  --game-data "$gameData" --cache "$work/image-cache" `
  --base "$work/restored/images.json" `
  --aliases "$work/atlas-qa/decisions.json" `
  --out "$work/bulk-latest"

python -X utf8 tools/update/cli.py image-stage `
  --base "$work/restored" --bulk "$work/bulk-latest" `
  --out "$work/combined"
```

`image-rebind`는 원본이 바뀐 번들만 새로 읽는다. 이전 SQLite에 번들 해시와 객체 수가 일치하면 해당 자료를 쓰고 새로 조사한 결과는 `--cache` 아래 번들별로 보관한다. `--game-data`는 설치된 sharedassets와 수집 당시 version.json 이후에 바뀐 게임 캐시 폴더를 추가 탐색한다. 타임스탬프는 검색 범위를 줄이는 용도다. 새로 받은 다른 번들을 명시하려면 `--extra-bundle 경로`를 반복해서 지정한다. 캐시는 수집 자료에 추가되므로 과거 번들도 포함될 수 있다.

`image-stage`는 기존 검수본을 앞에 두고 뒤에 로컬 카탈로그를 그대로 연결한다. PNG의 SHA-256, 크기와 캔버스를 대조하고 동일한 PNG는 한 번만 저장한다. 기존 검수본의 화면 지정 규칙을 덮는 항목은 합치지 않는다. 출력에는 `images.json`과 `images/<sha256>.png`가 있다. 동일 폴더로 재실행해도 더 이상 참조하지 않는 파일은 삭제하지 않는다. 별도 폴더를 사용하면 현재 목록에 해당하는 파일만 얻을 수 있다. 게임 설치와 실기 확인은 별도 작업이다.

## 적용 판단

- v1의 `image-rebind`와 `image-stage`는 종류·이름·캔버스 크기와 원본 텍스처 이름·크기가 모두 같을 때 화면 경로를 비교한다. `ready/index.json`의 `context_suffixes`가 비어 있거나 없으면 모든 경로에 해당한다. `Home/Button`은 `Button`과 겹치며 `OtherHome/Button`과는 겹치지 않는다. 두 규칙에 모두 텍스처 샘플이 있고 오차 범위가 겹치지 않으면 각각 유지할 수 있다.
- `bindings.json`에서 선택 조건별 원본 픽셀 해시, 기존 제작본의 식별자, 재사용 근거를 확인할 수 있다. `changes.json`에는 변경 원본과 이전 픽셀 후보, 기존 검수본의 화면 경로와 현재 아틀라스, 미연결 입력과 이유가 있다. `summary.json`은 제작 입력 수와 실행 조건 수, 고유 PNG 수를 구분한다.
- 같은 이름과 캔버스를 가진 Sprite라도 원본 텍스처의 이름과 크기를 확인한다. 아틀라스 내부에 잘린 실제 픽셀 영역과 화면에 표시할 전체 Sprite 영역을 구분한다. 같은 조건에서 서로 다른 원본이 겹치면 Sprite 연결을 생략한다.
- 구분이 필요한 독립 텍스처는 원본 전체에서 32×16 지점의 RGBA를 추출해 `source_rgba`에 기록한다. 번역하지 않은 원본과 구분할 수 없는 경우도 제외한다. 구분 결과는 런타임에서 원본을 읽을 수 있을 때만 유효하다.
- 뽑기의 단독 이름표(`charaname_숫자`)는 지금 원본이 한 종류뿐이어도 표본이 있어야 연결한다. 전체 크기의 Sprite와 RawImage가 같은 텍스처 규칙을 거치도록 이름·크기만으로 먼저 선택되는 Sprite 규칙을 생략한다. 일치하는 원본을 확인할 수 없으면 일본어 그림을 유지한다.
- DXT5 원본을 GPU로 읽으면 일부 보간 색상이 추출값과 다를 수 있다. 런타임은 채널별 최대 오차 8 이하, 전체 절대 오차 평균 1.5 이하를 함께 요구한다. `image_rebind.separate`는 같은 이름과 크기의 다른 원본 모두에 대해 최대 차이가 16을 넘거나 평균 차이가 3을 넘는 경우에만 연결한다. 이 기준이 바뀌면 원본 추출값과 런타임 양쪽에서 함께 확인한다.
- 스프라이트를 새 아틀라스에 다시 넣으면 글자는 같아도 압축 때문에 픽셀이 달라질 수 있다. 새 픽셀을 자동으로 승인하지 않는다. 새 원본, 이전 원본과 완성한 한국어 PNG를 대조하고 동일한 도안인 경우만 아래 형식으로 `--aliases` 목록에 기록한다. 목록이 없으면 이 옵션을 생략한다. `pixel`은 이번 원본, `source`는 기존 ready 입력의 원본 픽셀 해시다. 이름과 크기만 같고 문구, 날짜나 그림이 바뀌면 새 번역 후보로 둔다.

```json
[
  {
    "name": "Example",
    "texture": "sactx-example",
    "pixel": "<new-pixel-sha256>",
    "source": "<ready-source-pixel-sha256>",
    "decision": "same_design"
  }
]
```

`local_visual_review_passed` 상태를 그대로 유지한다. 이 상태는 실기 통과나 게시 승인과 구분되며 공개 카탈로그 검사를 통과하지 않는다. 테스트는 다음 명령을 사용한다.

```powershell
python -X utf8 -m unittest discover -s tools -p 'test_image*.py' -v
```

## 이미지 v2 로컬 갱신

MonmusuMod 0.9.4부터 로컬 검수용 `images.json`에서 원본 그림과 한글 파일을 분리한다. 검수된 PNG의 파일명, ID, 검수 상태와 화면 경로는 유지한다. `image-stage`와 `image-rebind`는 v1 제작 도구이고 v2 설치본에 직접 덮어쓰지 않는다. 새 카탈로그는 별도 폴더에 조립한다. 공개 manifest와 CDN에는 넣지 않는다.

먼저 [갱신 영향 분석](UPDATE_IMPACT_KO.md)으로 이번 원격 목록의 번들 경로와 실제 파일을 확인한다. 예전 캐시와 현행 원본의 파일 수정 시각만 비교하면 과거 배너가 섞일 수 있다.

### 최초 이행

기존 v1 카탈로그와 그 검수 시점의 원본 자료를 함께 사용한다. `tools/image_texture_evidence.py`는 수집 영수증과 원본 인벤토리에서 독립 이미지의 전체 RGBA와 원본 바이트를 확인한다. `tools/image_texture_d3d11.py`를 어댑터별로 실행하면 같은 입력에 대한 DXT 디코딩 변형을 추가할 수 있다. 사용 가능한 환경에서 생성한 결과만 전달한다. GPU 도구 DLL은 오프라인 비교용이며 게임 설치 파일에는 포함하지 않는다.

`tools/image_fixed_atlas.py`는 Battle·BattleResult·Event와 내장 Battle을 원본 경로 ID까지 대조한다. 예전 아틀라스의 번역을 새 도안에 자동으로 승인하지 않는다. 아래는 이행 작업 디렉터리에서 사용하는 PowerShell 명령이다. `$base`는 검수된 카탈로그 폴더, `$dir`은 자료 출력 경로, `$version`은 현재 원격 목록의 자산 버전이다.

```powershell
python -B -X utf8 tools/update/cli.py image-refresh --base $base --version $version `
  --atlas "$dir/common/decisions.json" --fixed "$dir/fixed/regions.json" `
  --texture "$dir/texture" --gpu "$dir/texture/gpu_nvidia.json" `
  --gpu "$dir/texture/gpu_evidence.json" --out "$dir/catalog"
```

### 전투 판별 갱신

#### 0.9.10의 실행 중 판별

게임의 자산 버전과 번역 카탈로그 버전이 같으면 기존 판별을 사용한다. 버전이 달라지면 전투 밖에서 게임 로더의 현재 파일 목록을 조회한다. Battle·BattleResult·사거리 번들은 현재 키가 지정한 캐시 파일의 길이와 SHA-256을 확인한다. 내장 Battle은 `sharedassets1.assets`와 연결된 `.resS`를 함께 대조한다. 파일 읽기는 백그라운드에서 처리한다.

승인된 원본 해시와 스프라이트 경로 ID가 카탈로그 근거와 일치하는 항목만 현재 버전에서 허용한다. 화면에 적용할 때 텍스처 이름·크기, 스프라이트 영역·여백·회전도 확인한다. 다른 버전의 캐시를 검색하지 않는다. 근거가 부족한 항목은 일본어로 남으며 전투 중에는 새 GPU 원본 판독이나 번들 검사를 시작하지 않는다.

`MM_BATTLE_PROOF`의 `keys`는 확인한 원격 번들 키 수이고 `rules`는 카탈로그 중 원본 대조를 통과한 항목 수다. 화면 적용은 `MM_IMAGE_APPLIED`로 별도 확인한다. 결과는 현재 실행에만 사용하므로 정식 갱신에는 아래 재연결 절차가 필요하다.

#### 0.9.10 개발 도구로 자동 재연결

[갱신 영향 분석](UPDATE_IMPACT_KO.md)의 수집과 `--emit-index`를 마친 뒤 다음 명령을 사용한다. 출력에는 비어 있거나 아직 만들지 않은 폴더를 지정한다.

```powershell
$py = 'extractor/.venv/Scripts/python.exe'
$next = 'work/update-next'
$builtin = "$HOME/mnms_td_r18/monster_musume_tdx_Data/sharedassets1.assets"
& $py -B -X utf8 tools/update/cli.py image-battle --base translations/ko `
  --manifest "$next/remote" --index "$next/impact/containers.jsonl" `
  --builtin $builtin --out "$next/battle"
```

- `--previous <이전 remote 폴더>`를 추가하면 원격 번들 키의 전후 값을 함께 기록한다. 저장한 목록만 있을 때는 `--bundles <수집된 bundles 폴더>`로 원본 위치를 더 지정할 수 있다. 현행 목록의 키·크기와 색인의 SHA-256이 모두 맞아야 한다.
- 현행 기준 원격 Battle 14건, 내장 Battle 14건, BattleResult 1건, 사거리 2건을 검사한다. 내장은 `.assets`와 연결된 `.resS`를 함께 식별한다. 원본 해시, 스프라이트 경로 ID와 크기를 대조하고 아틀라스는 영역·회전·픽셀까지 비교한다. 독립 사거리 표시는 기존 GPU별 해시를 유지한다.
- `report.json`에서 항목별 `exact`와 `review`를 확인한다. 재검토가 필요하면 종료 코드 2를 반환하고 새 카탈로그를 만들지 않는다. 원본이 바뀌었으면 도안을 재검토한다. 아틀라스 이름이나 좌표만으로 승인하지 않는다.
- 전부 일치하면 `regions.json`과 `catalog/`가 생성된다. Common 비교 결과까지 적용하려면 같은 기준본에서 만든 `--atlas "$next/common/decisions.json"`을 추가한다. 생략하면 전투 외 항목은 유지한다. 결과는 로컬 후보이며 검수 장부·공개 데이터·게임 설치본은 변경하지 않는다.
- 별도로 `image-refresh`를 사용하면 `summary.json`의 `stale_battle_ids`에서 버전이 맞지 않는 전투 항목을 확인한다. 자동 생성한 `regions.json`은 같은 기준 카탈로그와 대상 버전에만 사용할 수 있다.

#### 수동 경로와 Event 동시 수집

현재 원본 목록에서 btl_rangetarget.prefab을 담은 번들을 찾아 $pointers에 지정한다. 새 버전에 대한 전투 근거를 생성할 때에는 아래 결과를 다음 단계의 --fixed로 전달한다. 현재 기준 아틀라스 29건과 독립형 아군·적 사거리 2건이 대상이다. 사거리 번들 SHA-256과 기존 스프라이트 경로 ID를 대조하고 동일한 경우에만 기존 영역과 GPU 판별값을 승계한다. 다르면 변경된 원본을 재검토한다.

~~~powershell
python -B -X utf8 tools/image_fixed_atlas.py --catalog "$base/images.json" --battle $battle --battle-result $result --event $event --builtin $builtin --pointers $pointers --out "$dir/fixed"
~~~

### 다음 Common 교체

1. `$base`를 직전 v2 폴더로 설정한다. `$old`와 `$new`는 이전 및 최신 Common 번들이고 `$builtin`은 내장 Common이 있는 assets 파일이다.
2. 아래 첫 번째 명령을 실행한다. `index.html`에서 원격 전후와 내장 원화, 기존 한글을 함께 본다. 완전히 같은 도안은 자동으로 분류한다. 바뀐 도안은 검토 기록이 없으면 연결하지 않는다. 다시 검토할 때는 같은 명령에 `--reviews "$dir/common/reviews.json"`을 덧붙인다.
3. 검토 파일의 키는 스프라이트 이름이다. 각 값에 `origin`(old/builtin), `source`와 `target`(회전·여백 복원 후 원본과 신규 캔버스 해시), `approved_png`(기존 한글 해시), `decision`(same_design/exclude), `reason`을 둔다. 글자가 작아도 기한, 대상, 배율, 인물이 바뀌면 예전 한글을 연결하지 않는다.

```powershell
python -B -X utf8 tools/image_atlas_compare.py --old $old --new $new --builtin $builtin `
  --catalog "$base/images.json" --out "$dir/common"
python -B -X utf8 tools/update/cli.py image-refresh --base $base --version $version `
  --atlas "$dir/common/decisions.json" --fixed "$dir/fixed/regions.json" --out "$dir/catalog"
```

v2 간 갱신은 기존 독립 텍스처의 증거를 그대로 유지하고 승인된 아틀라스 변형만 추가한다. 같은 입력을 반복하면 중복을 만들지 않는다. `--fixed`에는 실제 사용 중인 v2 카탈로그와 현행 원본에서 다시 생성한 자료를 준다. 이 옵션을 생략하면 전투 근거의 버전이 갱신되지 않는다. 새 버전에서는 0.9.9가 원문을 표시하며 0.9.10은 실행 중 원본 대조를 통과한 항목만 사용한다. 전투 외에 정보 변경 위험이 있는 개별 배너·이름표는 원본 전체 해시가 다르면 예전 한글을 표시하지 않는다.

조립한 `summary.json`, `bindings.json`, `changes.json`을 확인한다. 설치 시에는 게임 종료 후 `images.json`과 `images/`만 새 로컬 폴더에 두고 `Images.LocalDirectory`를 지정한다. 이전 DLL과 설정, 이미지 폴더는 함께 보관한다.


배포용 v2 선별 절차는 [배포 안내](RELEASE_KO.md)를 따른다.

### 0.9.10의 런타임 예외 처리

버전 조회와 로더 조회를 분리한다. 조회가 실패하면 해당 전투 근거를 해제하고 전투 밖에서 450프레임 이후 다시 확인한다. 키 변경은 새 판정을 시작한다. 같은 키에서 일시적인 파일 접근 오류가 발생하면 `MM_BATTLE_PROOF`에 `retry=True`가 기록되고 1,800프레임 이후 재시도한다. 해시 불일치만으로 같은 파일을 반복해서 읽지 않는다. 원본 근거가 바뀌면 화면에 남은 전투 이미지도 다시 확인하므로 F2 조작 없이 원문 복귀와 재적용이 가능하다.
