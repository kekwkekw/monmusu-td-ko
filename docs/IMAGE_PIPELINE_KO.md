# 이미지 선별과 치환

> 아래에는 초기 10종의 시험 기록이 포함되어 있습니다. 현재 [원본 재연결](IMAGE_REBIND_KO.md) 및 [배포 절차](RELEASE_KO.md)를 함께 참고하세요.

이미지는 Novel 행과 별도로 관리한다. 원본 텍스트·이미지·출처를 보존하고, 문자 후보 선별, 문구 검수, 그래픽 제작, 실기 확인을 서로 다른 상태로 기록한다. 현재 원본 범위는 2026-10-28 보존 스냅샷이다. OCR 결과는 의미 검수나 글자 유무의 확정 판정이 아니다.

현재 첫 10개 선택본은 **2026-11-03 정본 비율 보존 후보**다. `work/images/first10/canonical-handoff-20261103/candidate/png/`를 로컬 `images-canonical-20261103`으로 설치했고, 두 창 크기에서 홈·도감·정렬 팝업·상점 왕복과 10개 교체를 확인했다. 아래 v1 및 chat-option1 제작 설명은 역사 기록이다. 새 제작 기준과 최신 실기는 `handover/IMAGES_CANONICAL_20261103.md`, 개별 해시와 상태는 `work/images/first10/canonical-runtime-20261103/result.json`을 따른다. 정본 전체 도안의 동일 X/Y 배율을 유지하며, 구 일본어 알파 동일성 조건이나 강제 글자 폭 맞춤을 다시 적용하지 않는다.

## 전체 이미지 선별

사용자가 개별적으로 번역에서 제외한 원본은 로컬 `translation/state/image-exclusions.json`에서 관리한다. `image_report.py`는 크기와 RGBA 픽셀이 일치하는 원본을 `excluded/user/`로 분리하고, `update-impact`는 신규 후보 집계에서 분리해 `excluded_user`에 기록한다. 수동 선별에서도 동일한 원본만 제외한다. 원본과 그 시안은 미완료 목록, 번역 판단의 선례, 디자인 참고 자료에서 제외한다. 이름·문구·등장인물·구도에 따른 일반 규칙을 만들지 않는다. 원본 기록과 OCR 결과는 보존한다.

2026-11-02 실행 결과: 2026-10-28 스냅샷의 원본 이미지 관련 객체 143,542건과 Cubemap에서 파생한 면 102건을 연결했다. 중복을 합친 비트맵 27,907개 전부를 검사했으며 복원/OCR 실행 오류와 검사 대기는 0건이다.

| 분류 | 서로 다른 비트맵 |
| --- | ---: |
| OCR 문자 후보 | 12,682 |
| 이름·경로 기반 재검토 후보 | 1,806 |
| OCR 미검출 재검토 | 13,374 |
| 폰트 글리프 아틀라스 | 23 |
| 완전 투명·단색 이미지 | 22 |

별도로 0픽셀 엔진 placeholder 44건, SpriteAtlas 메타데이터 35건, Cubemap 부모 17건, 실행 중 생성되는 RenderTexture 1건을 사유와 함께 보존했다. 문자 후보 14,488개는 번역 필요 여부를 사람이 모두 확정한 숫자가 아니다. 첫 제작 대상 10개는 원문을 육안 확인했으며 모두 OCR 후보에도 포함됐다.

최종 검색 화면은 `work/images/20261028/gallery.html`, 집계는 `summary.json`, 설정·모델 해시는 `analysis-settings.json`에 있다. `work/images/partition-audit.json`에서 전 비트맵의 단일 분류 소속과 원본 동일성, 첫 10개 포함 여부를 확인했다.

추가 의존성은 `tools/requirements-images.lock.txt`에 기록한다. OCR 모델은 RapidOCR가 제공하는 PP-OCRv5 문자 검출 mobile / 문자 인식 server의 중·영·일 대응 조합이다. 모델 파일과 SHA-256, 실행 설정은 로컬 작업 폴더에 보존한다. 별도 번역 API를 호출하지 않는다.

```powershell
python tools/image_intake.py inventory --snapshot extractor/output --out work/images/20261028
python tools/image_intake.py decode --out work/images/20261028
python tools/image_screen.py --out work/images/20261028 --models work/images/models
python tools/image_report.py --out work/images/20261028
```

이미지 의존성을 설치한 Python 환경에서 실행한다. 현재 workspace의 전용 환경은 `work/image-tools-venv/Scripts/python.exe`다. GPU용 실행 환경은 CUDA 12.8/cuDNN 9이며 CPU에서는 `image_screen.py --cpu`를 사용한다. 모델이 없으면 최초 실행에서 공개 모델을 내려받으므로 오프라인 실행 전에 모델을 준비한다.

