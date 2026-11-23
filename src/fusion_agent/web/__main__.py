from __future__ import annotations

import os
import sys

from fusion_agent.config import ConfigError
from fusion_agent.web.wsgi import create


def _start_mock() -> None:
    """--mock: run the invented ERP inside this process and point the agent at it.
    Turns on the confirm-before-act demo. Nothing here can reach the real ERP."""
    import threading

    from werkzeug.serving import make_server

    from fusion_agent.mock_erp.app import create_app as create_mock

    server = make_server("127.0.0.1", 0, create_mock(), threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ["ERP_BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
    os.environ["ERP_ALLOW_INSECURE_HTTP"] = "1"
    os.environ["ENABLE_WRITE_TOOLS"] = "1"
    print("MOCK MODE: invented students, nothing touches the real Fusion.")
    print("Sign in with token  token-alice  (or token-bob).")


def main() -> int:
    if "--mock" in sys.argv[1:]:
        _start_mock()
    try:
        app = create()
    except ConfigError as exc:
        print(f"Config problem: {exc}")
        return 2
    host = os.environ.get("WEB_HOST", "127.0.0.1")
    port = int(os.environ.get("WEB_PORT", "8000"))
    if host not in {"127.0.0.1", "localhost", "::1"}:
        print("WARNING: listening beyond this computer. The token travels in a header on every "
              "request, so this must sit behind HTTPS (a reverse proxy) and use a production "
              "server (see docs/RUNBOOK.md).")
    print(f"Fusion agent on http://{host}:{port}")
    app.run(host=host, port=port, threaded=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
