# SAST 조치 실행 요청문

초기 분석 확인과 조치 범위 승인을 받은 뒤 사용합니다. 아래 요청문은
현재 작업 그룹만 처리합니다. 연속 실행은 사용자가 지정한 범위에 한합니다.

```text
초기 분석과 확정된 프로젝트 정책에 따라 다음 SAST 작업 그룹을 처리해 주세요.

시작 조건과 실행 범위
- 툴킷 디렉터리에서 python3 tools/sast_toolkit.py gate를 실행합니다.
  READY가 아니면 차단 사유를 보고하고 운영 소스를 수정하지 않습니다.
- python3 tools/sast_state.py status로 미완료 체크포인트와 검증 이후
  소스·근거의 변경 여부(검증 신선도)를 확인합니다. 손상이나 중간 수정이
  있으면 prompts/07 절차부터 수행합니다.
- 기존 승인 범위가 현재 작업에도 유효한지 확인합니다. 사용자 요청이나
  확인 가능한 승인 근거를 사용하며, 파일의 상태 이름만으로 권한을 추정하지 않습니다.
- `python3 tools/sast_toolkit.py scope`로 이번 차수 처리 범위를 확인합니다.
  미설정·손상·다른 차수 범위이면 상세 작업을 시작하지 않고 범위를 설정하거나
  바로잡도록 요청합니다. 범위가 없다고 전체로 확대하지 않습니다. 정본과 분류
  계약은 `../docs/PROCESSING_SCOPE.md`를 따릅니다.
- "연속으로", "N개 그룹", "끝까지" 요청이면 그 범위 내에서 그룹 사이에
  재승인을 묻지 않습니다. 범위 밖 변경, 정책 결정, 공통 컴포넌트·외부 규격
  영향, 해결되지 않는 검증 오류, 안전한 저장 불가, 사용자 중단 요청에서는
  멈춥니다. 정책 질문은 해당 항목을 보류하고 독립적인 항목을 계속할 수 있습니다.
  보류된 질문이 5개 모이거나 범위를 완료하면 중복 질문을 합쳐 하나씩 제시합니다.
- `docs/ACTIVITY_LOG.md`를 읽고 `python3 tools/sast_activity.py status`로
  종료 확인이 없는 시도를 대조합니다. 이전 실패와 메모는 누적 기록으로 보존합니다.
  미종료가 실행 중인지 중단인지 확인하지 않고 성공·실패로 닫지 않습니다.

담당 분리
- 작업을 총괄하는 AI를 이하 "총괄 AI"라고 합니다.
- 병렬 그룹은 소스·공통 유틸리티·호출 관계·테스트가 겹치지 않아야 합니다.
- 공용 data/와 sync/validate는 지정된 한 작성자가 담당합니다. 도구의 잠금은
  도구를 사용하는 작성자끼리만 유효합니다. 에디터나 외부 프로세스까지 잠그지 않습니다.
- 등록된 sast-bulk-worker는 기계적 집계·대표 가이드를 참조하고 항목별 차이만
  적은 가이드·증적 행을,
  sast-remediator는 승인된 가이드 범위의 수정을 맡을 수 있습니다.
  결론·정책·verified 승격은 총괄 AI가 확인합니다. 해당 에이전트가 없으면
  총괄 AI가 같은 절차를 직접 수행하며, 실행 성능이나 비용이 같다고 가정하지 않습니다.

진행 순서
1. python3 tools/sast_toolkit.py query --scope in-scope --group <WG>로 현재
   그룹의 선택 항목만 조회합니다. 혼합 그룹의 범위 밖·미확인 멤버는 기존 상태를
   보존하고 공통 수정의 부수 효과로 자동 완료하지 않습니다.
   todo만 조회하면 in-progress·보류·재검토 항목을 놓칩니다. status의
   inScopeResumeCandidates와 전체 resumeCandidates를 함께 보고, 선택 범위의
   높은 위험도와 미완료 항목을 우선합니다.
   필요하면 --fields id,risk.level,checker.code,location,progress로 범위를 줄입니다.
2. 현재 소스와 선택 보고서의 검출 코드를 대조합니다. 항목별
   security-guides/<ID>.json에 분석·영향 범위·검증 계획을 먼저 작성합니다.
   `../docs/DETERMINATION_GUIDE.md`에 따라 규칙 적용성, 실제 영향,
   안전 전제·미확인과 조치 필요성(`필수/예방/없음/미정`)을 기존 필드에
   구분해 기록합니다. 결론과 workflowStatus는 독립적으로 정합니다.
   탐색은 SECURITY_SAST_WORKFLOW.md의 「소스 탐색 계약」을 따릅니다. 공통 API나
   함수 이름·시그니처 변경 전에는 의미 참조와 동적 연결을 함께 확인하며,
   실패·오래된 인덱스·참조 0건을 영향 없음의 증거로 사용하지 않습니다.
   같은 원인의 다른 항목은 groupGuideRef, summary, delta를 쓸 수 있지만,
   실제 차이가 큰 항목에는 전체 가이드를 작성합니다. 경량 가이드도 각 멤버의
   핵심 호출자·입력 타입·설정·안전 전제와 잔존 동적 경로를 확인합니다.
3. 수정 직전에 체크포인트를 저장합니다.
   먼저 `docs/ACTIVITY_LOG.md`의 `start --action remediation`으로 작업
   시작을 저장하고 반환된 operationId·attemptId를 연결합니다. 시작 기록이
   실패하면 소스를 수정하지 않습니다. 다음 체크포인트도 기존 절차대로 저장합니다.
   python3 tools/sast_state.py checkpoint --id <ID> --phase before-edit
     --path <프로젝트 루트 기준 파일> --note "<현재 판단>"
     --next-action "<다음 작업>"
   명령은 한 줄로 실행하고, 관련 파일이 여럿이면 --path를 반복합니다.
   체크포인트 저장 실패 시 소스 수정을 시작하지 않습니다.
   체크포인트는 프로젝트의 현재 git 브랜치를 함께 기록합니다. 출력에 기본 브랜치(main·master)
   경고가 있으면 수정 전에 사용자에게 작업 브랜치를 만들지 묻습니다. 막지는 않습니다.
   before-edit는 현재 `in-scope` 항목에만 허용됩니다. 범위 확인 실패를
   우회해 직접 수정하지 않습니다.
4. 승인된 범위에서 기존 동작을 보존하는 최소 수정을 합니다.
   중요한 미확인 정책은 needs-review와 policyQuestions에 남깁니다.
   사용자가 관찰 방법이 적힌 기본안을 선택했고 해당 변경이 승인 범위에
   있을 때만 baseline-default로 기록해 관찰 수단을 추가합니다.
   답변이나 변경 권한이 없으면 deferred로 두고 재개 조건만 기록합니다.
   비밀값을 로그에 남기지 않고 로그 양·성능·운영 영향도 확인합니다.
   실제 사용자 제어 값이 위험한 사용처에 원문으로 도달하면 실제 조치 검토
   대상으로 다룹니다. 진짜 오탐의 예방 변경은 선택 사항이며, 스캐너만 만족시키는
   무의미한 변경을 강제하거나 예방 변경 때문에 오탐 결론을 바꾸지 않습니다.
5. 수정 후 checkpoint --phase after-edit로 현재 판단과 다음 작업을 저장합니다.
   범위가 좁아져 대상에서 빠졌더라도 이미 생긴 작업을 보존하기 위한 after-edit는
   기록하고 추가 수정은 멈춥니다. 이 보존 경로를 새 권한으로 해석하지 않습니다.
   사용할 수 있고 최신 파일을 반영해 정상 응답하면 변경 파일과 관련 범위의 LSP 진단을
   확인하고 이번 변경으로 생긴 오류와 기존 오류를 구분합니다. 사용할 수 없거나
   신뢰할 수 없으면 컴파일러·타입 검사·린트로 확인합니다. 이번 변경으로 생긴
   타입·import·함수 계약 오류는 승인 범위 안에서 다음 변경 전에 해결합니다.
   범위 밖 기존 경고를 정리 작업으로 확대하지 않습니다. 새 오류를 해결하지
   못하면 검증 성공으로 보고하지 않고 한계를 기록합니다. 진단 0건만으로
   verified 후보로 올리지 않습니다.
   수정을 실제로 마쳤으면 결과 JSON에 change-complete와 적용 내용을 저장하고,
   수정 attempt를 finish로 종료합니다. 이때 검증은 아직 통과하지 않은 상태입니다.
   중간 수정·실패·차단·사용자 중단은 실제 수준을 기록하고 성공으로 닫지 않습니다.
   종료 기록 저장에 실패하면 이미 적용된 파일을 대조하고 새 검증·수정을 보류합니다.
   검증 직전에 대상 소스와 관련 설정·테스트 파일을 스냅샷으로 기록합니다.
   python3 tools/sast_state.py snapshot --id <ID> --path <관련 파일>
   관련 파일은 --path로 모두 지정합니다. 지정하지 않은 외부 서비스·DB·운영
   설정까지 해시가 보장하지 않으므로 적용 범위와 한계를 따로 기록합니다.
   snapshot과 seal-verification도 현재 선택 항목에만 수행합니다.
6. 위험과 영향 범위에 맞는 검증을 실제로 실행합니다.
   외부 테스트는 `start --action verification`으로 별도 시도를 기록한 뒤
   실행하고 실제 결과를 finish로 남깁니다. 실패·차단·사용자 중단을 성공으로
   바꾸지 않습니다. 수정 완료와 검증 실패는 서로 다른 시도로 보존할 수 있습니다.
   profile의 validation.verificationMeans에 선언된 수단을 사용하고,
   verification.method, commands, results, limitations와 실제 verifiedAt을
   결과에 남깁니다. 필요하고 사용 가능한 경우 변경 파일의 SAST 재검사도 합니다.
   도구 부재·실패·부분 검증을 passed로 바꾸지 않습니다.
7. security-results/<ID>.json을 작성합니다. `작업 상태:` 응답 라벨에는
   실제 수준만 기록합니다. 새로 파싱하는 응답에서 누락 시 `analyzed`이며,
   기존 JSON의 유효한 상태는 보존합니다. `fix`에서 `change-complete`를,
   자연어에서 `verified`를 추론하지 않습니다.
   변경 종류는 `changeType`에 적습니다. 검출 원인 수정은 `fix`, 오탐·예외 항목의 예방 변경은
   `prevention`, 쓰지 않는 코드 삭제는 `removal`, 소스 밖 운영 환경 조치는 `operations`,
   제안·예정만 있고 소스를 바꾸지 않았으면 `none`입니다. `none`·`operations`이면
   resultFiles를 비웁니다. 변경을 커밋했다면 해시를 `commits`에 남깁니다.
   화면·실행 확인은 `verification.runtimeCheck`에 status(`done-local`, `done-deployed`,
   `pending-deploy`, `no-data`, `skipped-side-effect`, `not-applicable`)와 note로 남깁니다.
   확인하지 못한 상태는 note에 사유와 남은 확인을 적습니다.
   검증 통과 근거가 있는 항목만
   verified 후보로 두고 다음 명령으로 검증 근거와 소스를 연결합니다.
   python3 tools/sast_state.py seal-verification --id <ID>
   이 명령은 테스트를 실행하거나 상태를 승격하지 않습니다. 스냅샷 이후
   작성한 통과 근거, 시각, 소스 내용이 맞아야 연결됩니다. 실패하면 원인을
   확인해 스냅샷부터 검증을 다시 수행하며, 과거 passed 문구를 재사용하지 않습니다.
8. 지정된 작성자가 최신 data/progress.json을 다시 읽어 결과와 일치시킵니다.
   다른 항목의 상태·비고와 아직 결과가 없는 임시 진행상태를 보존합니다.
   python3 tools/sast_toolkit.py sync
   python3 tools/sast_toolkit.py validate
   오류·stale·unbound가 남은 항목은 완료로 보고하지 않습니다.
   수정과 검증 시도가 각각 실제 결과로 종료 기록됐는지 확인합니다.
   종료 로그 성공으로 verified를 부여하지 않습니다.
   예외·사용자 중단 때는 관찰한 결과를 남기고 멈춥니다. 세션 강제 종료로 기록을
   못 썼다면 다음 재개에서 대조합니다. 로그 저장 실패 시 이미 적용된 파일을
   확인하고 완료 보고를 보류합니다. 재시도는 같은 operationId에 새 attemptId로
   남기며 과거 실패 기록을 덮어쓰지 않습니다.
   종료 기록을 저장한 다음 python3 tools/sast_state.py status와
   python3 tools/sast_activity.py status로 최종 상태와 남은 미종료 시도를
   확인합니다. 상태 조회만으로 시도를 자동 종료하지 않습니다.

운영 설정 조치는 소스 변경과 별도 그룹으로 관리합니다.
항목별 응답 라벨은 SECURITY_SAST_WORKFLOW.md의 형식을 그대로 사용합니다.

보고
- 전체 건수와 선택 범위·범위 밖(`info` 포함)·미확인(`unknown`·누락) 건수
- 선택 범위에서 완료한 항목과 아직 검증되지 않은 항목; 선택 완료를 전체 완료로 쓰지 않음
- status 최상위 selectedReadyForCompletion과 실제 검증·한계;
  status.processingScope.selectedComplete만으로 완료 선언 금지
- 실제 변경 파일, 결론, 실행한 검증과 확인 범위
- 이번에 움직인 체커의 진행: query --summary의 byChecker에서 완료/전체와 남은 건수
- 저장한 체크포인트·결과, 중복으로 해소된 ID
- 남은 위험·정책 질문과 다음 작업
```
