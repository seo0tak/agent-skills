# security-assessment 툴킷

인가 기반 보안 취약점 점검 오케스트레이터. 인가 범위를 선언하고, 그 안에서
기성 오픈소스 스캐너를 조율해 검출을 모으고, 판정·증적을 만들며, 확인된 코드
결함은 sast-remediation으로 넘긴다. 소스·IaC, 웹(비인증·비파괴), 클라우드 계정 설정(읽기
전용)을 점검하고, 방법론 기준(예: OWASP WSTG) 대비 무엇을 점검했는지 기록한다. 네트워크·호스트
스캔은 아직 없다.

이 스킬은 **인가된 점검**만 수행한다. 게이트는 선언한 범위를 벗어나는 실수를
막고 인가 주장을 기록하지만, 동의가 진짜인지는 검증하지 못한다(악의적 사용자는
막지 못한다). 설계 정본은 저장소 루트 `CONTEXT.md`, `docs/adr/`,
`docs/superpowers/*/2026-10-14-security-assessment*`. 구조와 동작 원리는
`docs/HOW_IT_WORKS.md`에 있다.

## 작업 흐름

```mermaid
flowchart TD
  scope["사용자: 점검 범위 · 인가 근거<br/>scope.json"] --> auth["validate · authorize"]
  auth --> gate{"인가 게이트<br/>READY?"}
  gate -- "아니오" --> stop["중단: 범위 밖 · 기간 · 미승인"]
  gate -- "예" --> decide{"어댑터별 실행 판정<br/>침습도 기준"}
  decide -- "run<br/>사용자가 직접 실행 허락" --> kind{"대상 종류"}
  kind -- "repo<br/>소스 · IaC" --> exec["scan: 스캐너 실행"]
  kind -- "web" --> plan["사용자: 실행 계획 확인<br/>대상 · 요청 상한 · 시간 · 제외"]
  plan -- "확인 코드" --> exec
  kind -- "infra<br/>클라우드 설정" --> cloud["허용 리전 · 프로파일 이름만<br/>읽기 전용"]
  cloud --> exec
  kind -- "제외 자산 · 리전을<br/>넘길 수 없음" --> refuse["거부: 실행 · 들여오기 안 함"]
  decide -- "operator" --> op["운영자가 실행<br/>ingest로 출력 들여오기"]
  decide -- "forbidden" --> skip["건너뜀"]
  exec --> norm["출력 정규화 → SARIF<br/>제외 자산 뺌"]
  op --> norm
  norm --> merge["지문 + CWE 또는<br/>통제 항목으로 묶음<br/>findings.json"]
  merge --> disp["검출별 판정 기록 · 01 프롬프트<br/>dispositions.json"]
  disp -- "오탐 · 범위 밖 제안" --> user["사용자: 확정 또는 반려"]
  user --> disp
  disp --> bridge["confirmed 코드 결함<br/>handoff.sarif<br/>→ sast-remediation"]
  disp --> ev["증적 생성<br/>findings.csv · cover.md<br/>기준 대조 · 체크리스트 포함"]
  ck["사용자: 방법론 체크리스트<br/>점검 결과 기록 · 04 프롬프트"] -.-> ev
  ev -.-> round["new-round<br/>다음 차수 재점검으로<br/>해소 판단"]
  round -.-> decide
```

## 빠른 시작

1. 이 디렉터리를 대상 프로젝트에 `security-assessment-toolkit/`으로 복사한다.
2. `data/scope.json`에 범위를 적는다(`examples/scope.json` 형식). 절차는
   `prompts/00-authorize.md`.
3. 인가 게이트를 통과시킨다.

```bash
python3 tools/assess_toolkit.py validate
python3 tools/assess_toolkit.py authorize
python3 tools/assess_toolkit.py gate        # READY여야 다음으로
```

4. 어댑터(`adapters/*.json`)를 두고 스캔한다. 스킬이 직접 실행하는 것은
   비파괴 어댑터를 사용자가 명시했을 때(`--direct`)뿐이다.

```bash
python3 tools/assess_toolkit.py adapters    # 어댑터별 실행 판정 확인
python3 tools/assess_toolkit.py scan --direct
```

   'operator' 판정 어댑터는 `scan`이 운영자 명령과 들여오기 명령을 안내한다. 운영자가
   실행해 넘긴 출력 파일을 들여온다.

```bash
# 대상이 여럿이면 --target <대상>을 붙인다
python3 tools/assess_toolkit.py ingest --adapter semgrep --file semgrep.sarif
```

   클라우드 계정(infra 대상)은 `prompts/03-cloud-scan.md`를 따른다. 스코프에 리전 목록과
   자격증명 참조(프로파일 이름, 읽기 전용 확인)를 적으며 비밀값은 적지 않는다.

   웹 대상은 `prompts/02-web-scan.md`를 따른다. `scan --direct`가 실행 계획과 확인 코드를
   보여 주고, 사용자가 확인한 코드로 다시 실행해야 돈다.

