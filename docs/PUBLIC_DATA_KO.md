# 공개 데이터의 용도와 의존 관계

0.9.11 기준으로 정리했다. 공개 데이터의 크기는 Git 압축 전 파일 크기다. 버전이 달라져도 원문, 승인된 결과, 배포 매니페스트를 구분한다.

| 경로 | 용도와 유지 사유 |
|---|---|
| `translations/ko/` (약 902 MiB) | 기본 CDN과 동봉본의 입력. 파일명·경로·해시가 기존 클라이언트 및 manifest와 연결된다. |
| `translation/ui/source/master.json`, `master-sources.json`, `master-bindings.jsonl` | [분류](../tools/master_selection.py), [배치](../tools/master_workflow.py), [증분 처리](../tools/master_increment.py)의 원문·테이블·위치 근거다. |
| `translation/ui/source/ui.json`, `ui/resources.json`, `ui/bindings.jsonl` | UI 번역 대상 선정, 원문 대조와 위치별 검증에 사용한다. [UI 운영](../translation/ui/README_KO.md)을 참고한다. |
| `translation/ui/source/ui/other-serialized-candidates.jsonl` (약 24.6 MiB) | [원문 수집기](../tools/ui_intake.py)가 분류 밖 후보를 기록한다. 조사 시점에 이 파일명을 직접 읽는 후속 도구는 확인되지 않았다. 배포 payload에 포함하지 않는다. |
| `translation/images/`, `translation/knowledge.jsonl`, `knowledge-layer/` | 승인·제외 결정 및 변경 출처다. 런타임 사전과 용도가 다르다. |

UI 원문 묶음은 약 96.2 MiB다. 일본어 원문과 게임 기반 이미지에는 [별도 권리 범위](LICENSING_KO.md)가 적용된다. 공개 범위를 바꿀 때는 먼저 새 clone에서 실사용 경로와 재생성 가능성을 검증하고, 유지할 근거 자료를 분리한다. 이번 정비에서는 데이터 이동·삭제, LFS 전환, CDN 주소 변경과 이력 재작성을 하지 않는다.

## 갱신할 때

- [변경분 조사](UPDATE_IMPACT_KO.md)에서 바뀐 원본과 실제 사용 범위를 검토한다. 계정 정보, 캐시·원본 번들, 게임 DLL과 작업 중인 번역은 추가하지 않는다.
- [manifest 생성기](../tools/build_manifests.py)의 `--check`와 [배포 절차](RELEASE_KO.md)의 `mod-package --published`로 공개 입력만 사용한 조립을 확인한다. 설치 파일의 정보와 GitHub에 공개하는 자료의 범위를 별도로 검토한다.
