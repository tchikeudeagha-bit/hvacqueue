from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .db import get_today_queue, import_csv, init_db, log_touch

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Queue Machine")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse(url="/today", status_code=303)


@app.get("/import")
def import_page(request: Request):
    return templates.TemplateResponse(
        "import.html",
        {"request": request, "result": None, "error": None},
    )


@app.post("/import")
async def import_post(request: Request, file: UploadFile = File(...)):
    try:
        content = await file.read()
        result = import_csv(file.filename or "uploaded.csv", content)
        return templates.TemplateResponse(
            "import.html",
            {"request": request, "result": result, "error": None},
        )
    except Exception as exc:  # noqa: BLE001
        return templates.TemplateResponse(
            "import.html",
            {"request": request, "result": None, "error": str(exc)},
            status_code=400,
        )


@app.get("/today")
def today_page(request: Request):
    queue = get_today_queue()
    return templates.TemplateResponse(
        "today.html",
        {"request": request, "queue": queue, "error": None},
    )


@app.post("/touch/{action_id}")
def touch_post(
    request: Request,
    action_id: int,
    touch_type: str = Form("call"),
    outcome: str = Form("no_answer"),
    notes: str = Form(""),
):
    _ = request
    log_touch(
        action_id=action_id,
        touch_type=touch_type,
        outcome=outcome,
        notes=notes.strip() or None,
        created_by="ui",
    )
    return RedirectResponse(url="/today", status_code=303)
