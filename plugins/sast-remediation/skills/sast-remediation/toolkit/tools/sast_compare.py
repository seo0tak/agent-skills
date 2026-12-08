"""두 차수의 정규화된 findings.json을 대조한다. 읽기 전용이며 명령을 실행하지 않는다.

스캐너는 재검사 때 ID를 새로 붙이고 줄 번호는 소스가 바뀌면 밀린다. 그래서 내용으로 맞춘다.
앞 단계에서 맞으면 뒤로 가지 않는다.

1. same-code      체커 + 파일 + 검출 줄(공백 제거). 함수까지 같은 쌍을 먼저 짝짓는다
2. same-function  체커 + 파일 + 함수                후보. 사람이 확인한다
3. same-file      체커 + 파일                       후보
4. moved-file     체커 + 파일 이름 + 검출 줄        후보. 폴더·패키지 이동 대비

같은 키가 여러 건이면 (sequence, id) 순서로 하나씩 짝짓고 남는 것은 신규·사라짐이 된다.
그 묶음의 이전 결과가 서로 다르면 same-code-ambiguous, 검출 줄을 못 찾아 조각 전체로 맞췄으면
same-snippet, 안쪽 공백이 다르면(문자열 안 공백 차이 포함) same-code-spacing으로 두며 모두 후보다. 범위 필터는 전체를 맞춘 뒤 보고에만 적용한다.
매칭은 이월의 입력일 뿐이다. 결론 이어받기는 06-carry-over가 현재 소스를 보고 정한다.
"""

from __future__ import annotations

import csv
import io
import os
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

STAGES = ("same-code", "same-code-ambiguous", "same-code-spacing", "same-snippet",
          "same-function", "same-file", "moved-file")
