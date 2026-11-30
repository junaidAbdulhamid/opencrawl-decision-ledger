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


if __name__ == "__main__":
    unittest.main()
