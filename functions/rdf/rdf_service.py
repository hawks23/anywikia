"""Shared graph objects, status reporting and the export background job.

The web server uses the shared store to save reviewed facts. For exports,
export_graph starts a worker that calls runtime.rebuild and reports progress
through the /status endpoint.
"""

import json
from threading import Lock, Thread

from functions.qlever.qlever_runtime import QLeverRuntime, atomic_json
from functions.rdf.rdf_models import property_catalog
from functions.rdf.rdf_store import RDFStore
from functions.match.similar_names import invalidate_name_cache

# One shared runtime/store pair belongs to the single web-server process.
runtime = QLeverRuntime()
store = RDFStore(runtime)
_job_lock = Lock()
_job = None


def status():
    """Return runtime readiness, supported properties and the latest export state."""
    ready, message = False, ""
    try:
        runtime.assert_ready()
        ready = True
    except Exception as error:
        message = str(error)
    return {
        "ready": ready,
        "message": message,
        "endpoint": runtime.endpoint,
        "properties": property_catalog(),
        "rebuild": read_export_status(),
    }


def read_export_status():
    """Read this process's job, or report a saved running job as interrupted."""
    if _job is not None:
        return _job
    path = runtime.root / "rebuild-job.json"
    if not path.exists():
        return None
    job = json.loads(path.read_text(encoding="utf-8"))
    if job["status"] == "running":
        return {
            "status": "interrupted",
            "message": "Rebuild was interrupted. Run python -m functions.qlever.setup_graph to recover before editing.",
        }
    return job


def export_graph(confirmed):
    """Check confirmation, reserve the job slot and start one background worker.

    Return without waiting for rebuilding. The browser polls /status for progress.
    The worker releases the job lock when it finishes or fails.
    """
    global _job
    if confirmed is not True:
        raise ValueError("Confirm the RDF export and index rebuild first.")
    runtime.assert_ready()
    if not _job_lock.acquire(blocking=False):
        raise ValueError("An index rebuild is already running.")
    try:
        update_export_progress("Preparing rebuild")
        Thread(target=run_export_job, daemon=True, name="anywikia-rebuild").start()
    except Exception:
        _job = {"status": "failed", "message": "Could not start rebuild."}
        _job_lock.release()
        raise
    return dict(_job)


def update_export_progress(message):
    """Publish a progress message in memory and on disk for /status."""
    global _job
    _job = {"status": "running", "message": message}
    atomic_json(runtime.root / "rebuild-job.json", _job)


def run_export_job():
    """Rebuild, record success/failure, and always release the reserved job slot.

    Started only by export_graph after it acquires _job_lock. runtime.rebuild
    owns the separate graph writer lock and the index verification/rollback.
    """
    global _job
    try:
        result = runtime.rebuild(update_export_progress)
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
