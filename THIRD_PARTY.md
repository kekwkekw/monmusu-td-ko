# 외부 구성요소와 출처

MonmusuMod 자체 저작물은 [AGPL-3.0-only](LICENSE)를 따른다. [적용 범위](docs/LICENSING_KO.md)와 아래 원본 고지를 함께 확인한다. 설치 ZIP 안에서는 `notices/`와 `payload/THIRD_PARTY/`에 고지와 출처가 있다. 이 문서의 상대 링크는 소스 트리 기준이다.

| 구성요소 | 사용처 | 고지 및 출처 |
|---|---|---|
| [gctrans / GCCanvas](https://github.com/kekwkekw/gctrans) | Novel 운영 흐름, 이식한 지식 처리 모듈, 폰트 글자 목록 | [도입 당시 파일 식별값](docs/upstream-reference.json) · [적용 범위](docs/UPSTREAM_KO.md) |
| GCMod, Jitsu | 이미지 교체·캐시 구현 참고 | [MIT 원문](plugin/THIRD_PARTY/GCMod-upstream-LICENSE) · [참고 범위](plugin/THIRD_PARTY/README.md) |
| BepInEx Unity IL2CPP x64 | 통합 설치기의 원본 로더 | [LGPL-2.1](plugin/Setup/licenses/BepInEx-LICENSE.txt) |
| Il2CppInterop | Unity IL2CPP 연동 | [LGPL-3.0](plugin/Setup/licenses/Il2CppInterop-LICENSE.txt) |
| UnityDoorstop | 로더 기동 | [LGPL-2.1](plugin/Setup/licenses/UnityDoorstop-LICENSE.txt) |
| HarmonyX, Cpp2IL, Mono.Cecil, MonoMod, AssetRipper, AsmResolver, Iced, Disarm, SemanticVersioning, Dobby, Capstone, .NET 등 | 로더 및 런타임 의존성 | [라이선스·특허·외부 고지 모음](plugin/Setup/licenses/) |
| [Resource Han Rounded](https://github.com/CyanoHao/Resource-Han-Rounded) KR Medium·Bold | 본문, UI 및 설정 | [Cyano Hao 및 Adobe, OFL 1.1](plugin/THIRD_PARTY/RHR-OFL.txt) |
| [메이플스토리 Bold](https://maplestory.nexon.com/Media/Font) | 장식 UI | [넥슨코리아 서체 사용 조건](plugin/THIRD_PARTY/Maple-notice.txt) |

## 배포본에서 확인하는 방법

- [로더 배포 안내](plugin/Setup/NOTICE.txt)와 [원본 URL 및 SHA-256](plugin/Setup/loader.json)에 배포 버전을 고정한다. ZIP의 `notices/`에는 BepInEx, Il2CppInterop, UnityDoorstop 소스 ZIP 세 개와 `licenses/`가 들어간다.
- 폰트는 Unity 동적 Font 및 TMP 정적 아틀라스로 사용한다. [제작 절차](plugin/Fonts/README_KO.md)와 [번들 해시](plugin/Fonts/bundles.json)를 공개한다. 원본 폰트의 이용 조건은 독립적으로 유지한다.
- 게임 원작과 화면 캡처에 대한 권리는 각 권리자에게 있다. 게임 및 Unity 어셈블리는 설치된 환경에서 참조한다. 추출기 연구에 참고한 외부 프로젝트는 [출처 기록](docs/UPSTREAM_KO.md)에 구분했다.
