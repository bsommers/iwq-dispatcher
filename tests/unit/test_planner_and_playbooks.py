"""Unit tests for DispatchPlanner, TOML playbook generation, slug safety, and no shell=True."""

import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from iwq_dispatcher.models import ToolCoordinate, sanitize_slug  # noqa: E402
from iwq_dispatcher.planner import DispatchPlanner  # noqa: E402
from iwq_dispatcher.registry import ToolRegistryClient  # noqa: E402


class _FakeRegistry(ToolRegistryClient):
    def __init__(self, available: set[str] | None = None) -> None:
        super().__init__()
        self._avail = available if available is not None else {
            "bilterm", "cvm", "darkos", "mad", "mads", "prov-vm", "buildwatch"
        }

    def resolve_tool(self, name: str) -> ToolCoordinate:
        is_av = name in self._avail
        return ToolCoordinate(
            name=name,
            available=is_av,
            executable=f"/usr/local/bin/{name}" if is_av else "",
            local_path=f"~/src/{name}" if is_av else "",
            source="fake",
        )


class PlannerAndPlaybooksTest(unittest.TestCase):
    def test_slug_sanitization(self) -> None:
        self.assertEqual(sanitize_slug("My Cool Idea! v2"), "my-cool-idea-v2")
        self.assertEqual(sanitize_slug("///..."), "idea-work")
        self.assertLessEqual(len(sanitize_slug("a" * 200)), 63)

    def test_all_profiles_and_valid_toml_playbook(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            planner = DispatchPlanner(registry=_FakeRegistry(), projects_root=Path(tmp))
            profiles = ("darkos-cvm", "bilterm-claude", "bilterm-agy", "mad-routed", "devvm", "om1-remote")
            for prof in profiles:
                idea = {
                    "idea_id": f"idea-20261219-{prof}",
                    "title": f"Test {prof}; rm -rf /",
                    "spec_markdown": "Spec body",
                    "target_profile": prof,
                    "tags": ["freebsd"] if prof == "devvm" else [],
                    "capabilities_required": [],
                }
                plan = planner.build_plan(idea, worker_id="w-test", lease_epoch=2)
                self.assertEqual(plan.profile, prof)
                self.assertTrue(plan.command_argv)
                parsed = tomllib.loads(plan.bilterm_playbook_toml)
                self.assertIn("steps", parsed)
                self.assertGreaterEqual(len(parsed["steps"]), 5)

    def test_auto_profile_routing_tags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            planner = DispatchPlanner(registry=_FakeRegistry(), projects_root=Path(tmp))
            om1 = planner.build_plan(
                {"idea_id": "idea-1", "title": "Heavy Linux", "target_profile": "auto", "tags": ["om1"]},
                worker_id="w1",
                lease_epoch=1,
            )
            self.assertEqual(om1.profile, "om1-remote")
            self.assertEqual(om1.substrate, "om1-ssh")

            win = planner.build_plan(
                {"idea_id": "idea-2", "title": "Win Driver", "target_profile": "auto", "tags": ["windows"]},
                worker_id="w1",
                lease_epoch=1,
            )
            self.assertEqual(win.profile, "devvm")
            self.assertIn("win11-dev", win.command_argv)

    def test_no_shell_true_in_source(self) -> None:
        for py in (ROOT / "src").rglob("*.py"):
            self.assertNotIn("shell=True", py.read_text(encoding="utf-8"), f"shell=True forbidden in {py}")


if __name__ == "__main__":
    unittest.main()
