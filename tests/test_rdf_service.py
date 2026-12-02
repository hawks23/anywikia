"""Check export job coordination without Docker or live graph writes."""

import json
from pathlib import Path
import tempfile
from threading import Event, Lock, Thread
import unittest
from unittest.mock import Mock, patch

from functions.rdf import rdf_service


class ExportJobTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runtime = Mock(spec=rdf_service.QLeverRuntime, root=Path(directory.name))
        self.threads = []
        for name, value in [
            ("runtime", self.runtime), ("_job", None), ("_job_lock", Lock()),
        ]:
            patcher = patch.object(rdf_service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        cache_patch = patch.object(rdf_service, "invalidate_name_cache")
        self.cache = cache_patch.start()
        self.addCleanup(cache_patch.stop)

    def start_thread(self, **kwargs):
        thread = Thread(**kwargs)
        self.threads.append(thread)
        return thread

    def wait_for_worker(self):
        for thread in self.threads:
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive(), "Export worker did not finish")

    def test_running_job_blocks_second_export_then_records_completion(self):
        started, finish = Event(), Event()

        def rebuild(progress):
            progress("Building test index")
            started.set()
            if not finish.wait(timeout=5):
                raise RuntimeError("Test worker timed out")
            return {"triples": 42}

        self.runtime.rebuild.side_effect = rebuild
        with patch.object(rdf_service, "Thread", side_effect=self.start_thread):
            try:
                rdf_service.export_graph(True)
                self.assertTrue(started.wait(timeout=5))
                self.assertEqual(rdf_service.read_export_status()["status"], "running")
                with self.assertRaisesRegex(ValueError, "already running"):
                    rdf_service.export_graph(True)
            finally:
                finish.set()
                self.wait_for_worker()
        self.assertEqual(rdf_service.read_export_status()["status"], "complete")
        self.assertEqual(rdf_service.read_export_status()["triples"], 42)
        saved = json.loads((self.runtime.root / "rebuild-job.json").read_text())
        self.assertEqual(saved, rdf_service.read_export_status())
        self.assertFalse(rdf_service._job_lock.locked())
        self.cache.assert_called_once()

    def test_failed_rebuild_records_error_and_releases_job_slot(self):
        self.runtime.rebuild.side_effect = RuntimeError("Build failed")
        with patch.object(rdf_service, "Thread", side_effect=self.start_thread):
            rdf_service.export_graph(True)
            self.wait_for_worker()
        self.assertEqual(rdf_service.read_export_status(), {
            "status": "failed", "message": "Build failed",
        })
        self.assertFalse(rdf_service._job_lock.locked())
        self.cache.assert_not_called()

    def test_failed_thread_start_releases_job_slot(self):
        with patch.object(rdf_service, "Thread") as thread:
            thread.return_value.start.side_effect = RuntimeError("Cannot start")
            with self.assertRaisesRegex(RuntimeError, "Cannot start"):
                rdf_service.export_graph(True)
        self.assertFalse(rdf_service._job_lock.locked())
        self.assertEqual(rdf_service.read_export_status()["status"], "failed")
        self.runtime.rebuild.assert_not_called()

    def test_unconfirmed_export_never_starts(self):
        with self.assertRaisesRegex(ValueError, "Confirm"):
            rdf_service.export_graph(False)
        self.runtime.assert_ready.assert_not_called()
        self.assertFalse(rdf_service._job_lock.locked())

    def test_saved_running_job_is_reported_as_interrupted_after_restart(self):
        path = self.runtime.root / "rebuild-job.json"
        path.write_text(json.dumps({"status": "running", "message": "Switching"}))
        self.assertEqual(rdf_service.read_export_status()["status"], "interrupted")
        # Reading status is not a recovery operation and must not rewrite the file.
        self.assertEqual(json.loads(path.read_text())["status"], "running")
