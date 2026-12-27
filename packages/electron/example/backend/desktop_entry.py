"""The backend of the example: `desktop_entry.py VERSION`."""
from pathlib import Path
import sys

from fastapi import APIRouter
from freemocap_sdk.desktop import run_desktop_server
from freemocap_sdk.server import create_app

router = APIRouter()


@router.get("/status")
def status() -> dict[str, bool]:
    return {"ready": True}


if __name__ == "__main__":
    ui = Path(__file__).parent / "ui"  # `npm run bundle` puts the built page here. In development it comes from Vite.
    app = create_app(title="FreeMoCap SDK example", version=sys.argv[1], routers=[router], ui_folder=ui if ui.is_dir() else None)
    run_desktop_server(app, port=17853)
