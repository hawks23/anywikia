"""Search, inspect and save keyboard facts in QLever."""

import json
from functions.api.api_models import ChangeRequest
from functions.qlever.qlever_runtime import atomic_json
from functions.rdf.rdf_edit import add_statement_to_graph, build_reviewed_graph
from functions.rdf.rdf_read import inspect_entity, property_uri, read_statement_records, search_entities
from functions.rdf.rdf_verification import (
    describe_save_result, graph_version, operation_was_applied, serialize_update_triples,
)


class RDFStore:
    """Read keyboard facts and apply each confirmed save once."""

    def __init__(self, runtime):
        self.runtime = runtime

    def inspect(self, qid):
        """Read the stored facts for one keyboard."""
        return inspect_entity(self.runtime, qid)

    def search(self, text):
        """Find entities by name, alias or ID."""
        return search_entities(self.runtime, text)

    def save(self, payload):
        """Validate -> read -> prepare/recover -> apply -> verify.

        The lock covers the entire sequence. A retry reuses its journaled RDF
        changes instead of allocating fresh entity or statement IDs.
        """
        request = ChangeRequest.model_validate(payload)
        if request.confirmed is not True:
            raise ValueError("Confirm the changes before saving.")

        with self.runtime.exclusive():
            self.runtime.assert_ready()
            graph = self.runtime.snapshot()
            operation = self.load_or_prepare_operation(graph, request)

            if operation_was_applied(graph, request.request_id):
                return describe_save_result(graph, operation, already_applied=True)
            if graph_version(graph) != operation["revision"]:
                raise ValueError(
                    "The graph changed during an uncertain save. Inspect it before starting a new request."
                )
            return self.apply_and_verify_operation(operation)

    def load_or_prepare_operation(self, graph, request):
        """Reuse a matching journal, or build and persist exact changes before writing.

        The JSON journal lives in .anywikia/operations/<request_id>.json.
        Its format stays stable so requests can be retried after a restart.
        """
        path = self.runtime.root / "operations" / (request.request_id + ".json")
        if path.exists():
            operation = json.loads(path.read_text(encoding="utf-8"))
            if operation["request"] != request.model_dump():
                raise ValueError(
                    "This request ID belongs to different changes. Retry the original request."
                )
            return operation

        proposed, qid, summary = build_reviewed_graph(graph, request, request.request_id)
        current_triples = set(graph)
        proposed_triples = set(proposed)
        additions = proposed_triples - current_triples
        deletions = current_triples - proposed_triples
        operation = {
            "request": request.model_dump(),
            "target": qid,
            "revision": graph_version(graph),
            "summary": summary,
            "additions": serialize_update_triples(additions),
            "deletions": serialize_update_triples(deletions),
        }
        atomic_json(path, operation)
        return operation

    def apply_and_verify_operation(self, operation):
        """Send one update, then inspect the graph even if the response was lost.

        Called by save() while the writer lock is held. An HTTP exception does
        not prove the update failed: the graph marker tells us whether it applied.
        """
        query = (
            f"DELETE {{ {operation['deletions']} }} "
            f"INSERT {{ {operation['additions']} }} WHERE {{ }}"
        )
        try:
            self.runtime.update(query)
        except Exception:
            # Keep going: QLever may have saved the update before the connection failed.
            pass
        try:
            after = self.runtime.snapshot()
        except Exception as error:
            raise RuntimeError(
                "Cannot verify the save. Retry the same request ID and body."
            ) from error
        if not operation_was_applied(after, operation["request"]["request_id"]):
            raise RuntimeError(
                "Update status uncertain. Retry the same request ID and body."
            )
        return describe_save_result(after, operation)