```bash
python3 tools/assess_toolkit.py scan --direct --confirm <확인 코드>
```

5. 방법론 기준 대비 무엇을 점검했는지 남기려면 `prompts/04-checklist.md`를 따른다. 기준 파일은
   `checklists/`에(`examples/checklists/wstg-sample.json` 형식), 고른 항목과 결과는 `data/checklist.json`에
   둔다.

6. 검출마다 판정을 `data/dispositions.json`에 기록하고(절차는 `prompts/01-triage.md`),
   확인된 코드 결함을 넘기고, 증적을 만든다. 판정마다 주체(`decidedBy`: user|ai)를 남기며,
   오탐·범위 밖 확정은 사용자만 한다.

```bash
python3 tools/assess_toolkit.py dispositions   # 판정·확인 단계 집계
python3 tools/assess_toolkit.py bridge         # confirmed 코드 결함 → data/handoff.sarif
python3 tools/assess_toolkit.py evidence       # evidence/findings.csv + evidence/cover.md
python3 tools/assess_toolkit.py validate
```

## 명령

| 명령 | 용도 |
|---|---|
| `validate` | 스코프·어댑터·검출·판정·증적의 형식·정합성 검사. `--strict`는 게이트 미통과도 에러 |
| `authorize` | 현재 스코프의 의미 지문 기록, status를 authorized로 |
| `gate` | 승인·지문·기간 재대조 → READY/BLOCKED |
| `adapters` | 어댑터별 실행 판정 표시(명령 미실행). `--direct`는 사용자가 직접 실행을 명시했다고 봄 |
| `scan` | 게이트 READY일 때 'run' 판정 어댑터를 실행해 어댑터별 결과(`data/scans/`)를 갱신하고, 합친 결과에서 제외 자산을 빼 `data/findings.json`을 만든다. `--direct` 필요. 웹 어댑터는 실행 계획과 확인 코드를 먼저 보여 주고 `--confirm <코드>`가 맞을 때만 돈다. 실행된 어댑터가 없으면 아무것도 바꾸지 않는다 |
| `ingest` | 운영자가 돌린 어댑터 출력을 들여온다(`--adapter`, `--file`, 대상이 여럿이면 `--target`). 게이트 READY 필요, 스코프 상한을 넘는 어댑터는 거부. 정규화·묶음·제외 자산 처리는 `scan`과 같고 같은 어댑터·대상의 결과만 바뀐다. 출력 파일 이름과 SHA-256을 남긴다. 웹 어댑터는 대상 안의 제외 자산을 넘길 방법이 없으면 거부하고, `--coverage`로 방문 URL 파일을 받는다 |
| `dispositions` | 검출별 판정·확인 단계·확정한 주체 집계(JSON). 레코드 없는 검출은 unreviewed로 센다. 지난 차수가 있으면 해소·재확인 안 됨도 표시 |
| `checklist` | 방법론 체크리스트(`data/checklist.json` + `checklists/<기준>.json`)의 항목별 상태·스캔 제안·건수(JSON). 어떤 시험도 실행하지 않는다 |
| `bridge` | confirmed 코드 결함을 SARIF(`data/handoff.sarif`)로 내보내고 handedOff 표시. `--dry-run`·`--all` |
| `evidence` | 증적 워크북 `evidence/findings.csv`와 표지 보고서 `evidence/cover.md`(스캐너가 통제 항목 결과를 내면 기준별 통과·실패·수동 표, 체크리스트가 있으면 상태별 표와 `evidence/checklist.csv` 포함)를 데이터에서 생성. 데이터가 바뀌면 validate가 드리프트를 에러로 |
| `migrate-keys` | 대상 저장소가 코드 검출 키에 들어가기 전에 남긴 판정을 새 키로 옮긴다. 원래 저장소가 하나로 확인되고 그 저장소의 검출이 있을 때만 옮기고 `migratedFrom`을 남기며, 아니면 남겨 두고 목록을 보인다. 스캔 뒤 실행. `--dry-run` |
| `new-round` | 현재 차수의 검출과 체크리스트 판정을 `data/rounds/`에 보관하고 새 차수를 연다. 판정은 유지되고 체크리스트 항목은 미점검으로 다시 열린다. 다음 스캔 뒤 `dispositions`가 직전 차수 대비 해소를 보여 준다 |

## 테스트

```bash
python3 -B -m unittest tools.test_assess
```

테스트는 실제 스캐너를 실행하지 않는다(커밋한 출력 샘플과 교체한 실행부로 검증).
원리는 `docs/HOW_IT_WORKS.md`, 버전 정책은 `docs/VERSIONING.md`.