`catalog.sqlite`는 원본 객체와 좌표, 출처, 복원 성공/실패, 픽셀 해시를 저장한다. `screen.sqlite`는 중복 제거한 픽셀별 OCR 결과를 저장한다. 재실행은 완료 항목을 이어 쓰며 실패 항목을 별도로 보존한다. 새로운 스냅샷은 다른 `--out`에 생성하여 이전 판정을 유지한다.

메모리 사용량이 큰 아틀라스를 연속 처리할 때 OCR 세션을 1,000개마다 교체한다. 이미 저장된 판정은 유지한다. 최종 이름 단서는 모든 출처에서 다시 계산하며, 일반 폴더명 `Texture`를 글자용 `Text` 이름으로 오인하지 않는다. `image_report.py --preview`는 분류 폴더를 만들지 않고 처리 중인 임시 검색 화면만 생성한다.

- `pixels/`: 크기와 RGBA 픽셀 해시로 관리하는 원본 이미지. 수정 금지.
- `selected/ocr/`: OCR에서 문자를 검출한 후보.
- `selected/visual/`: 에셋 이름상 글자가 예상되나 OCR이 읽지 못한 후보.
- `review/no-text-detected/`: OCR 미검출 자료. 글자가 없다고 검수 완료한 자료가 아니다.
- `review/decode-errors/`, `review/screen-errors/`: 기술적 실패와 재처리 사유.
- `excluded/font-atlas/`, `excluded/empty/`, `excluded/empty-textures/`, `excluded/atlas-metadata/`: 원문 치환 또는 렌더링을 위한 구조 자료 등. 삭제하지 않는다.
- `excluded/cubemap-metadata/`: Cubemap의 부모 기록. 저장된 여섯 면은 각각 복원하여 일반 비트맵과 함께 검사한다.
- `excluded/render-targets/`: 실행 중 렌더링용 descriptor. 저장된 이미지 픽셀이 없는 이유를 기록한다.
- `gallery.html`, `summary.json`: 검색·출처 필터가 있는 로컬 검토 화면과 집계.

분류 폴더의 PNG는 `pixels/`와 같은 원본을 가리키는 hard link다. 편집 결과는 새 파일에 작성해야 한다. 전체 출처는 객체별 `record_path`에서 찾을 수 있으며 요약에는 container 경로 일부만 표시한다. 동일 픽셀의 번역을 공유해도 모든 객체·버전 연결은 유지한다.

Sprite의 선별용 이미지는 atlas에서 잘라 회전·별도 알파를 적용한 경계 영역이다. 복잡한 폴리곤 마스크는 적용하지 않아 인접 그림까지 후보에 포함될 수 있다. 제작용 이미지는 원래 canvas, trim offset, pivot, border, pixels-per-unit을 확인해야 한다. 첫 14개 표본은 UnityPy의 원본 Sprite/Texture export와 크기 및 RGBA가 모두 일치했다.

## 첫 제작 묶음

하단 메뉴 7개와 `Common_FontImageReceived`, `Shop_ImageSpeechbubble1`, `Unitlist_BtnSortOff`가 대상이다. 로컬 초벌과 출처 연결은 `work/images/first10/draft.json`에 있다. 글자 전용 하단 메뉴에는 메이플스토리 Bold, 공통 안내 이미지에는 RHR Bold 역할을 적용한다. 최종 그래픽과 실기 확인 상태는 해당 작업 폴더의 기록으로 확인한다.

2026-11-02 사용자가 코드 조판 방식을 승인하여 10개 PNG를 `work/images/first10/v1/png/`에 제작했다. 생성 명령은 아래와 같다. 원본 trim 영역을 원래 canvas에 복원하고 실제 폰트로 4배 조판한다. 안내 이미지의 일본어 영역만 복원하며 편집 범위 밖 RGBA가 달라지면 실패한다. 게임 설치나 공개 catalog 편입은 수행하지 않는다.

```powershell
work/image-tools-venv/Scripts/python.exe tools/render_ui_images.py
```

`receipt.json`은 생성 당시의 출처·폰트·출력 해시와 편집 범위, `review.json`은 출력 해시에 연결된 별도 로컬 그래픽 확인이다. 재생성 후에는 review의 receipt/output 해시를 대조해야 하며 이전 판정을 자동 승계하지 않는다. 원본 대비표는 `comparison.png`, 축소본은 `comparison-preview.png`다. 사용자 요청에 따라 새 PNG의 설치·실기 확인은 이후로 미뤘다.

이후 같은 날 사용자가 ChatGPT에서 검수한 새 디자인 ZIP을 제공하고 적용·실기를 요청했다. 현재 선택본은 `work/images/first10/chat-option1/adapted/png/`의 10개다. `tools/adapt_ui_design_refs.py`는 시안의 글자 형태/효과를 분리·정리하여 원래 canvas에 조판하고, 안내 이미지의 배경과 테두리는 원본을 기준으로 복원한다. 생성형 시안의 폰트가 Maple/RHR 원본 파일과 동일하다고 주장하지 않는다. 기존 게임 텍스트 서체 설정은 변경하지 않았다.

