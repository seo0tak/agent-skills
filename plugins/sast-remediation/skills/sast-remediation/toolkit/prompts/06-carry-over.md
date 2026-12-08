# 검사 차수 이월 요청문

새 차수의 01 초기 분석 직후 사용합니다. 이전 차수 자료가 없으면
건너뛰고 “이전 차수 비교 불가”로 기록합니다.
처리 범위는 차수별이므로 이전 `processingScope`를 자동 이월하지 않습니다.

```text
이전 차수의 결과를 새 검출 목록과 대조해 주세요.

새 차수의 전체 입력·검출 목록과 건수를 먼저 등록·대조한 뒤
`../docs/PROCESSING_SCOPE.md`에 따라 새 차수 범위를 설정하고 읽습니다.
이전 범위를 새 reportId에 맞춰 복사하지 않습니다.

필요한 자료
- 사용자가 지정한 이전 차수 툴킷 또는 백업의 findings, progress, 개별 결과
- 새 차수의 data/findings.json과 현재 소스
이전 차수 경로가 없으면 AI가 사용자에게 그 경로를 묻습니다.

먼저 툴킷 디렉터리에서 두 차수를 기계적으로 대조합니다(읽기 전용, `--out`은 새 파일만 만듦).
python3 tools/sast_toolkit.py compare --prev <이전 툴킷 경로> --out <새 경로>.csv
출력의 lists는 다음 판단의 입력입니다. 매칭 단계 same-code만 같은 검출이며, needsHumanMatch의
same-code-ambiguous(같은 코드가 여러 건인데 이전 결과가 서로 다름)·same-code-spacing(안쪽 공백이
다름)·same-snippet(검출 줄을 못 찾음)·
same-function·same-file·moved-file은 후보입니다. 변경 종류는 이전 결과의 changeType만 쓰며
기록이 없으면 unrecorded(결과 있음) 또는 untouched(결과 없음)로 나옵니다. 문장에서 추측하지 않습니다.
- carryOverCandidates: 같은 코드로 다시 잡힌 이전 오탐·예외·운영 조치. 아래 이월 판단을 거칩니다.
- changedButRedetected: 고쳤거나(fix·removal) 예방 변경(prevention)했는데 다시 잡힌 항목.
- goneWithoutChange: 소스 변경 없이 사라진 항목(변경 없음·손대지 않음·운영 조치). 조치 효과로 세지 않습니다.
- goneChangeUnrecorded: 사라졌지만 이전 변경 종류가 기록되지 않은 항목. 이전 결과를 확인합니다.
- newNearPreviousChange: 이전에 바꾼 파일·함수에서 새로 잡힌 항목. 이전 조치의 부수 효과인지 봅니다.
- scopeTransitions: 위험도가 바뀌어 처리 범위를 넘나든 같은 검출. 사라짐·신규로 세지 않습니다.

매칭 순서
1. sourceMapping.fingerprint 동일
2. 체커 코드 + 현재 파일 + 현재 함수 동일
3. 체커 코드 + 현재 파일 + 검출 코드 패턴 동일
이전 차수가 01-initialize의 지문 재료 규칙과 다르게 지문을 만들었다면(파일 이름만 쓰거나 줄 번호를 넣은 경우)
1순위가 맞지 않으므로 2·3순위 후보를 현재 소스에서 대조합니다.
매칭은 후보를 찾는 절차입니다. 다중 후보가 있으면 자동으로 하나를 고르지 않습니다.
동일한 지문으로 같은 항목임을 확인했을 때만 stableKey를 유지합니다.
2·3순위의 약한 매칭만으로 서로 다른 지문을 강제로 같은 키로 만들지 않습니다.

이월 판단
- 전체 항목의 매칭 후보와 이전 기록은 보존하되, 현재 소스의 상세 판정·조치·
  재검증은 `query --scope in-scope`로 선택된 새 차수 항목에 수행합니다.
  범위 밖·미확인 항목의 이전 결과를 자동 삭제·강등·완료하지 않습니다.
- 오탐·예외: 이전 workflowStatus=verified, verification.status=passed와
  실제 근거가 있는지 확인합니다. 코드·관련 호출 흐름·정책 범위·외부 규격·설정·
  예외 기한과 reviewTrigger가 현재에도 유효해야 결론을 재사용할 수 있습니다.
  그룹 대표 결론만 보지 않고 각 멤버의 안전 전제, 핵심 호출자·입력 타입·설정과
  잔존 동적 경로를 다시 확인합니다. 안전 조건이 제거되거나 범위가 넓어졌으면
  이전 오탐을 재사용하지 않습니다.
  하나라도 확인하지 못하면 needs-review로 두고 이전 결론은 참고로만 남깁니다.
  새 차수의 verified는 과거 상태를 복사하지 않고, prompts/03의 현재 소스
  스냅샷 → 실제 재검증 → 결과 기록 → seal-verification을 거쳐 부여합니다.
- 코드나 적용 조건이 바뀐 항목: needs-review. 변경 내용과 이전 판단을 기록합니다.
- 이전 fix가 다시 검출된 항목: 미반영 또는 회귀 가능성을 검토합니다.
  needs-review로 두고 이전 수정 내역과 현재 검출을 함께 남깁니다.
- operations: 운영 조치가 현재 유효한지 별도 확인합니다.
  확인 전에는 결론만 참고하고 analyzed 또는 needs-review로 둡니다.
- 매칭되지 않은 새 항목: 신규 검출로 둡니다.
- 이전에만 있는 항목: “이번 차수 미검출” 목록에 기록하고 새 findings에
  추가하지 않습니다. 이전에 소스를 바꾸지 않은 항목(goneWithoutChange)은 따로 표시합니다. 검사 범위·규칙·실행 성공을 확인하지 않은 미검출을
  “수정 완료”나 “검증 완료”로 표현하지 않습니다.

기록과 확인
1. 이전 차수 경로·ID·매칭 규칙·코드와 정책 대조 근거를 reason/evidenceNote에 남깁니다.
   소스로 확인한 기술 사실과 사용자·운영 조직의 정책 승인 또는 위험 수용을
   별도 근거로 기록합니다.
2. 새 차수 결과와 progress를 갱신하되 이전 차수 원본은 바꾸지 않습니다.
3. 툴킷 디렉터리에서 다음을 실행해 정합성과 검증 연결을 확인합니다.
   python3 tools/sast_toolkit.py sync
   python3 tools/sast_toolkit.py validate
   python3 tools/sast_state.py status

보고
- 새 차수 건수, 규칙별 매칭 건수, 다중 후보·미확인 건수
- 새 차수 처리 범위와 대상·범위 밖(`info` 포함)·미확인(`unknown`·누락) 건수
- 결론 재사용 / 현재 재검증 완료 / 재검토 / 회귀 의심 / 신규 건수
- 이번 차수 미검출 ID와 검사 범위 확인 여부
- 다음에 확인할 코드·정책·운영 조건
```
