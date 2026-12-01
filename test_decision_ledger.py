import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from decision_ledger import resolve

HERE = Path(__file__).resolve().parent
FIXTURE = json.loads((HERE / "passages.json").read_text(encoding="utf-8"))


def local(rows):
    return resolve(rows, "northstar-api", "local", "http-port")


class LedgerTests(unittest.TestCase):
    def test_current_same_for_unsorted_input(self):
        a = local(FIXTURE)
        self.assertEqual(a, local(list(reversed(FIXTURE))))
        self.assertEqual(a["current"]["value"], "8100")
        self.assertEqual([r["kind"] for r in a["ignored_mentions"]], ["quotation", "proposal"])
        self.assertEqual(a["revision_chain"][0]["old"]["id"], "synthetic-p1")

    def test_environment_isolated(self):
        r = resolve(FIXTURE, "northstar-api", "staging", "http-port")
        self.assertEqual(r["current"]["value"], "8000")
        self.assertEqual(r["revision_chain"], [])

    def test_missing_older_evidence_abstains(self):
        a = local(FIXTURE[1:])
        self.assertEqual(a["status"], "ambiguous")
        self.assertEqual(a["unresolved_revisions"][0]["reason"], "missing predecessor")

    def test_competing_revision_abstains(self):
        branch = dict(FIXTURE[1], id="branch", value="8300", time="2026-10-05T12:00:00Z")
        r = local(FIXTURE + [branch])
        self.assertEqual(r["status"], "ambiguous")
        self.assertIsNone(r["current"])
        self.assertIn("competing", r["unresolved_revisions"][0]["reason"])
        self.assertEqual([p["id"] for p in r["candidates"]], ["synthetic-p2", "branch"])
        self.assertEqual(r["unresolved_revisions"][0]["related_revision_ids"], ["synthetic-p2", "branch"])

    def test_competing_branch_descendants_are_retained(self):
        branch = dict(FIXTURE[1], id="branch", value="8300", time="2026-10-05T12:00:00Z")
        leaf = dict(branch, id="branch-tip", value="8400", previous_value="8300", replaces="branch",
                    time="2026-10-06T12:00:00Z")
        items = FIXTURE + [branch, leaf]
        r = local(items)
        self.assertEqual(r, local(list(reversed(items))))
        self.assertEqual(r["status"], "ambiguous")
        self.assertEqual([p["id"] for p in r["candidates"]], ["synthetic-p2", "branch-tip"])
        self.assertEqual(len(r["unresolved_revisions"]), 1)

    def test_fractional_seconds_order_and_explicit_offset(self):
        first = dict(FIXTURE[0], time="2026-10-01T12:00:00.1Z")
        revised = dict(FIXTURE[1], time="2026-10-01T13:00:00.100001+01:00")
        self.assertEqual(local([first, revised])["current"]["id"], "synthetic-p2")
        for invalid in ("2026-10-01T12:00:00.1000001Z", "2026-10-01T12:00:00+00:60",
                        "2026-10-01T12:00:00+01:00:30"):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "timezone"):
                local([dict(first, time=invalid)])

    def test_independent_unlinked_decisions_abstain(self):
        another = dict(FIXTURE[0], id="new", value="8300")
        r = local(FIXTURE + [another])
        self.assertEqual(r["status"], "ambiguous")
        self.assertEqual(len(r["candidates"]), 2)

    def test_other_scope_cannot_be_revision_predecessor(self):
        a = local(FIXTURE + [dict(FIXTURE[1], id="cross", replaces="synthetic-p5")])
        self.assertIn("different", a["unresolved_revisions"][0]["reason"])

    def test_same_instant_across_offsets_is_not_older(self):
        items = [FIXTURE[0], dict(FIXTURE[1], time="2026-10-01T13:00:00+01:00")]
        a = local(items)
        self.assertIn("strictly older", a["unresolved_revisions"][0]["reason"])

    def test_multi_revision_reconstructs_oldest_first(self):
        latest = dict(FIXTURE[1], id="final", value="8300", time="2026-10-06T12:00:00Z",
                      replaces="synthetic-p2", previous_value="8100")
        a = local(FIXTURE + [latest])
        self.assertEqual(a["current"]["id"], "final")
        self.assertEqual([p["old"]["value"] for p in a["revision_chain"]], ["8000", "8100"])

    def test_mismatched_predecessor_value_abstains(self):
        a = local([FIXTURE[0], dict(FIXTURE[1], previous_value="9999")])
        self.assertIn("does not match", a["unresolved_revisions"][0]["reason"])

    def test_only_mentions_returns_unknown(self):
        self.assertEqual(local(FIXTURE[2:])["status"], "unknown")

    def test_invalid_id_timezone_and_kind(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            local(FIXTURE + [FIXTURE[0]])
        with self.assertRaisesRegex(ValueError, "timezone"):
            local([dict(FIXTURE[0], time="2026-10-01T12:00:00")])
        with self.assertRaisesRegex(ValueError, "unknown passage kind"):
            local([dict(FIXTURE[0], kind="latest")])

    def test_cli_default_and_json_error(self):
        cmd = [sys.executable, str(HERE / "decision_ledger.py"), str(HERE / "passages.json"),
               "--repo", "northstar-api", "--scope", "local", "--key", "http-port"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, (HERE / "demo.txt").read_text(encoding="utf-8"))
        self.assertEqual(json.loads(subprocess.run(cmd+["--json"], capture_output=True, text=True).stdout)
                         ["current"]["id"], "synthetic-p2")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "bad.json"
            f.write_text("not json")
            cmd[2] = str(f)
            bad = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(bad.returncode, 2)
            self.assertIn("Invalid input:", bad.stderr)
            duplicate = json.dumps([FIXTURE[0]]).replace('"scope": "local"', '"scope": "staging", "scope": "local"')
            self.assertNotEqual(duplicate, json.dumps([FIXTURE[0]]))
            f.write_text(duplicate, encoding="utf-8")
            bad = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(bad.returncode, 2)
            self.assertIn("duplicate JSON key: 'scope'", bad.stderr)

    def test_cli_invalid_json_constants_even_in_ignored_metadata(self):
        cmd = [sys.executable, str(HERE / "decision_ledger.py"), "FIXTURE", "--repo", "northstar-api",
               "--scope", "local", "--key", "http-port", "--json"]
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "bad.json"
            cmd[2] = str(f)
            for constant in ("NaN", "Infinity", "-Infinity"):
                with self.subTest(constant=constant):
                    f.write_text(json.dumps([dict(FIXTURE[0], metadata={"number": "constant"})])
                                 .replace('"constant"', constant), encoding="utf-8")
                    bad = subprocess.run(cmd, capture_output=True, text=True)
                    self.assertEqual(bad.returncode, 2)
                    self.assertEqual(bad.stdout, "")
                    self.assertIn(f"nonstandard JSON constant: {constant}", bad.stderr)

    def test_cli_invalid_unicode_and_excessive_json_depth(self):
        cmd = [sys.executable, str(HERE / "decision_ledger.py"), "FIXTURE", "--repo", "northstar-api",
               "--scope", "local", "--key", "http-port", "--json"]
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "bad.json"
            cmd[2] = str(f)
            for body, message in ((json.dumps([dict(FIXTURE[0], text="\ud800")]), "unpaired Unicode surrogate"),
                                  ("[" * 2000 + "]" * 2000, "Invalid input:")):
                f.write_text(body, encoding="utf-8")
                bad = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(bad.returncode, 2, bad.stderr)
                self.assertEqual(bad.stdout, "")
                self.assertIn(message, bad.stderr)
                self.assertNotIn("Traceback", bad.stderr)


if __name__ == "__main__":
    unittest.main()
