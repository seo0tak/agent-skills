"""Behavioral recovery tests; all state and source changes use temporary fixtures."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLKIT = Path(__file__).resolve().parent.parent


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name)
        self.root = self.project / "toolkit"
        shutil.copytree(TOOLKIT, self.root, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("findings", "progress", "project-profile"):
            shutil.copyfile(self.root / "examples" / (name + ".json"), self.root / "data" / (name + ".json"))
        self.source = self.project / "service.py"
        self.source.write_text("value = 1\n")
        self.progress_path = self.root / "data/progress.json"
        self.progress = self.read(self.progress_path)
        self.progress["items"]["SAMPLE-001"] = {
            "workflowStatus": "in-progress", "conclusion": "unreviewed",
            "note": "Investigating boundary", "draftDetail": {"hypothesis": "null input"},
        }
        self.write(self.progress_path, self.progress)
        self.set_scope("high")

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, path):
        return json.loads(path.read_text())

    def write(self, path, value):
        path.write_text(json.dumps(value))

    def run_state(self, *args, ok=True):
        result = subprocess.run([sys.executable, "tools/sast_state.py", *args], cwd=self.root,
                                text=True, capture_output=True,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def tree(self):
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def assert_business_unchanged(self, before):
        # Rejected mutation attempts retain audit evidence, but cannot change
        # business/source records. Read-only tests still compare the full tree.
        def business(snapshot):
            return {path: contents for path, contents in snapshot.items()
                    if path not in {"data/activity.js", ".sast-write.lock"}
                    and not path.startswith("data/activity/")}
        self.assertEqual(business(self.tree()), business(before))

    def result(self):
        record = self.read(self.root / "examples/result.json")
        record["resultFiles"] = ["service.py"]
        return record

    def store_result(self, record):
        self.write(self.root / "security-results/SAMPLE-001.json", record)

    def mark_verified_now(self):
        from datetime import datetime, timezone
        record = self.result()
        record["verification"]["verifiedAt"] = datetime.now(timezone.utc).isoformat()
        self.store_result(record)

    def set_scope(self, minimum):
        path = self.root / "data/project-profile.json"
        profile = self.read(path)
        if minimum is None:
            profile.pop("processingScope", None)
        else:
            profile["processingScope"] = {
                "workspaceId": profile["workspaceId"], "reportId": profile["report"]["id"],
                "minRisk": minimum, "updatedAt": "2026-09-15T00:00:00Z",
                "updatedBy": "fixture-user", "reason": "Explicit synthetic scope",
            }
        self.write(path, profile)

    def add_scope_findings(self):
        import copy
        path = self.root / "data/findings.json"
        findings = self.read(path)
        for index, level in enumerate(("low", "unknown"), 2):
            item = copy.deepcopy(findings[0])
            item.update(id=f"SAMPLE-00{index}", sequence=index)
            item["risk"] = {"level": level, "label": level, "rank": 100}
            findings.append(item)
            self.progress["items"][item["id"]] = {
                "workflowStatus": "todo", "conclusion": "unreviewed", "note": "preserve me",
            }
        self.write(path, findings)
        self.write(self.progress_path, self.progress)

    def test_scope_blocks_outside_actions_without_changing_existing_state(self):
        self.add_scope_findings()
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        before = self.tree()
        for finding_id in ("SAMPLE-002", "SAMPLE-003"):
            for args in (("checkpoint", "--phase", "before-edit"),
                         ("snapshot", "--path", "service.py"), ("seal-verification",)):
                with self.subTest(id=finding_id, command=args[0]):
                    rejected = self.run_state(*args, "--id", finding_id, ok=False)
                    self.assertIn("scope", rejected["error"])
                    self.assert_business_unchanged(before)

    def test_unset_scope_blocks_new_actions_but_preserves_read_only_recovery(self):
        self.set_scope(None)
        before = self.tree()
        for args in (("checkpoint",), ("snapshot", "--path", "service.py"), ("seal-verification",)):
            rejected = self.run_state(*args, "--id", "SAMPLE-001", ok=False)
            self.assertIn("scope", rejected["error"])
        self.assert_business_unchanged(before)
        before = self.tree()
        status = self.run_state("status")
        self.assertEqual(status["resumeCandidates"], ["SAMPLE-001"])
        self.assertEqual(status["inScopeResumeCandidates"], [])
        self.assertFalse(status["processingScope"]["scope"]["configured"])
        self.run_state("recover-progress")
        self.assertEqual(self.tree(), before)

    def test_scope_narrowing_does_not_block_preserving_an_existing_edit(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--path", "service.py")
        self.set_scope("critical")
        self.source.write_text("value = 2\n")
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--phase", "after-edit",
                       "--note", "Already made edit; do not continue outside scope")
        self.progress_path.write_text("broken")
        self.run_state("recover-progress", "--apply")
        self.assertEqual(self.read(self.progress_path)["items"]["SAMPLE-001"],
                         self.progress["items"]["SAMPLE-001"])
        status = self.run_state("status")
        self.assertIn("SAMPLE-001", status["resumeCandidates"])
        self.assertEqual(status["inScopeResumeCandidates"], [])
        self.assertFalse(status["selectedReadyForCompletion"])

    def test_status_separates_mixed_group_scope_without_hiding_recovery_candidates(self):
        self.add_scope_findings()
        before = self.tree()
        status = self.run_state("status")
        self.assertEqual(status["resumeCandidates"], ["SAMPLE-001", "SAMPLE-002", "SAMPLE-003"])
        self.assertEqual(status["inScopeResumeCandidates"], ["SAMPLE-001"])
        counts = status["processingScope"]["counts"]
        self.assertEqual((counts["total"], counts["inScope"], counts["outOfScope"], counts["unknown"]), (3, 1, 1, 1))
        self.assertEqual(self.tree(), before)
        self.set_scope("low")
        self.assertEqual(self.run_state("status")["inScopeResumeCandidates"], ["SAMPLE-001", "SAMPLE-002"])
        self.assertEqual(self.read(self.progress_path), self.progress)

    def test_damaged_scope_preserves_read_only_recovery_diagnostics(self):
        import copy
        self.add_scope_findings()
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--path", "service.py")
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        self.mark_verified_now()
        self.run_state("seal-verification", "--id", "SAMPLE-001")
        self.source.write_text("value = 8\n")
        baseline = self.run_state("status")
        path = self.root / "data/project-profile.json"
        original = self.read(path)
        for damaged in (None, {}, {**original["processingScope"], "reportId": "other-report"},
                        {**original["processingScope"], "minRisk": "constructor"}):
            with self.subTest(scope=damaged):
                profile = copy.deepcopy(original)
                profile["processingScope"] = damaged
                self.write(path, profile)
                before = self.tree()
                status = self.run_state("status")
                for field in ("resumeCandidates", "checkpoints", "pendingCheckpoints",
                              "checkpointSourceChanges", "verification"):
                    self.assertEqual(status[field], baseline[field])
                self.assertFalse(status["processingScope"]["scope"]["configured"])
                self.assertIn("processingScope", status["processingScope"]["error"])
                self.assertEqual(status["processingScope"]["counts"]["unconfigured"], 2)
                self.assertEqual(status["processingScope"]["counts"]["unknown"], 1)
                self.assertEqual(status["inScopeResumeCandidates"], [])
                self.assertFalse(status["selectedReadyForCompletion"])
                self.assertEqual(self.tree(), before)
                self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py", ok=False)
                self.assert_business_unchanged(before)

    def test_scope_completion_requires_fresh_evidence_not_only_verified_labels(self):
        self.progress["items"]["SAMPLE-001"].update(workflowStatus="verified", conclusion="fix")
        self.write(self.progress_path, self.progress)
        status = self.run_state("status")
        self.assertTrue(status["processingScope"]["selectedComplete"])
        self.assertFalse(status["selectedReadyForCompletion"])
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        self.mark_verified_now()
        self.run_state("seal-verification", "--id", "SAMPLE-001")
        self.assertTrue(self.run_state("status")["selectedReadyForCompletion"])
        self.source.write_text("value = 9\n")
        self.assertFalse(self.run_state("status")["selectedReadyForCompletion"])

    def test_scope_rechecked_after_risk_changes_before_verification_seal(self):
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        self.mark_verified_now()
        path = self.root / "data/findings.json"
        findings = self.read(path)
        findings[0]["risk"] = {"level": "low", "label": "낮음", "rank": 100}
        self.write(path, findings)
        before = self.tree()
        rejected = self.run_state("seal-verification", "--id", "SAMPLE-001", ok=False)
        self.assertIn("scope", rejected["error"])
        self.assert_business_unchanged(before)

    def test_invalid_scope_cannot_authorize_actions_but_can_preserve_checkpoint(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        self.set_scope("constructor")
        before = self.tree()
        self.assertIn("scope", self.run_state("checkpoint", "--id", "SAMPLE-001", ok=False)["error"].lower())
        self.assert_business_unchanged(before)
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--phase", "after-edit")
        self.run_state("recover-progress")

    def test_checkpoint_restores_provisional_progress_and_notes_without_preview_writes(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--note", "Stopped before edit",
                       "--next-action", "Check null path", "--path", "service.py")
        self.progress_path.write_text('{"items":')
        before = self.tree()
        preview = self.run_state("recover-progress")
        self.assertEqual(self.tree(), before)
        self.assertEqual(preview["progress"]["items"]["SAMPLE-001"], self.progress["items"]["SAMPLE-001"])
        applied = self.run_state("recover-progress", "--apply")
        self.assertEqual(self.read(self.progress_path)["items"]["SAMPLE-001"], self.progress["items"]["SAMPLE-001"])
        self.assertEqual((self.root / applied["backup"]).read_text(), '{"items":')
        status = self.run_state("status")
        self.assertIn("SAMPLE-001", status["resumeCandidates"])
        self.assertEqual(status["checkpoints"]["SAMPLE-001"]["note"], "Stopped before edit")

    def test_checkpoint_records_branch_and_warns_on_default_branch_without_git(self):
        git = self.project / ".git"
        git.mkdir()
        (git / "HEAD").write_text("ref: refs/heads/main\n")
        out = self.run_state("checkpoint", "--id", "SAMPLE-001", "--note", "before", "--next-action", "edit")
        self.assertEqual(out["checkpoint"]["branch"], "main")
        self.assertIn("default branch 'main'", out["warnings"][0])
        after = self.run_state("checkpoint", "--id", "SAMPLE-001", "--phase", "after-edit",
                               "--note", "after", "--next-action", "verify")
        self.assertNotIn("warnings", after)
        (git / "HEAD").write_text("ref: refs/heads/fix/sast-wave-1\n")
        work = self.run_state("checkpoint", "--id", "SAMPLE-001", "--note", "again", "--next-action", "edit")
        self.assertEqual(work["checkpoint"]["branch"], "fix/sast-wave-1")
        self.assertNotIn("warnings", work)
        self.assertEqual(self.run_state("status")["checkpoints"]["SAMPLE-001"]["branch"], "fix/sast-wave-1")

    def test_checkpoint_branch_follows_worktree_pointer_and_skips_detached_head(self):
        real = self.project / "repo-gitdir"
        real.mkdir()
        (real / "HEAD").write_text("ref: refs/heads/master\n")
        (self.project / ".git").write_text("gitdir: repo-gitdir\n")
        out = self.run_state("checkpoint", "--id", "SAMPLE-001", "--note", "n", "--next-action", "a")
        self.assertEqual(out["checkpoint"]["branch"], "master")
        self.assertIn("warnings", out)
        (real / "HEAD").write_text("0123456789abcdef0123456789abcdef01234567\n")
        detached = self.run_state("checkpoint", "--id", "SAMPLE-001", "--note", "n", "--next-action", "a")
        self.assertNotIn("branch", detached["checkpoint"])
        self.assertNotIn("warnings", detached)

    def test_source_change_rejects_verified_binding_without_result_change(self):
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        self.mark_verified_now()
        self.source.write_text("value = 2\n")
        before = (self.root / "security-results/SAMPLE-001.json").read_bytes()
        rejected = self.run_state("seal-verification", "--id", "SAMPLE-001", ok=False)
        self.assertIn("changed", rejected["error"])
        self.assertEqual((self.root / "security-results/SAMPLE-001.json").read_bytes(), before)

    def test_seal_does_not_trust_old_passed_result_and_detects_later_source_change(self):
        self.store_result(self.result())
        status = self.run_state("status")
        self.assertEqual(status["verification"]["SAMPLE-001"]["status"], "unbound")
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        rejected = self.run_state("seal-verification", "--id", "SAMPLE-001", ok=False)
        self.assertIn("predates", rejected["error"])
        self.mark_verified_now()
        self.run_state("seal-verification", "--id", "SAMPLE-001")
        self.assertEqual(self.run_state("status")["verification"]["SAMPLE-001"]["status"], "fresh")
        self.source.write_text("value = 3\n")
        status = self.run_state("status")
        self.assertEqual(status["verification"]["SAMPLE-001"]["status"], "stale")
        self.assertIn("SAMPLE-001", status["resumeCandidates"])

    def test_recovery_reconstructs_result_status_but_preserves_checkpoint_note(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        self.store_result(self.result())
        self.progress_path.write_text("broken")
        preview = self.run_state("recover-progress")
        item = preview["progress"]["items"]["SAMPLE-001"]
        self.assertEqual(item["workflowStatus"], "verified")
        self.assertEqual(item["note"], "Investigating boundary")
        self.assertEqual(preview["verification"]["SAMPLE-001"]["status"], "unbound")

    def test_legacy_result_without_schema_version_warns_like_validator(self):
        record = self.result()
        record.pop("schemaVersion")
        self.store_result(record)
        status = self.run_state("status")
        self.assertIn("SAMPLE-001", status["verification"])
        self.assertTrue(any("schemaVersion is missing" in w for w in status["warnings"]))
        preview = self.run_state("recover-progress")
        self.assertTrue(any("schemaVersion is missing" in w for w in preview["warnings"]))
        record["schemaVersion"] = "0.9"
        self.store_result(record)
        rejected = self.run_state("status", ok=False)
        self.assertIn("unsupported result record", json.dumps(rejected))

    def test_foreign_or_malformed_backup_rejected_without_state_mutation(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        backup = self.project / "backup.json"
        for value in ({**self.progress, "workspaceId": "another-workspace"},
                      {**self.progress, "items": {"SAMPLE-001": {"workflowStatus": "bogus"}}},
                      {**self.progress, "items": {"../escape": self.progress["items"]["SAMPLE-001"]}}):
            with self.subTest(value=value):
                self.write(backup, value)
                before = self.tree()
                self.run_state("recover-progress", "--backup", str(backup), "--apply", ok=False)
                self.assert_business_unchanged(before)

    def test_browser_drafts_are_retained_when_merging_a_backup(self):
        backup = self.project / "backup.json"
        draft = {"source": "browser-answer", "savedAt": self.result()["updatedAt"], "result": self.result()}
        self.write(backup, {**self.progress, "draftResults": {"SAMPLE-001": draft}})
        self.run_state("recover-progress", "--backup", str(backup), "--apply")
        self.assertEqual(self.read(self.progress_path)["draftResults"]["SAMPLE-001"], draft)
        self.assertFalse((self.root / "security-results/SAMPLE-001.json").exists())

    def test_recovery_rejects_conflicting_browser_operations_without_state_mutation(self):
        first = {"schemaVersion": "1.0", "eventId": "browser-state", "recordedAt": "2026-09-15T00:00:00Z",
                 "workspaceId": "sample-workspace", "reportId": "sample-report", "operationId": "browser-operation",
                 "attemptId": "browser-state-attempt", "kind": "changed", "action": "browser.state", "outcome": "info",
                 "source": "browser", "actor": "user", "itemIds": ["SAMPLE-001"], "summary": "State changed",
                 "before": {"workflowStatus": "todo"}, "after": {"workflowStatus": "in-progress"},
                 "evidence": [], "important": True}
        second = {**first, "eventId": "browser-note", "attemptId": "browser-note-attempt", "action": "browser.note"}
        backup = self.project / "conflicting-activity-backup.json"
        self.write(backup, {**self.progress, "activityEvents": [first, second]})
        before = self.tree()
        rejected = self.run_state("recover-progress", "--backup", str(backup), "--apply", ok=False)
        self.assertIn("operation", rejected["error"])
        self.assert_business_unchanged(before)

    def test_recovery_preserves_unfinished_and_changed_browser_events(self):
        started = {"schemaVersion": "1.0", "eventId": "browser-analysis", "recordedAt": "2026-09-15T00:00:00Z",
                   "workspaceId": "sample-workspace", "reportId": "sample-report", "operationId": "browser-analysis-operation",
                   "attemptId": "browser-analysis-attempt", "kind": "started", "action": "browser.analysis", "outcome": "running",
                   "source": "browser", "actor": "user", "itemIds": ["SAMPLE-001"], "summary": "Analysis started",
                   "before": {}, "after": {}, "evidence": [], "important": False}
        changed = {**started, "eventId": "browser-note", "operationId": "browser-note-operation",
                   "attemptId": "browser-note-attempt", "kind": "changed", "action": "browser.note", "outcome": "info",
                   "summary": "Note changed", "before": {"note": "earlier"}, "after": {"note": "later"}, "important": True}
        events = [started, changed]
        backup = self.project / "valid-activity-backup.json"
        self.write(backup, {**self.progress, "activityEvents": events})
        applied = self.run_state("recover-progress", "--backup", str(backup), "--apply")
        self.assertTrue(applied["applied"])
        self.assertEqual(self.read(self.progress_path)["activityEvents"], events)
        before = self.tree()
        self.run_state("status")
        self.assertEqual(self.tree(), before)

    def test_parallel_atomic_writers_and_serialized_updates(self):
        script = (
            "import json, sys; from pathlib import Path; "
            "from tools.sast_io import writer_lock, write_text_atomic; "
            "root=Path('.'); target=root/'counter.json'; "
            "\nfor _ in range(12):\n"
            " with writer_lock(root):\n"
            "  value=json.loads(target.read_text()) if target.exists() else 0\n"
            "  write_text_atomic(target,json.dumps(value+1))\n"
        )
        processes = [subprocess.Popen([sys.executable, "-c", script], cwd=self.root,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for _ in range(5)]
        for process in processes:
            output = process.communicate(timeout=20)
            self.assertEqual(process.returncode, 0, output)
        self.assertEqual(self.read(self.root / "counter.json"), 60)
        self.assertEqual(list(self.root.glob(".counter.json.*.tmp")), [])

    def test_lock_is_released_after_process_death(self):
        script = ("from pathlib import Path; from tools.sast_io import writer_lock; import time; "
                  "\nwith writer_lock(Path('.')):\n print('locked', flush=True)\n time.sleep(30)\n")
        process = subprocess.Popen([sys.executable, "-c", script], cwd=self.root,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(process.stdout.readline().strip(), "locked")
            process.kill()
            process.communicate(timeout=5)
            self.run_state("checkpoint", "--id", "SAMPLE-001")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)

    def test_stale_source_remains_a_validation_error_but_does_not_block_reading_or_sync(self):
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        self.mark_verified_now()
        self.run_state("seal-verification", "--id", "SAMPLE-001")
        self.progress["items"]["SAMPLE-001"].update(workflowStatus="verified", conclusion="fix")
        self.write(self.progress_path, self.progress)
        self.source.write_text("value = 4\n")
        progress_before = self.progress_path.read_bytes()
        result_path = self.root / "security-results/SAMPLE-001.json"
        result_before = result_path.read_bytes()
        for command in ("validate", "sync", "query"):
            with self.subTest(command=command):
                before = self.tree()
                result = subprocess.run([sys.executable, "tools/sast_toolkit.py", command],
                                        cwd=self.root, text=True, capture_output=True,
                                        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                if command == "validate":
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(self.tree(), before)
                else:
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("WARN:", result.stderr)
                    if command == "query":
                        self.assertEqual(self.tree(), before)
                self.assertIn("source changed", result.stdout + result.stderr)
                self.assertEqual(self.progress_path.read_bytes(), progress_before)
                self.assertEqual(result_path.read_bytes(), result_before)
        self.assertFalse(self.run_state("status")["selectedReadyForCompletion"])

    def test_malformed_verification_binding_still_blocks_query_and_sync(self):
        self.progress["items"]["SAMPLE-001"].update(workflowStatus="verified", conclusion="fix")
        self.write(self.progress_path, self.progress)
        for binding in (None, [], {}, {"files": []}):
            with self.subTest(binding=binding):
                result = self.result()
                result["verification"]["sourceSnapshot"] = binding
                self.store_result(result)
                for command in ("query", "sync"):
                    before = self.tree()
                    checked = subprocess.run([sys.executable, "tools/sast_toolkit.py", command],
                                             cwd=self.root, text=True, capture_output=True,
                                             env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                    self.assertNotEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                    self.assertNotIn("Traceback", checked.stdout + checked.stderr)
                    if command == "sync":
                        self.assert_business_unchanged(before)
                    else:
                        self.assertEqual(self.tree(), before)

    def test_identifier_and_source_path_boundaries(self):
        # No outside writes: point a source symlink at an existing shipped file.
        (self.project / "external.py").symlink_to(TOOLKIT / "tools/test_sast_state.py")
        for path in ("../escape.py", str(self.source), "external.py", "./service.py", "C:/file.py", "a\\b.py"):
            with self.subTest(path=path):
                self.run_state("snapshot", "--id", "SAMPLE-001", "--path", path, ok=False)
        for finding_id in ("../escape", "index", "UNKNOWN", "a/b", ""):
            with self.subTest(finding_id=finding_id):
                self.run_state("checkpoint", "--id", finding_id, ok=False)
        self.assertFalse((self.root / "data/resume-state.json").exists())

    def test_new_checkpoint_keeps_previously_verified_item_pending(self):
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        self.mark_verified_now()
        self.run_state("seal-verification", "--id", "SAMPLE-001")
        self.progress["items"]["SAMPLE-001"].update(workflowStatus="verified", conclusion="fix")
        self.write(self.progress_path, self.progress)
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--phase", "before-edit")
        status = self.run_state("status")
        self.assertIn("SAMPLE-001", status["pendingCheckpoints"])
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        self.mark_verified_now()
        self.run_state("seal-verification", "--id", "SAMPLE-001")
        status = self.run_state("status")
        self.assertNotIn("SAMPLE-001", status["pendingCheckpoints"])
        self.assertNotIn("SAMPLE-001", status["resumeCandidates"])

    def test_verified_progress_without_result_is_a_resume_candidate(self):
        self.progress["items"]["SAMPLE-001"].update(workflowStatus="verified", conclusion="fix")
        self.write(self.progress_path, self.progress)
        self.assertIn("SAMPLE-001", self.run_state("status")["resumeCandidates"])

    def test_recovery_preserves_non_utf8_damaged_progress_bytes(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        self.progress_path.write_bytes(b"\xff\xfeinterrupted")
        applied = self.run_state("recover-progress", "--apply")
        self.assertEqual((self.root / applied["backup"]).read_bytes(), b"\xff\xfeinterrupted")

    def test_malformed_checkpoint_and_foreign_project_root_fail_closed(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--path", "service.py")
        other = self.project / "other-source"
        other.mkdir()
        before = self.tree()
        self.run_state("recover-progress", "--project-root", str(other), "--apply", ok=False)
        self.assert_business_unchanged(before)
        path = self.root / "data/resume-state.json"
        state = self.read(path)
        state["checkpoints"]["SAMPLE-001"]["progress"]["workflowStatus"] = "finished"
        self.write(path, state)
        before = self.tree()
        self.run_state("recover-progress", "--apply", ok=False)
        self.assert_business_unchanged(before)

    def test_conflicting_notes_reject_recovery_instead_of_discarding_either(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        self.progress["items"]["SAMPLE-001"]["note"] = "A different unsaved hypothesis"
        self.write(self.progress_path, self.progress)
        before = self.tree()
        self.assertIn("conflict", self.run_state("recover-progress", "--apply", ok=False)["error"])
        self.assert_business_unchanged(before)

    def test_result_evidence_change_invalidates_binding_without_running_commands(self):
        self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")
        self.mark_verified_now()
        path = self.root / "security-results/SAMPLE-001.json"
        result = self.read(path)
        result["verification"]["commands"] = ["touch MUST_NOT_EXIST"]
        self.store_result(result)
        self.run_state("seal-verification", "--id", "SAMPLE-001")
        self.assertFalse((self.root / "MUST_NOT_EXIST").exists())
        result = self.read(path)
        result["verification"]["results"] = ["edited after verification"]
        self.store_result(result)
        self.assertEqual(self.run_state("status")["verification"]["SAMPLE-001"]["status"], "stale")

    def test_module_invocation_works(self):
        result = subprocess.run([sys.executable, "-m", "tools.sast_state", "status"],
                                cwd=self.root, capture_output=True, text=True,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])

    def test_parallel_unlocked_atomic_replacements_never_collide(self):
        script = ("from pathlib import Path; from tools.sast_io import write_text_atomic; import sys; "
                  "\nfor _ in range(35):\n write_text_atomic(Path('complete.txt'),sys.argv[1]*32000)\n")
        processes = [subprocess.Popen([sys.executable, "-c", script, letter], cwd=self.root,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for letter in "ABCDE"]
        for process in processes:
            output = process.communicate(timeout=20)
            self.assertEqual(process.returncode, 0, output)
        content = (self.root / "complete.txt").read_text()
        self.assertIn(content, [letter * 32000 for letter in "ABCDE"])
        self.assertEqual(list(self.root.glob(".complete.txt.*.tmp")), [])

    def test_sync_does_not_follow_external_data_directory(self):
        escaped = self.project / "escaped-data"
        (self.root / "data").rename(escaped)
        (self.root / "data").symlink_to(escaped, target_is_directory=True)
        before = {p.name: p.read_bytes() for p in escaped.iterdir() if p.is_file()}
        result = subprocess.run([sys.executable, "tools/sast_toolkit.py", "sync"], cwd=self.root,
                                capture_output=True, text=True,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual({p.name: p.read_bytes() for p in escaped.iterdir() if p.is_file()}, before)

    def test_after_edit_checkpoint_preserves_omitted_note_and_source_context(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--path", "service.py",
                       "--note", "Important pending hypothesis", "--next-action", "Test invalid input")
        self.source.write_text("value = 8\n")
        self.run_state("checkpoint", "--id", "SAMPLE-001", "--phase", "after-edit")
        status = self.run_state("status")
        self.assertEqual(status["checkpoints"]["SAMPLE-001"]["note"], "Important pending hypothesis")
        self.assertEqual(status["checkpoints"]["SAMPLE-001"]["nextAction"], "Test invalid input")
        self.assertEqual(status["checkpointSourceChanges"]["SAMPLE-001"], ["service.py"])

    def test_malformed_additive_binding_never_crashes_validator(self):
        for binding in (None, [], {}, {"files": []}):
            with self.subTest(binding=binding):
                result = self.result()
                result.pop("workflowStatus")
                result["verification"]["sourceSnapshot"] = binding
                self.store_result(result)
                validation = subprocess.run([sys.executable, "tools/sast_toolkit.py", "validate"],
                                            cwd=self.root, text=True, capture_output=True,
                                            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                self.assertNotEqual(validation.returncode, 0)
                self.assertNotIn("Traceback", validation.stdout + validation.stderr)

    def test_structural_progress_damage_recovers_with_known_identity_and_keeps_original(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        damaged_versions = [
            {key: value for key, value in self.progress.items() if key != "items"},
            {**self.progress, "items": {"SAMPLE-001": {"workflowStatus": "bogus"}}},
            {**self.progress, "items": {"SAMPLE-001": {"workflowStatus": [], "conclusion": {}, "note": "partial"}}},
        ]
        for damaged in damaged_versions:
            with self.subTest(damaged=damaged):
                self.write(self.progress_path, damaged)
                before = self.tree()
                preview = self.run_state("recover-progress")
                self.assertEqual(self.tree(), before)
                self.assertEqual(preview["progress"]["items"]["SAMPLE-001"], self.progress["items"]["SAMPLE-001"])
                applied = self.run_state("recover-progress", "--apply")
                self.assertEqual((self.root / applied["backup"]).read_bytes(), before["data/progress.json"])

    def test_parseable_progress_with_uncertain_or_foreign_identity_never_recovers(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        for record in (None, [], {"items": {}}, {**self.progress, "workspaceId": "foreign"},
                       {**self.progress, "schemaVersion": "2.0"}):
            with self.subTest(record=record):
                self.write(self.progress_path, record)
                before = self.tree()
                self.run_state("recover-progress", "--apply", ok=False)
                self.assert_business_unchanged(before)

    def test_malformed_browser_drafts_are_rejected_before_recovery_writes(self):
        import copy
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        valid = {"source": "browser-answer", "savedAt": self.result()["updatedAt"], "result": self.result()}
        invalid = [None, [], {"../foreign": valid}, {"SAMPLE-001": self.result()}]
        for field, value in (("source", "other"), ("savedAt", "not-a-time"), ("result", "garbage")):
            invalid.append({"SAMPLE-001": {**valid, field: value}})
        for field, value in (("id", "SAMPLE-999"), ("sequence", 99), ("updatedAt", "not-a-time"),
                             ("workspaceId", "foreign"), ("resultFiles", "not-an-array")):
            draft = copy.deepcopy(valid)
            draft["result"][field] = value
            invalid.append({"SAMPLE-001": draft})
        draft = copy.deepcopy(valid)
        draft["result"]["verification"]["verifiedAt"] = "not-a-time"
        invalid.append({"SAMPLE-001": draft})
        for index, drafts in enumerate(invalid):
            with self.subTest(index=index):
                self.write(self.progress_path, self.progress)
                backup = self.project / "backup.json"
                self.write(backup, {**self.progress, "draftResults": drafts})
                before = self.tree()
                self.run_state("recover-progress", "--backup", str(backup), "--apply", ok=False)
                self.assert_business_unchanged(before)

    def test_seal_rejects_blank_evidence_and_equal_snapshot_timestamp(self):
        snapshot = self.run_state("snapshot", "--id", "SAMPLE-001", "--path", "service.py")["snapshot"]
        for contents in ([""], [" \t\n"], ["passed", ""]):
            with self.subTest(contents=contents):
                self.mark_verified_now()
                result = self.read(self.root / "security-results/SAMPLE-001.json")
                result["verification"]["results"] = contents
                self.store_result(result)
                before = (self.root / "security-results/SAMPLE-001.json").read_bytes()
                self.run_state("seal-verification", "--id", "SAMPLE-001", ok=False)
                self.assertEqual((self.root / "security-results/SAMPLE-001.json").read_bytes(), before)
        result = self.result()
        result["verification"]["verifiedAt"] = snapshot["capturedAt"]
        self.store_result(result)
        self.run_state("seal-verification", "--id", "SAMPLE-001", ok=False)

    def test_result_written_before_progress_blocks_query_and_sync(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        self.store_result(self.result())
        for command in ("query", "sync"):
            with self.subTest(command=command):
                before = self.tree()
                result = subprocess.run([sys.executable, "tools/sast_toolkit.py", command], cwd=self.root,
                                        capture_output=True, text=True,
                                        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("progress and result disagree", result.stdout + result.stderr)
                if command == "sync":
                    self.assert_business_unchanged(before)
                else:
                    self.assertEqual(self.tree(), before)

    def test_provisional_progress_without_result_remains_usable(self):
        for command in ("query", "sync"):
            result = subprocess.run([sys.executable, "tools/sast_toolkit.py", command], cwd=self.root,
                                    capture_output=True, text=True,
                                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_gate_waits_for_cooperative_writer_and_init_does_not_deadlock(self):
        script = ("from pathlib import Path; from tools.sast_io import writer_lock; import sys; "
                  "\nwith writer_lock(Path('.')):\n print('locked',flush=True)\n sys.stdin.readline()\n")
        holder = subprocess.Popen([sys.executable, "-c", script], cwd=self.root, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        gate = None
        try:
            self.assertEqual(holder.stdout.readline().strip(), "locked")
            gate = subprocess.Popen([sys.executable, "tools/sast_toolkit.py", "gate"], cwd=self.root,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            with self.assertRaises(subprocess.TimeoutExpired):
                gate.communicate(timeout=0.5)
        finally:
            holder.communicate("release\n", timeout=5)
            if gate is not None:
                gate.communicate(timeout=5)
        result = subprocess.run([sys.executable, "tools/sast_toolkit.py", "init"], cwd=self.root,
                                capture_output=True, text=True, timeout=5)
        self.assertIn("GATE: BLOCKED", result.stdout)

    def test_malformed_checkpoint_phase_and_progress_types_return_json_error(self):
        self.run_state("checkpoint", "--id", "SAMPLE-001")
        path = self.root / "data/resume-state.json"
        original = self.read(path)
        import copy
        for field, value in (("phase", []), ("phase", {}), ("progress", {"workflowStatus": [], "conclusion": {}, "note": "x"})):
            state = copy.deepcopy(original)
            state["checkpoints"]["SAMPLE-001"][field] = value
            self.write(path, state)
            self.assertFalse(self.run_state("status", ok=False)["ok"])

    def test_input_gate_stays_usable_with_damaged_progress_and_refreshes_its_mirror(self):
        try:
            from .test_toolkit import ToolkitCase
        except ImportError:
            from test_toolkit import ToolkitCase
        fixture = ToolkitCase()
        fixture.setUp()
        try:
            fixture.ready_inputs()
            mirror = fixture.data / "input-validation.js"
            expected = mirror.read_bytes()
            mirror.write_text("stale input mirror")
            progress = fixture.data / "progress.json"
            progress.write_bytes(b'{"items":')
            result = fixture.run_tool("gate")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("GATE: READY", result.stdout)
            self.assertEqual(mirror.read_bytes(), expected)
            self.assertEqual(progress.read_bytes(), b'{"items":')
            self.assertNotEqual(fixture.run_tool("validate").returncode, 0)
        finally:
            fixture.tearDown()


if __name__ == "__main__":
    unittest.main()
