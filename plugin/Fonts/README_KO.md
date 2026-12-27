# UI 폰트 빌드

일반 TMP UI는 Resource Han Rounded KR Bold, 원본 폰트명에 `Kurokane`가 포함된 TMP UI는 메이플스토리 Bold를 우선 fallback으로 사용한다. 원본 일본어·숫자 글꼴과 재질은 유지한다. `NovelBodyBundle`의 Unity Font는 이 TMP 경로와 별개다.

`Editor/UiFontBuilder.cs`는 Unity 2021.3.45f2와 TMP 3.0.6 프로젝트에서 실행한다. 프로젝트에는 TMP Essential Resources의 셰이더·리소스가 있어야 한다. RHR Bold, 메이플스토리 Bold, RHR Medium 원본을 차례로 `Assets/Fonts/RHR.ttf`, `Assets/Fonts/Maple.ttf`, `Assets/Fonts/Medium.ttf`에 넣고 빌더를 `Assets/Editor/`로 복사한다. 원본 파일은 수정하지 않는다.

1. workspace에서 `python tools/ui_font_corpus.py --out <UnityProject>/corpus.txt`를 실행한다. GCCanvas의 2,854자 목록(`hangul-2854.txt`)에 현행 승인 UI·Master·Names의 한글과 인쇄용 ASCII를 합친다.
2. Unity의 `-batchmode -nographics -quit -projectPath <UnityProject> -executeMethod UiFontBuilder.Build -logFile <log>`를 실행한다. PowerShell에서 `Start-Process`를 사용할 때는 `-WindowStyle Hidden -Wait`로 완료를 기다린다.
3. 프로젝트 옆 `bundles/`에 `rhr-bold-ui.bundle`, `maple-bold-ui.bundle`이 생성된다. 60px/8px padding/4096² 단일 정적 아틀라스이며, 글자 누락 또는 다중 아틀라스 발생 시 빌드가 실패한다.
   본문과 백로그용 동적 Unity Font인 `rhr-medium-novel.bundle`도 동시에 생성한다.
4. 두 TMP 번들에 `python tools/font_bundle_metadata.py <bundle> <bundle>.metrics.json`을 실행한다. 게임의 TMP 직렬화 차이로 누락되는 point size를 번들 해시에 연결해 복원한다.
5. 로컬 설치에는 번들·sidecar와 원본 저작권/이용 조건을 함께 보관한다. 설정은 `TmpBundle = fonts/rhr-bold-ui.bundle`, `DecorativeTmpBundle = fonts/maple-bold-ui.bundle`이다. 본문은 `NovelBodyBundle = fonts/rhr-medium-novel.bundle`로 지정한다. 기존 설정창에 별도 굵은 글꼴을 유지하려면 `MenuBundle = fonts/rhr-bold-novel.bundle`을 사용한다. 경로는 실제 설치 디렉터리에 맞춘다. 빌드는 게임 설치나 공개 배포를 자동 실행하지 않는다.

2026-11-16 빌드 작업 및 공식 배포본 출처 자료는 로컬 `work/ui-display-fix-20261116/`, `work/font-study-20261101/`, `work/font-ab-20261102/downloads/`에 있다. RHR TTF SHA-256은 `796587d75f77924294637ca3c2e0a79a5b257a1f753f99a24aa046f87daa62eb`, Maple TTF는 `d57eaff48a793ff872a0f33bba2943d058d07c81ed64c68054858a287b85811a`다.

이번 정적 아틀라스는 2,949자(현대 한글 2,803자, 호환 자모 51자, ASCII 95자)를 포함한다. 원본 TTF의 한글 11,172자 지원과 구분한다. 번역에 새 글자가 추가되면 corpus를 다시 만들고 아틀라스의 포함 여부를 확인한다. 글꼴의 무단 개조나 게임 원본 폰트의 재배포를 하지 않는다.

## 설정창용 동적 RHR Bold 만들기

설치본의 네 번째 폰트인 `rhr-bold-novel.bundle`은 설정창의 `MenuBundle`이다. 이름에 novel이 남아 있지만 본문은 Medium을 사용한다. 초기 생성에 사용한 [NovelFontBuilder](Editor/NovelFontBuilder.cs)를 별도 Unity 2021.3.45f2 프로젝트에 넣는다.

1. [RHR KR 0.990](https://github.com/CyanoHao/Resource-Han-Rounded/releases/tag/v0.990)의 Bold TTF를 `Assets/Fonts/ResourceHanRoundedKR-Bold.ttf`로 둔다. 사용한 입력의 SHA-256은 `796587d75f77924294637ca3c2e0a79a5b257a1f753f99a24aa046f87daa62eb`이다.
2. `Assets/Editor/NovelFontBuilder.cs`를 배치하고 Unity에서 `-batchmode -nographics -quit -projectPath <UnityProject> -executeMethod NovelFontBuilder.Build -logFile <log>`로 실행한다. 다른 빌드와 출력 폴더를 분리한다.
3. 프로젝트 옆 `bundles/rhr-bold-novel.bundle`이 생성된다. 동적 Font라서 TMP 지표 파일은 필요하지 않다. [승인된 번들 해시](bundles.json)와 비교한다. 재빌드 결과가 다르면 별도 실기 검수 후 교체한다.

원본 TTF는 프로젝트에 커밋하지 않는다. 넥슨 서체는 원본 파일을 편집하지 않고 [UiFontBuilder](Editor/UiFontBuilder.cs)에서 정적 TMP 아틀라스를 만들고 원본 참조를 해제한다. [사용 조건](../THIRD_PARTY/Maple-notice.txt)을 동봉한다. 정적 아틀라스 배포에 관한 별도의 권리자 확인은 확보되지 않았다. 이용 형태를 변경할 때에는 원 배포처 조건을 다시 확인한다.
