# MonmusuMod 기여 안내

번역을 고치거나 오류를 알리려면 [문제 제보](https://github.com/kekwkekw/monmusu-td-ko/issues/new/choose)에서 가장 가까운 양식을 선택해 주세요. 코드 수정 없이도 참여할 수 있습니다. 보안 관련 문제는 [비공개 제보](SECURITY.md)를 이용하세요.

## 번역과 이미지

- 화면 위치와 F2로 확인한 원문, 현재 번역과 수정 의견을 남겨 주세요. 이미지의 경우 원본이 유지되는지, 다른 그림이 표시되는지 구분해 주세요.
- 계정 정보와 개인 경로를 가려 주세요. 게임 파일, 전체 대사집, 민감한 화면은 공개 이슈에 올리지 마세요.
- 번역 변경은 [작업 절차](docs/OPERATOR_KO.md)에 따라 원문·행 위치·태그·식별자를 보존합니다. 초벌과 검수 담당자, 실제 확인 범위를 구분합니다. [동결 정책](HOLD_POLICY.md)과 승인·제외 기록을 임의로 변경하지 마세요.
- 배포 데이터는 자동 갱신에 사용됩니다. [이미지 재연결](docs/IMAGE_REBIND_KO.md)과 [배포 절차](docs/RELEASE_KO.md)를 따라 승인된 변경과 필요한 manifest를 함께 제출해 주세요.

## 코드와 문서

1. [개발자 안내](docs/DEVELOPER_KO.md)에 따라 작업 브랜치를 만드세요. 한 PR에 한 가지 변경 목적을 담으면 검토하기 좋습니다.
2. 관련 테스트를 실행하고 결과와 확인하지 못한 범위를 PR에 적어 주세요. 기본 오프라인 검사는 저장소 루트에서 실행합니다.

```powershell
python -X utf8 tools/update/cli.py preflight --report reports/preflight.json
python -X utf8 tools/build_manifests.py --check
```

3. 게임 DLL, 로컬 추출물, 초벌·미승인 결과, 계정 설정, 로그, 개인 백업과 설치 ZIP을 커밋하지 마세요.
4. 제출할 권한이 있는 자료만 사용하고 [라이선스 범위](docs/LICENSING_KO.md)를 확인해 주세요. 외부 코드는 출처와 고지를 보존하고 변경 사항과 날짜를 남겨 주세요.

CI는 실제 게임에서의 표시나 의미검수를 대신할 수 없습니다. 설치와 복구 시험에는 별도의 임시 게임 폴더를 사용하세요.
