# 툴킷 명령

툴킷 디렉터리에서 실행합니다. Python 표준 라이브러리만 사용하며,
프로젝트가 다른 위치에 있으면 각 명령의 `--project-root <경로>`를 지정합니다.
세부 인수는 `--help`로 확인하세요.

## 입력·생성·검사·조회

| 명령 | 역할 |
|---|---|
| `python3 tools/sast_toolkit.py preflight` | 소스·선택 입력 세트·파일 형식과 해시 점검 |
| `python3 tools/sast_toolkit.py gate` | 의미 대조 승인과 현재 입력을 확인 |
| `python3 tools/sast_toolkit.py init` | READY 이후 없는 프로젝트 기록을 초기화 |
| `python3 tools/sast_toolkit.py scope` | 이번 차수 처리 범위와 분리 집계를 읽기 전용 확인 |
| `python3 tools/sast_toolkit.py scope --min-risk high --set-by user --reason "..."` | READY 입력에 사용자 승인 범위를 기록하고 sync |
| `python3 tools/sast_toolkit.py sync` | JSON에서 JS 미러·index·문서 생성 |
| `python3 tools/sast_toolkit.py validate` | 산출물과 스키마·미러·상태 정합성 검사 |
| `python3 tools/sast_toolkit.py validate --strict` | 입력·초기화 누락도 오류로 보는 제출 전 검사 |
| `python3 tools/sast_toolkit.py query --summary` | 도구가 findings·progress를 읽어 집계 |
| `python3 tools/sast_toolkit.py query --group WG-003` | 그룹의 모든 진행상태 조회 |
| `python3 tools/sast_toolkit.py query --scope in-scope --group WG-003` | 그룹에서 상세 실행할 선택 항목만 조회 |
| `python3 tools/sast_toolkit.py query --scope out-of-scope` | 범위 밖(`info` 포함) 항목 조회 |
| `python3 tools/sast_toolkit.py query --scope unknown` | 위험도 미확인·누락 항목 조회 |
| `python3 tools/sast_toolkit.py query --ids A,B --fields id,location,progress` | 필요한 ID·필드만 조회 |
| `python3 tools/sast_toolkit.py compare --prev <이전 툴킷>` | 이전 차수 findings와 현재 findings를 대조해 요약 JSON 출력 |
| `python3 tools/sast_toolkit.py compare --prev <이전 툴킷> --out <새 파일>.csv` | 대조표 행을 새 CSV(`.json`이면 전체 결과)로 저장. 있는 파일은 덮어쓰지 않음 |

query의 표준 출력은 JSON입니다. 오류·경고를 JSON에 섞지 않습니다.
`ERROR`는 해결할 오류, `WARN`은 원인과 제한을 확인할 경고입니다.
성공 종료 코드는 0이며, 오류는 0이 아닌 값입니다.
검사 성공은 실제 테스트 실행이나 제출 승인이 아닙니다.
일반 query와 `--scope all`은 전체 조회가 기본입니다. 범위가 미설정·손상됐으면
`--scope in-scope`는 실패하며 전체 조회를 실행 범위로 사용하지 않습니다.
정본과 실행 경계는 `../docs/PROCESSING_SCOPE.md`를 참고하세요.

