# MonmusuMod 배포 후보 만들기

## 저장소 기준

빌드 입력은 저장소의 translations/ko, translation/images, plugin/Fonts와 plugin/THIRD_PARTY다. 작업자의 translation/state나 원본 게임 자료는 텍스트·이미지 내보내기에 필요하지 않다. 실제 DLL을 컴파일할 때만 게임과 BepInEx IL2CPP interop이 필요하다. 원본 게임 DLL은 묶지 않는다.

```powershell
python -X utf8 tools/update/cli.py preflight --report reports/preflight.json
python -X utf8 tools/build_manifests.py --check
python -X utf8 tools/release_package.py
python -X utf8 tools/update/cli.py mod-package --published --out dist/check/data
pwsh -File plugin/Build.ps1 -Published -GameDir (Join-Path $HOME 'mnms_td_r18')
```

--published는 로컬에 체크아웃한 배포 파일과 manifest의 일치 여부를 확인한다. 생략하면 원본과 작업 상태가 있는 작업자용 경로로 간다. Build.ps1은 새 폴더에서 빌드하고 ZIP 내부 파일을 다시 읽어 대조한 뒤 dist/MonmusuMod 및 버전별 ZIP으로 교체한다. 이전 결과는 dist/.previous-*에 남긴다. BUILD.json의 SHA-256은 파일 일치 확인용이다.

## 이미지 갱신

translation/images/reviews.json의 규칙 ID, 원래 검수 ID, 검수 근거, 규칙 전체 해시와 PNG 해시가 일치하는 항목만 담는다. 새 검수 결과는 근거를 확인한 후 목록에 명시적으로 반영한다. 로컬 검수 상태는 그대로 보존한다. exclusions.json은 사용자가 제외한 해당 판의 01·06·17번 원본 세 장에만 적용한다. 이름, 등장인물, 다른 일러스트로 확대하지 않는다.

```powershell
python -X utf8 tools/image_release.py --catalog $reviewedDirectory
python -X utf8 tools/build_manifests.py
```

위 두 명령은 검수된 변경을 저장소에 준비할 때만 사용한다. 일반 빌드에서는 실행하지 않는다. PNG는 translations/ko/images/ 아래 SHA-256별로 하나씩 보관하고 manifest가 참조하는 파일만 패키지로 내보낸다. v1 텍스트 필드는 유지한다. artwork_v2에는 images.json과 PNG별 해시를 둔다. 구버전은 확장 필드를 건너뛴다. 새 클라이언트는 이전 캐시와 별도 경로를 쓰며 현재 선택본에 v2가 있으면 이를 누락한 원격 판으로 교체하지 않는다. 시작할 때는 이미지 목록을 읽고 PNG는 실제 요청 시 판별하고 검증한다.

## 폰트와 설치

plugin/Fonts/Runtime의 네 번들 및 두 메트릭과 THIRD_PARTY의 고지를 ZIP에 포함한다. 문자 집합이 달라지면 [빌드 안내](../plugin/Fonts/README_KO.md)에 따라 두 TMP 아틀라스를 확인한 뒤 bundles.json, corpus.sha256, 메트릭을 함께 갱신한다. 번들과 DLL은 ZIP으로 교체하고 텍스트와 이미지는 실행 중 선택한 manifest를 따른다.

[설치와 복원](../plugin/README_KO.md)을 따른다. 게시 전에는 동봉본으로 기동해 F2 전환을 확인한다. 공개 후에는 커밋 고정, 다음 실행에서 새 판 선택, 변경된 PNG만 지연 취득하는 동작을 따로 확인한다. 빌드와 CI는 PR, 태그, 릴리스 또는 CDN 갱신을 실행하지 않는다.
