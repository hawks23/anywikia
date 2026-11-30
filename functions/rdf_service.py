"""Application entry points for graph review, writes and background rebuild jobs."""

import json
from threading import Lock, Thread

from functions.qlever_runtime import QLeverRuntime, atomic_json
from functions.rdf_models import property_catalog
from functions.rdf_store import RDFStore
from functions.similar_names import invalidate_name_cache

runtime = QLeverRuntime()
store = RDFStore(runtime)
_job_lock = Lock()
_job = None


def status():
    """Report graph readiness and the latest rebuild job for the browser."""
    ready, message = False, ""
    try:
        runtime.assert_ready()
        ready = True
    except Exception as error:
        message = str(error)
    job = _job
    if job is None and (runtime.root / "rebuild-job.json").exists():
        job = json.loads(
            (runtime.root / "rebuild-job.json").read_text(encoding="utf-8")
        )
        if job["status"] == "running":
            job = {
                "status": "interrupted",
                "message": "Rebuild was interrupted. Run python -m functions.setup_graph to recover before editing.",
            }
    return {
        "ready": ready,
        "message": message,
        "endpoint": runtime.endpoint,
        "properties": property_catalog(),
        "rebuild": job,
    }


def export_graph(confirmed):
    """Start one background export/rebuild job after explicit confirmation."""
    global _job
    if confirmed is not True:
        raise ValueError("Confirm the RDF export and index rebuild first.")
    runtime.assert_ready()
    if not _job_lock.acquire(blocking=False):
        raise ValueError("An index rebuild is already running.")

    def progress(message):
        global _job
        _job = {"status": "running", "message": message}
        atomic_json(runtime.root / "rebuild-job.json", _job)

    def run():
        global _job
        try:
            result = runtime.rebuild(progress)
            invalidate_name_cache()
            _job = {
                "status": "complete",
                "message": "RDF exported and keyboards index rebuilt and verified.",
                **result,
            }
        except Exception as error:
            _job = {"status": "failed", "message": str(error)}
        finally:
            try:
                atomic_json(runtime.root / "rebuild-job.json", _job)
            finally:
                _job_lock.release()

    try:
        progress("Preparing rebuild")
        Thread(target=run, daemon=True, name="anywikia-rebuild").start()
    except Exception:
        _job = {"status": "failed", "message": "Could not start rebuild."}
        _job_lock.release()
        raise
    return dict(_job)
