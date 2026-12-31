import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import ask, brief
from .graph import extract_edges
from .ingest import MAX_BYTES
from .model import ChatModel
from .profiles import PROFILES
from .store import Store

STATIC = Path(__file__).parent / "static"
DEMO = Path(__file__).parent / "demo"


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    profile: str = Field(min_length=1, max_length=40)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    session: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    graph: bool = True


class DateRange(BaseModel):
    start: date
    end: date


def required_text(value, label):
    if not value.strip():
        raise HTTPException(422, f"{label}不能为空。")
    return value.strip()


def get_project(request, identifier):
    store = request.app.state.store
    project = store.project(identifier)
    if not project:
        raise HTTPException(404, "找不到该知识库。")
    return store, project


def get_profile(key):
    template = PROFILES.get(key)
    if template is None:
        raise HTTPException(422, "请选择已配置的知识库场景。")
    return template


def create_app(db_path: Path | None = None, model: ChatModel | None = None, *, read_env=True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(db_path or Path(os.environ.get("LABTRACE_DB", "data/labtrace.sqlite3")))
        app.state.model = model or (ChatModel.from_env() if read_env else None)
        app.state.model_extract = read_env and os.environ.get("LABTRACE_MODEL_EXTRACT") == "1"
        yield

    app = FastAPI(title="LabTrace 研迹", version="0.1.0", lifespan=lifespan)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/profiles")
    def profiles(request: Request):
        return {"model": request.app.state.model is not None, "profiles": {
            key: {"name": value.name, "questions": value.questions, "report_title": value.report_title,
                  "relations": value.relations,
                  "demo_available": any((DEMO / key).glob("*.md"))}
            for key, value in PROFILES.items()
        }}

    @app.get("/api/projects")
    def projects(request: Request):
        return request.app.state.store.projects()

    @app.post("/api/projects", status_code=201)
    def create_project(payload: NewProject, request: Request):
        name = required_text(payload.name, "知识库名称")
        get_profile(payload.profile)
        return request.app.state.store.create_project(name, payload.profile)

    @app.post("/api/demo/{profile}", status_code=201)
    def demo(profile: str, request: Request):
        store = request.app.state.store
        template = get_profile(profile)
        files = sorted((DEMO / profile).glob("*.md"))
        if not files:
            raise HTTPException(404, "该场景还没有示例资料。")
        project = store.create_project(f"{template.name}示例", profile)
        for file in files:
            store.import_document(project["id"], file.name, file.read_bytes(),
                                  lambda passages: extract_edges(passages, template))
        return project

    @app.get("/api/projects/{identifier}/documents")
    def documents(identifier: str, request: Request):
        store, _ = get_project(request, identifier)
        return store.documents(identifier)

    @app.post("/api/projects/{identifier}/documents", status_code=201)
    def upload(identifier: str, file: UploadFile, request: Request):
        store, project = get_project(request, identifier)
        template = PROFILES[project["profile"]]
        model = request.app.state.model if request.app.state.model_extract else None
        try:
            return store.import_document(identifier, file.filename or "", file.file.read(MAX_BYTES + 1),
                                         lambda passages: extract_edges(passages, template, model))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/projects/{identifier}/evidence/{passage}")
    def evidence(identifier: str, passage: int, request: Request):
        store, _ = get_project(request, identifier)
        source = store.evidence(identifier, passage)
        if source is None:
            raise HTTPException(404, "找不到该原文。")
        return source

    @app.get("/api/projects/{identifier}/documents/{document}/passages")
    def document_passages(identifier: str, document: int, request: Request,
                          q: str = Query("", max_length=200), after: int = Query(0, ge=0),
                          anchor: int | None = Query(None, gt=0), limit: int = Query(20, ge=1, le=100)):
        store, _ = get_project(request, identifier)
        if anchor is not None and (q.strip() or after):
            raise HTTPException(422, "定位原文时，请单独提供引用编号。")
        result = store.document_page(identifier, document, q.strip(), after, anchor, limit)
        if result is None:
            raise HTTPException(404, "找不到该资料或原文。")
        return result

    @app.get("/api/projects/{identifier}/relations")
    def relations(identifier: str, request: Request, q: str = Query("", max_length=200),
                  relation: str = Query("", max_length=40), offset: int = Query(0, ge=0),
                  limit: int = Query(20, ge=1, le=100)):
        store, _ = get_project(request, identifier)
        return store.relations(identifier, q.strip(), relation, offset, limit)

    @app.post("/api/projects/{identifier}/ask")
    def question(identifier: str, payload: Question, request: Request):
        store, _ = get_project(request, identifier)
        text = required_text(payload.question, "问题")
        history = store.history(identifier, payload.session) if payload.session else []
        if history is None:
            raise HTTPException(404, "找不到该会话，可以开始新对话。")
        response = ask(store, identifier, text, history, graph=payload.graph, model=request.app.state.model)
        session = store.record(identifier, payload.session, text, response)
        return {**response, "session": session}

    @app.get("/api/projects/{identifier}/sessions/{session}")
    def conversation(identifier: str, session: str, request: Request):
        store, _ = get_project(request, identifier)
        history = store.history(identifier, session)
        if history is None:
            raise HTTPException(404, "找不到该会话。")
        return history

    @app.post("/api/projects/{identifier}/brief")
    def report(identifier: str, payload: DateRange, request: Request):
        store, project = get_project(request, identifier)
        if payload.start > payload.end:
            raise HTTPException(422, "开始日期须早于或等于结束日期。")
        return brief(store, identifier, PROFILES[project["profile"]], payload.start, payload.end,
                     model=request.app.state.model)

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="web")
    return app


app = create_app()
