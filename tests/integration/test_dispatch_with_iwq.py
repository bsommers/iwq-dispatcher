"""Integration tests wiring dispatcher directly to sibling iwq queue."""

import sys
import tempfile
import threading
import unittest
from pathlib import Path

DISP_ROOT = Path(__file__).resolve().parents[2]
IWQ_SRC = DISP_ROOT.parent / "iwq" / "src"
sys.path.insert(0, str(DISP_ROOT / "src"))
if IWQ_SRC.is_dir():
    sys.path.insert(0, str(IWQ_SRC))

from iwq.httpd import create_server  # noqa: E402
from iwq.store import IdeaStore  # noqa: E402
from iwq_dispatcher.engine import DispatcherEngine  # noqa: E402
from iwq_dispatcher.iwq_client import HttpIwqClient  # noqa: E402
from iwq_dispatcher.planner import DispatchPlanner  # noqa: E402


class DispatchWithIwqIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "integ.db"
        self.srv = create_server(bind="127.0.0.1:0", db_path=self.db_path)
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()
        self.store = IdeaStore(self.db_path)

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        self.th.join(timeout=3)
        self.tmp.cleanup()

    def test_end_to_end_enqueue_dispatch_complete(self) -> None:
        item, _ = self.store.enqueue(
            title="Integration Build Idea",
            spec_markdown="Build a verified integration test project.",
            priority=95,
            target_profile="darkos-cvm",
        )
        client = HttpIwqClient(base_url=f"http://127.0.0.1:{self.port}")
        planner = DispatchPlanner(projects_root=Path(self.tmp.name) / "projects")
        engine = DispatcherEngine(
            client=client,
            planner=planner,
            tracker_root=Path(self.tmp.name) / "tracker",
        )

        outcome = engine.run_once(worker_id="integ-w1", dry_run=True)
        self.assertTrue(outcome["dispatched"])
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["idea"]["status"], "completed")

        updated = self.store.get_idea(item.idea_id)
        self.assertEqual(updated.status, "completed")
        self.assertEqual(updated.lease_epoch, 1)
        events = [e.event_type for e in self.store.list_events(idea_id=item.idea_id)]
        self.assertIn("claimed", events)
        self.assertIn("phase_changed", events)
        self.assertIn("completed", events)
        self.assertTrue((Path(self.tmp.name) / "tracker" / ".tracker" / "events.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
