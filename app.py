"""Relay HTTP boundary. Run with python app.py after building the frontend."""
import os
import secrets
from sqlalchemy.exc import SQLAlchemyError
import threading
from typing import Literal
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

import pipeline as crm

DIST = Path(__file__).parent / "frontend" / "dist"
basic = HTTPBasic(auto_error=False)


def operator(credentials: HTTPBasicCredentials | None = Depends(basic)):
    password = os.getenv("RELAY_PASSWORD")
    if password and (not credentials or credentials.username != "operator" or
                     not secrets.compare_digest(credentials.password.encode(), password.encode())):
        raise HTTPException(401, "Operator login required", headers={"WWW-Authenticate": "Basic"})
    return "operator"


@asynccontextmanager
async def lifespan(app):
    crm.setup()
    stop = threading.Event()
    thread = threading.Thread(target=crm.worker, args=(stop,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=10)


app = FastAPI(title="Relay CRM", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def boundaries(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if (not size.isdigit() or len(size) > 5 or not 0 < int(size) <= 16384 or
                request.headers.get("content-type", "").split(";")[0] != "application/json"):
            return JSONResponse({"error": "Expected JSON up to 16 KB"}, 400)
    response = await call_next(request)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(crm.Problem)
async def domain_error(request, exc):
    return JSONResponse({"error": str(exc)}, exc.code)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"error": "Invalid request fields"}, 400)


@app.exception_handler(SQLAlchemyError)
async def unavailable(request, exc):
    return JSONResponse({"error": "Database unavailable. Retry later."}, 503)


class Lead(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    name: str
    email: str
    message: str
    budget: int
    days: int
    consent: bool


class Reservation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    slot: str | None = None
    previous: str | None = None
    unsubscribe: bool = False


class EditLead(Lead):
    stage: Literal["Keep", "Automatic", "Qualified", "Review", "Nurture"] = "Keep"
    revision: str


class MoveBooking(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    slot: str
    previous: str


class Workspace(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    name: str


@app.get("/api/workspaces")
def workspaces(owner: str = Depends(operator)):
    return crm.run("GET", "/api/workspaces", owner=owner)


@app.post("/api/workspaces")
def create_workspace(workspace: Workspace, owner: str = Depends(operator)):
    return crm.run("POST", "/api/workspaces", workspace.model_dump(), owner=owner)


@app.get("/api/crm")
def dashboard(workspace: int | None = None, owner: str = Depends(operator)):
    return crm.run("GET", "/api/crm", workspace=workspace, owner=owner)


@app.post("/api/leads")
def intake(lead: Lead, workspace: int | None = None, owner: str = Depends(operator)):
    return crm.run("POST", "/api/leads", lead.model_dump(), workspace=workspace, owner=owner)


@app.post("/api/leads/{lead_id}")
def edit(lead_id: int, lead: EditLead, workspace: int | None = None, owner: str = Depends(operator)):
    return crm.run("POST", f"/api/leads/{lead_id}", lead.model_dump(), workspace=workspace, owner=owner)


@app.post("/api/leads/{lead_id}/reschedule")
def reschedule(lead_id: int, action: MoveBooking, workspace: int | None = None, owner: str = Depends(operator)):
    return crm.run("POST", f"/api/leads/{lead_id}/reschedule", action.model_dump(), workspace=workspace, owner=owner)


@app.get("/api/meet/{token}")
def availability(token: str):
    return crm.run("GET", "/api/meet/" + token)


@app.post("/api/meet/{token}")
def reserve(token: str, action: Reservation):
    return crm.run("POST", "/api/meet/" + token, action.model_dump())


@app.get("/", include_in_schema=False, dependencies=[Depends(operator)])
@app.get("/meet/{token}", include_in_schema=False)
def frontend():
    if not (DIST / "index.html").exists():
        raise HTTPException(503, "Run npm run build in frontend first.")
    return FileResponse(DIST / "index.html")


app.mount("/assets", StaticFiles(directory=DIST / "assets", check_dir=False), name="assets")

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=crm.PORT, access_log=False, proxy_headers=False)
