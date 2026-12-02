"""Start/recover the saved QLever graph: python -m functions.qlever.setup_graph."""

import json
from functions.qlever.qlever_runtime import QLeverRuntime

if __name__ == "__main__":
    print("Preparing the writable graph (Docker required).", flush=True)
    print(json.dumps(QLeverRuntime().initialize(), indent=2))