10개 모두 MonmusuMod 0.3.0에서 `MM_IMAGE_APPLIED`와 실제 화면을 확인했다. 홈·도감·정렬 팝업 개폐·상점 왕복을 점검했고 최종 로그의 이미지 실패/미매칭은 0건이다. 게임 1.0.62 업데이트로 바뀐 내장 `Common-f2faa126`을 직접 추출해 대조했고, 도감에 사용된 다운로드 `Common-81391c17`은 실기 식별값과 화면 경로를 연결했다. 다운로드 atlas의 독립 픽셀 추출과 전 게임 화면 검증은 이번 결과에 포함하지 않는다. 근거: `work/images/first10/chat-option1/runtime/result.json`. 공개 catalog 편입·GitHub 게시는 아직 하지 않았다.

현재 배포 후보는 `monmusu-images-v2`를 사용한다. [배포 절차](RELEASE_KO.md)에 따라 검수 근거와 PNG를 확인하고 runtime manifest의 artwork_v2에 목록과 파일 해시를 포함한다. 초기 10개 작업 기록은 당시 시안과 실기 표본에 해당한다.

## GCMod에서 적용한 부분과 차이

사용자의 `D:/GC_WORK/gctrans-crawler/source/GCMod.Candidate/`에 있는 ImagePatch, ImageCatalog, ImageCache를 참고했다. 원본 AssetBundle/공유 Texture를 수정하지 않고 Image의 sprite/overrideSprite 또는 RawImage의 texture 참조를 바꾸는 방식, PNG 검증, 재사용 cache, override가 없을 때 새 override를 만들지 않는 처리를 적용했다. 관련 MIT 고지는 `plugin/THIRD_PARTY/`에 보존했다.

몬타디에서는 이름·크기 외에 실제 UI 경로와 원본 texture 이름/크기를 함께 비교한다. 중복되는 selector가 둘 이상이면 임의로 하나를 선택하지 않는다. catalog 수량에 GCMod의 256개 제한을 가져오지 않았다. 원본 객체 ID는 제작 출처이며 런타임에서 직접 얻는 ID로 오인하지 않는다. 향후 같은 화면·같은 텍스처 식별값을 공유하는 동적 배너는 로드 경로/픽셀 식별을 추가해야 한다.

기존 PackageCache가 descriptor와 PNG를 모두 받은 뒤 완성된 버전만 선택한다. Unity Texture/Sprite 생성은 Unity UI callback에서 필요한 항목에 한해 수행한다. RawImage의 부분 UV와 SpriteRenderer/Spine/커스텀 material은 이 첫 UI 교체 구현의 적용 범위 밖이다. 해당 사용처는 별도 구현·검증한다. XUnity는 계속 비활성으로 유지한다.

이미지 목록은 기동 시 읽고 개별 PNG는 필요한 시점에 검증한다. 수정한 원본과 한글 PNG의 구분 및 장면별 원본 판별은 [이미지 갱신 안내](IMAGE_REBIND_KO.md)를 따른다.

`[Images] LocalDirectory`는 명시적으로 설치한 로컬 테스트 catalog를 선택하는 선택 설정이다. 빈 값은 CDN 패키지의 이미지 목록을 사용한다. 테스트 폴더를 선택해도 시나리오/UI 문자열의 CDN 설정을 바꾸지 않는다. 로그 `MM_IMAGES_LOCAL_PREVIEW` / `MM_IMAGES_READY` / `MM_IMAGE_APPLIED`로 어느 데이터를 사용했는지 확인한다. 원본 selector가 맞지 않으면 `MM_IMAGE_UNMATCHED`를 기록하고 원본을 유지한다.

## 검증 범위

새 이미지 검사는 같은 이름의 다른 화면·새 atlas를 잘못 치환하지 않는지, PNG 변경/크기 불일치/미검수 자료를 거부하는지, 이미지 다운로드 중단 시 기존 완성 캐시가 유지되는지를 다룬다. 실제 화면에서 메뉴 상태 전환과 크기/알파/위치를 확인한 결과는 별도 실기 기록에 남긴다. 코드 빌드나 OCR 통과를 실기 확인으로 표시하지 않는다.

2026-11-02 기본 실행 점검에서는 0.3.0의 18개 후크(이미지 5개 포함)가 로드됐고 홈→도감→ID 11 에테지아 진입을 확인했다. 이때 이미지 catalog는 0건이므로 PNG 로딩·Sprite 교체 경로를 검증한 결과는 아니다. 근거 로그와 원본 화면은 `work/images/runtime/baseline-result.json` 및 같은 폴더에 보관한다. 게임은 점검 후 종료했다.