SOURCE_CHANGES = {"fix", "prevention", "removal"}
CARRY_CONCLUSIONS = {"false-positive", "exception", "operations"}
LINE_PREFIX = re.compile(r"^\s*(\d+)\s*[.:]\s?(.*)$")
ROW_FIELDS = ("newId", "prevId", "stage", "risk", "checker", "file", "line",
              "prevConclusion", "prevChangeType", "scopeChange")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _get(item: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(item, dict):
            return None
        item = item.get(key)
    return item


def normalize_path(value: str) -> str:
    path = value.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return re.sub(r"/{2,}", "/", path)


def detected_text(finding: dict[str, Any]) -> tuple[str, bool]:
    """보고서 검출 코드에서 검출 줄 원문을 꺼낸다. (원문, 검출 줄을 찾았는지).

    검출 줄을 못 찾으면 조각 전체(자르지 않음)를 쓰고 False를 돌려준다. 조각 매칭은 후보일 뿐이다.
    """
    code = _text(_get(finding, "report", "detectedCode"))
    line = _get(finding, "location", "reportedLine")
    for raw in code.splitlines():
        match = LINE_PREFIX.match(raw)
        if match and isinstance(line, int) and int(match.group(1)) == line:
            return match.group(2), True
    return code, False


def detected_line(finding: dict[str, Any]) -> tuple[str, bool]:
    """짝짓기 키: 검출 줄의 공백을 모두 지운다. 줄바꿈·들여쓰기만 바뀐 같은 코드를 찾기 위해서다."""
    text, exact = detected_text(finding)
    return re.sub(r"\s+", "", text), exact


def spaced(text: str) -> str:
    """확정 비교용: 앞뒤(들여쓰기·줄 끝) 공백만 지운다. 안쪽 공백은 문자열·정규식의 뜻일 수 있어 그대로 둔다."""
    return text.strip()


def describe(finding: dict[str, Any], in_scope: bool = True) -> dict[str, Any]:
    path = normalize_path(_text(_get(finding, "sourceMapping", "currentFile"))
                          or _text(_get(finding, "location", "reportedFile")))
    function = (_text(_get(finding, "sourceMapping", "currentFunction"))
                or _text(_get(finding, "location", "reportedFunction"))).strip()
    line = _get(finding, "sourceMapping", "currentLine") or _get(finding, "location", "reportedLine")
    sequence = finding.get("sequence")
    text, exact = detected_text(finding)
    code = re.sub(r"\s+", "", text)
    return {
        "id": str(finding.get("id", "")),
        "order": (sequence if isinstance(sequence, int) else 10**12, str(finding.get("id", ""))),
        "checker": _text(_get(finding, "checker", "code")),
        "path": path,
        "name": PurePosixPath(path).name,
        "function": function,
        "code": code,
        "exact": exact,
        "spaced": spaced(text),
        "line": line if isinstance(line, int) else None,
        "risk": _text(_get(finding, "risk", "level")),
        "inScope": in_scope,
    }


# (키 이름, 키 함수, 코드로 맞추는 단계인지, 결과 단계 이름)
PASSES: tuple[tuple[str, Callable[[dict[str, Any]], tuple[str, ...] | None], bool, str], ...] = (
    # 빈 함수 이름은 같은 함수라는 근거가 아니므로 이 단계에서 뺀다
    ("code+function", lambda i: (i["checker"], i["path"], i["code"], i["function"])
     if i["code"] and i["function"] else None, True, "same-code"),
    ("code", lambda i: (i["checker"], i["path"], i["code"]) if i["code"] else None, True, "same-code"),
    ("function", lambda i: (i["checker"], i["path"], i["function"]) if i["function"] else None,
     False, "same-function"),
    ("file", lambda i: (i["checker"], i["path"]), False, "same-file"),
    ("moved", lambda i: (i["checker"], i["name"], i["code"]) if i["code"] else None, False, "moved-file"),
)


def match(prev: list[dict[str, Any]], new: list[dict[str, Any]],
          outcome: Callable[[str], Any] = lambda _id: None) -> dict[str, tuple[str, str]]:
    """새 ID → (이전 ID, 단계). 한 번 짝지은 이전 ID는 다시 쓰지 않는다.

    같은 코드 키가 여러 건이면 순번 순으로 짝짓되, 그 묶음의 이전 결과(결론·변경 종류)가 서로 다르면
    어느 것을 이어받을지 정할 수 없으므로 same-code-ambiguous(후보)로 둔다. 검출 줄을 못 찾아 조각
    전체로 맞춘 쌍은 same-snippet, 앞뒤 공백 말고 안쪽 공백이 다른 쌍(문자열 안 공백 차이 포함)은
    same-code-spacing이며 모두 후보다.
    """
    pairs: dict[str, tuple[str, str]] = {}
    used: set[str] = set()
    for _name, key_of, by_code, label in PASSES:
        buckets: dict[tuple[str, ...], list[dict[str, Any]]] = {}
        for item in sorted(prev, key=lambda value: value["order"]):
            key = key_of(item) if item["checker"] and item["path"] else None
            if key is not None and item["id"] not in used:
                buckets.setdefault(key, []).append(item)
        waiting: dict[tuple[str, ...], list[dict[str, Any]]] = {}
        for item in sorted(new, key=lambda value: value["order"]):
            key = key_of(item) if item["checker"] and item["path"] else None
            if key is not None and item["id"] not in pairs and buckets.get(key):
                waiting.setdefault(key, []).append(item)
        for key, newcomers in waiting.items():
            group = buckets[key]
            mixed = (len(group) > 1 or len(newcomers) > 1) and len({repr(outcome(p["id"])) for p in group}) > 1
            for item in newcomers:
                if not group:
                    break
                # 원문(공백 한 칸)까지 같은 상대를 먼저 고른다
                partner = next((p for p in group if by_code and p["spaced"] == item["spaced"]), group[0])
                group.remove(partner)
                used.add(partner["id"])
                stage = label
                if by_code:
                    if not (item["exact"] and partner["exact"]):
                        stage = "same-snippet"
                    elif item["spaced"] != partner["spaced"]:
                        stage = "same-code-spacing"
                    elif mixed:
                        stage = "same-code-ambiguous"
                pairs[item["id"]] = (partner["id"], stage)
    return pairs


def previous_outcome(results: dict[str, Any], progress: dict[str, Any], finding_id: str) -> tuple[str, str]:
    """(결론, 변경 종류). 결과 레코드가 없으면 손대지 않은 항목(untouched)이다. 문장에서 추측하지 않는다."""
    result = results.get(finding_id)
    if isinstance(result, dict):
        change = result.get("changeType")
        return _text(result.get("conclusion")) or "unreviewed", change if isinstance(change, str) else "unrecorded"
    item = _get(progress, "items", finding_id)
    return (_text(_get(item, "conclusion")) or "unreviewed"), "untouched"


def compare(prev_findings: list[Any], prev_results: dict[str, Any], prev_progress: dict[str, Any],
            new_findings: list[Any], in_scope: Callable[[Any], bool]) -> dict[str, Any]:
    """전체 목록끼리 먼저 맞추고, 보고만 처리 범위로 거른다.

    범위로 먼저 거르면 위험도만 바뀐 같은 검출이 '사라짐'·'신규'로 잘못 나온다. 한쪽만 범위 안인
    쌍은 scopeChange(left-scope·entered-scope)로 표시한다.
    """
    prev = [describe(item, in_scope(item)) for item in prev_findings if isinstance(item, dict)]
    new = [describe(item, in_scope(item)) for item in new_findings if isinstance(item, dict)]
    outcome = {item["id"]: previous_outcome(prev_results, prev_progress, item["id"]) for item in prev}
    pairs = match(prev, new, lambda finding_id: outcome.get(finding_id))
    matched_prev = {prev_id: (new_id, stage) for new_id, (prev_id, stage) in pairs.items()}
    new_by_id = {item["id"]: item for item in new}

    stage_counts = {stage: 0 for stage in STAGES}
    by_change: dict[str, dict[str, int]] = {}
    lists: dict[str, list[Any]] = {
        "carryOverCandidates": [], "needsHumanMatch": [], "changedButRedetected": [],
        "goneWithoutChange": [], "goneChangeUnrecorded": [], "newNearPreviousChange": [],
        "scopeTransitions": [],
    }
    rows: list[dict[str, Any]] = []
    matched = 0
    for item in sorted(prev, key=lambda value: value["order"]):
        conclusion, change = outcome[item["id"]]
        new_id, stage = matched_prev.get(item["id"], ("", "gone"))
        partner = new_by_id.get(new_id)
        if partner is None:
            if not item["inScope"]:
                continue
            by_change.setdefault(change, {"gone": 0, "same-code": 0, "candidate": 0})["gone"] += 1
            if change in {"none", "untouched", "operations"}:
                lists["goneWithoutChange"].append(item["id"])
            elif change == "unrecorded":
                lists["goneChangeUnrecorded"].append(item["id"])
            rows.append(row(item, "", item["id"], "gone", conclusion, change, ""))
            continue
        if not (item["inScope"] or partner["inScope"]):
            continue
        scope_change = "" if item["inScope"] == partner["inScope"] else (
            "left-scope" if item["inScope"] else "entered-scope")
        matched += 1
        stage_counts[stage] += 1
        bucket = "same-code" if stage == "same-code" else "candidate"
        by_change.setdefault(change, {"gone": 0, "same-code": 0, "candidate": 0})[bucket] += 1
        link = {"prevId": item["id"], "newId": new_id, "stage": stage}
        if scope_change:
            lists["scopeTransitions"].append({**link, "scopeChange": scope_change})
        if stage != "same-code":
            lists["needsHumanMatch"].append(link)
        if change in SOURCE_CHANGES:
            lists["changedButRedetected"].append({**link, "prevChangeType": change})
        if conclusion in CARRY_CONCLUSIONS and stage == "same-code":
            lists["carryOverCandidates"].append({**link, "prevConclusion": conclusion})
        rows.append(row(partner, new_id, item["id"], stage, conclusion, change, scope_change))

    changed = [item for item in prev if outcome[item["id"]][1] in SOURCE_CHANGES]
    fresh = 0
    for item in sorted(new, key=lambda value: value["order"]):
        if item["id"] in pairs or not item["inScope"]:
            continue
        fresh += 1
        rows.append(row(item, item["id"], "", "new", "", "", ""))
        near = [other["id"] for other in changed if other["path"] == item["path"]
                and (not item["function"] or not other["function"] or other["function"] == item["function"])]
        if near:
            lists["newNearPreviousChange"].append({"newId": item["id"], "prevIds": near})

    return {
        "schemaVersion": "1.0",
        "counts": {
            "previous": sum(1 for item in prev if item["inScope"]),
            "current": sum(1 for item in new if item["inScope"]),
            "matched": matched, "new": fresh,
            "gone": sum(1 for value in rows if value["stage"] == "gone"),
            "scopeTransitions": len(lists["scopeTransitions"]), "byStage": stage_counts,
        },
        "byPreviousChange": by_change,
        "lists": lists,
        "rows": rows,
    }


def row(item: dict[str, Any], new_id: str, prev_id: str, stage: str, conclusion: str, change: str,
        scope_change: str) -> dict[str, Any]:
    return {"newId": new_id, "prevId": prev_id, "stage": stage, "risk": item["risk"],
            "checker": item["checker"], "file": item["path"], "line": item["line"],
            "prevConclusion": conclusion, "prevChangeType": change, "scopeChange": scope_change}


def write_new_file(path: Path, text: str) -> None:
    """완성한 임시 파일을 새 이름에 연결한다. 그 이름이 이미 있으면(동시 실행 포함) FileExistsError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        os.unlink(temporary)


def rows_csv(rows: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=ROW_FIELDS, lineterminator="\n")
    writer.writeheader()
    for value in rows:
        writer.writerow({key: "" if value.get(key) is None else value.get(key) for key in ROW_FIELDS})
    return buffer.getvalue()


def load_results(directory: Path, load: Callable[[Path], Any]) -> dict[str, Any]:
    results: dict[str, Any] = {}
    if not directory.is_dir():
        return results
    for path in sorted(directory.glob("*.json")):
        value = load(path)
        if isinstance(value, dict) and value.get("id") == path.stem:
            results[path.stem] = value
    return results