compare는 읽기 전용이며 `--out`은 완성한 파일을 새 이름에만 연결합니다(동시에 같은 이름을 써도 덮어쓰지
않음). 매칭은 두 차수 전체 목록으로 하고, 처리 범위(`minRisk`, `--min-risk`로 변경)는 보고에만 적용합니다.
위험도만 바뀌어 범위를 넘나든 검출은 사라짐·신규가 아니라 `scopeTransitions`(left-scope·entered-scope)로
나옵니다. 범위 밖·위험도 미확인 항목끼리의 쌍과 그 사라짐·신규는 보고하지 않으므로 `query --scope unknown`으로
따로 봅니다. 매칭은 체커+파일+검출 줄(same-code) → 체커+파일+함수
(same-function) → 체커+파일(same-file) → 체커+파일 이름+검출 줄(moved-file) 순이며 same-code만
같은 검출입니다. 파일은 `sourceMapping.currentFile`(없으면 보고서 경로, `\`→`/`), 검출 줄은 보고서
검출 코드에서 검출 줄 번호의 줄을 공백 없이 씁니다. 같은 코드는 함수까지 같은 쌍을 먼저 짝짓고, 같은 키가
여러 건이면 순번 순으로 하나씩 짝짓습니다. 그 묶음의 이전 결과(결론·변경 종류)가 서로 다르면 어느 결과를
이어받을지 정할 수 없어 `same-code-ambiguous`, 검출 줄을 찾지 못해 조각 전체로 맞췄으면 `same-snippet`,
앞뒤 공백 말고 안쪽 공백이 다르면(문자열·정규식 안의 공백 차이 포함) `same-code-spacing`이며 모두 후보입니다.
빈 함수 이름은 같은 함수의 근거로 쓰지 않습니다.

## 중단 지점과 소스 검증 연결

다음 명령의 `<ID>`, `<파일>`, 메모를 실제 값으로 바꿉니다.
경로는 현재 프로젝트 루트 기준이며 툴킷 밖의 해당 소스 파일을 가리킵니다.
관련 파일이 여럿이면 `--path`를 반복합니다.

```text
python3 tools/sast_state.py checkpoint --id <ID> --phase before-edit \
  --path <파일> --note "<현재 판단>" --next-action "<다음 작업>"
python3 tools/sast_state.py checkpoint --id <ID> --phase after-edit \
  --path <파일> --note "<수정 후 판단>" --next-action "<검증 계획>"
python3 tools/sast_state.py snapshot --id <ID> --path <파일>
```

스냅샷 다음에 검증을 실제로 실행합니다. 결과에 방법·성공 여부·출력과 실제
verifiedAt을 남긴 뒤 아래 명령으로 근거를 연결합니다.

```text
python3 tools/sast_state.py seal-verification --id <ID>
python3 tools/sast_state.py status
```

연결 명령은 테스트를 실행하거나 verified로 승격하지 않습니다.
상태 의미와 검증 범위의 한계는 `docs/HOW_IT_WORKS.md`를 참고하세요.

## 진행상태 복구

```text
python3 tools/sast_state.py recover-progress
python3 tools/sast_state.py recover-progress --backup <백업파일>
```

위 명령은 미리보기입니다. 내용을 확인한 뒤 같은 명령에 `--apply`를
붙여야 반영합니다. 출처가 다른 백업·모호한 충돌·잘못된 데이터는 먼저 해결합니다.
복구 전 원본과 백업을 보존하며, 상세 브라우저 초안을 정본 결과로 만들지 않습니다.
전체 절차는 `prompts/07-resume.md`를 따릅니다.

sast_state.py의 stdout은 JSON이며 정상 명령은 0, 거부·입력 오류는 2입니다.
status의 `ok`와 후보·오류 목록도 함께 확인하세요. 종료 코드만으로 완료를 판단하지 않습니다.
`resumeCandidates`는 전체, `inScopeResumeCandidates`는 선택 범위 후보입니다.
`status.processingScope.selectedComplete`는 workflowStatus 기반이고,
`status.selectedReadyForCompletion`은 status 출력의 최상위에서 정본 일치·
fresh·미완료 체크포인트 없음까지 본 준비 조건입니다. 어느 값도 제출 승인을
뜻하지 않습니다.

## 작업 이력·오류·중단 확인

```text
python3 tools/sast_activity.py status
python3 tools/sast_activity.py query --id <ID>
python3 tools/sast_activity.py reconcile
python3 tools/sast_activity.py start --action remediation --id <ID> \
  --actor agent --summary "승인된 수정 시작"
python3 tools/sast_activity.py finish --attempt-id <반환된 attemptId> \
  --outcome succeeded --summary "수정 적용과 결과 기록; 검증은 별도"
```

status/query는 읽기 전용입니다. 종료 기록이 없는 시도는 실제 작업과 파일을
대조하며 원인·정확한 중단 시각을 추측하지 않습니다. 외부 검증도 별도 시도로
시작하고 실제 실패·차단·사용자 중단을 기록합니다. 재시도는 같은 operationId에
새 attemptId를 사용합니다. 전체 예제와 보존·민감정보·저장 실패 규칙은
`docs/ACTIVITY_LOG.md`를 따릅니다.

## 저장과 회귀 검사

공용 정본은 지정한 한 작성자가 갱신합니다. 도구의 협조 잠금은
이를 따르지 않는 에디터·외부 프로세스의 동시 쓰기를 막지 않습니다.
JSON 정본을 확인한 뒤 sync → validate 순서로 실행합니다.

```text
python3 -B -m unittest tools.test_toolkit tools.test_sast_state tools.test_usage_renderer tools.test_activity
node --test tools/test_dashboard.cjs tools/test_activity_dashboard.cjs
```

테스트는 임시 작업공간을 사용합니다. 배포용 빈 툴킷 자체에서
preflight나 init을 실행해 프로젝트 기록을 만들지 마세요.
