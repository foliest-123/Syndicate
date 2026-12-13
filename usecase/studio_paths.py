"""Where the Studio server keeps its files, and who may call it.

Locally nothing needs setting: files stay in the repository and only localhost may call.
In the cloud, set these environment variables (App Service: Configuration → App settings):

    STUDIO_STATE_DIR  folder for runs, approval receipts and offer files, e.g. /home/studio
                      (on App Service only /home survives restarts and redeploys)
    STUDIO_HOSTS      comma-separated host names allowed to call, e.g. myapp.azurewebsites.net
    HOST, PORT        address to listen on; App Service needs HOST=0.0.0.0 and sets PORT
"""

from __future__ import annotations

import os
from pathlib import Path

from usecase.run import ROOT

STATE = Path(os.environ.get("STUDIO_STATE_DIR", "").strip() or ROOT).resolve()
RUNS = STATE / "runs"
STUDIO_RUNS = RUNS / "studio"
OUTBOX = STATE / "outbox"
# The built React app; served by the API when present, so one web app hosts both
STATIC = ROOT / "frontend" / "roizor-studio" / "dist"

LOCAL_HOSTS = ("localhost", "127.0.0.1")
EXTRA_HOSTS = tuple(
    h.strip().lower()
    for h in os.environ.get("STUDIO_HOSTS", "").split(",")
    if h.strip()
)
ALLOWED_HOSTS = (*LOCAL_HOSTS, *EXTRA_HOSTS)
ORIGINS = {f"http://{host}:{port}" for host in LOCAL_HOSTS for port in (5173, 8000)} | {
    f"https://{host}" for host in EXTRA_HOSTS
}


def relative(path: Path) -> str:
    """A path for display: relative to the state folder, so server folders are not exposed."""
    try:
        return str(path.resolve().relative_to(STATE))
    except ValueError:
        return path.name
