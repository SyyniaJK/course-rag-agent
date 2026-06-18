from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db import init_db
from app.schemas import (
    AgentDispatchRequest,
    AgentMessagesClearRequest,
    AnswerRequest,
    ChapterCreate,
    ChapterUpdate,
    CourseCreate,
    CourseUpdate,
    ExamScheduleUpdate,
    MaterialUpdate,
    MockExamRequest,
    OpenClawDailyPlanRequest,
    OpenClawExamCalendarRequest,
    OpenClawStudyPlanRequest,
    ScopeUpsert,
    SearchRequest,
    StatusUpdate,
    StudyTaskUpdate,
    TagCreate,
    TagUpdate,
    VariantRequest,
    WrongQuestionCreate,
    WrongQuestionUpdate,
)
from app import services


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Course RAG Learning Companion", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse("static/index.html")


@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "ocr": False,
        "ai": {
            "enabled": bool(settings.ai_api_key),
            "provider": settings.ai_provider,
            "model": settings.ai_model,
            "base_url": settings.ai_base_url,
            "ingest_rewrite": settings.ai_ingest_rewrite,
            "token_budget": settings.ai_token_budget,
        },
        "openclaw": {
            "enabled": settings.openclaw_enabled,
            "bin": settings.openclaw_bin,
            "timeout_seconds": settings.openclaw_timeout_seconds,
            "token_budget": settings.openclaw_token_budget,
        },
    }


@app.get("/api/courses")
def list_courses(include_inactive: bool = False) -> list[dict]:
    return services.list_courses(include_inactive)


@app.post("/api/courses")
def create_course(payload: CourseCreate) -> dict:
    return services.create_course(payload)


@app.patch("/api/courses/{course_id}")
def update_course(course_id: int, payload: CourseUpdate) -> dict:
    return services.update_course(course_id, payload)


@app.delete("/api/courses/{course_id}")
def archive_course(course_id: int) -> dict:
    return services.archive_course(course_id)


def parse_tag_ids(value: str | None) -> list[int]:
    if not value:
        return []
    return [int(item) for item in value.split(",") if item.strip()]


@app.get("/api/materials")
def list_materials(
    course_id: int | None = None,
    source_type: str | None = None,
    chapter_id: int | None = None,
    tag_id: int | None = None,
    query: str | None = None,
) -> list[dict]:
    return services.list_materials(course_id, source_type, chapter_id, tag_id, query)


@app.post("/api/materials")
async def ingest_material(
    course_id: int = Form(...),
    source_type: str = Form(...),
    chapter_id: int | None = Form(None),
    notes: str | None = Form(None),
    tag_ids: str | None = Form(None),
    file: UploadFile = File(...),
) -> dict:
    return await services.ingest_material_file(course_id, source_type, file, chapter_id, notes, parse_tag_ids(tag_ids))


@app.post("/api/materials/batch")
async def ingest_materials_batch(
    course_id: int = Form(...),
    source_type: str = Form(...),
    chapter_id: int | None = Form(None),
    notes: str | None = Form(None),
    tag_ids: str | None = Form(None),
    files: list[UploadFile] = File(...),
) -> dict:
    return await services.ingest_materials_batch(course_id, source_type, files, chapter_id, notes, parse_tag_ids(tag_ids))


@app.patch("/api/materials/{material_id}")
def update_material(material_id: int, payload: MaterialUpdate) -> dict:
    return services.update_material(material_id, payload)


@app.delete("/api/materials/{material_id}")
def delete_material(material_id: int) -> dict:
    return services.delete_material(material_id)


@app.get("/api/materials/{material_id}/preview")
def get_material_preview(material_id: int) -> dict:
    return services.get_material_preview(material_id)


@app.post("/api/materials/{material_id}/quality-check")
async def check_material_quality(material_id: int) -> dict:
    return await services.check_material_quality(material_id)


@app.get("/api/materials/{material_id}/quality-reports")
def list_material_quality_reports(material_id: int) -> list[dict]:
    return services.list_material_quality_reports(material_id)


@app.get("/api/chapters")
def list_chapters(course_id: int) -> list[dict]:
    return services.list_chapters(course_id)


@app.post("/api/chapters")
def create_chapter(payload: ChapterCreate) -> dict:
    return services.create_chapter(payload)


@app.patch("/api/chapters/{chapter_id}")
def update_chapter(chapter_id: int, payload: ChapterUpdate) -> dict:
    return services.update_chapter(chapter_id, payload)


@app.delete("/api/chapters/{chapter_id}")
def delete_chapter(chapter_id: int) -> dict:
    return services.delete_chapter(chapter_id)


@app.get("/api/tags")
def list_tags(course_id: int) -> list[dict]:
    return services.list_tags(course_id)


@app.post("/api/tags")
def create_tag(payload: TagCreate) -> dict:
    return services.create_tag(payload)


@app.patch("/api/tags/{tag_id}")
def update_tag(tag_id: int, payload: TagUpdate) -> dict:
    return services.update_tag(tag_id, payload)


@app.delete("/api/tags/{tag_id}")
def delete_tag(tag_id: int) -> dict:
    return services.delete_tag(tag_id)


@app.get("/api/library/tree")
def get_library_tree(course_id: int) -> dict:
    return services.get_library_tree(course_id)


@app.get("/api/library/graph")
def get_library_graph(course_id: int) -> dict:
    return services.get_library_graph(course_id)


@app.get("/api/library/quality")
def list_library_quality(course_id: int) -> list[dict]:
    return services.list_library_quality(course_id)


@app.post("/api/search")
def search_knowledge(payload: SearchRequest) -> list[dict]:
    return services.search_knowledge(payload.course_id, payload.query, payload.source_types, payload.top_k)


@app.get("/api/chunks/{chunk_id}")
def get_chunk(chunk_id: int) -> dict:
    return services.get_chunk(chunk_id)


@app.post("/api/answer")
async def answer_question(payload: AnswerRequest) -> dict:
    return await services.answer_question(payload.course_id, payload.question, payload.source_types)


@app.get("/api/wrong-questions")
def list_wrong_questions(course_id: int | None = None, status: str | None = None) -> list[dict]:
    return services.list_wrong_questions(course_id, status)


@app.post("/api/wrong-questions")
async def add_wrong_question(payload: WrongQuestionCreate) -> dict:
    return await services.add_wrong_question(payload)


@app.patch("/api/wrong-questions/{wrong_question_id}")
def update_wrong_question(wrong_question_id: int, payload: WrongQuestionUpdate) -> dict:
    return services.update_wrong_question(wrong_question_id, payload)


@app.patch("/api/wrong-questions/{wrong_question_id}/status")
def mark_wrong_question_status(wrong_question_id: int, payload: StatusUpdate) -> dict:
    return services.update_wrong_question(wrong_question_id, WrongQuestionUpdate(status=payload.status))


@app.delete("/api/wrong-questions/{wrong_question_id}")
def delete_wrong_question(wrong_question_id: int) -> dict:
    return services.delete_wrong_question(wrong_question_id)


@app.post("/api/wrong-questions/variants")
async def generate_variant_questions(payload: VariantRequest) -> dict:
    return await services.generate_variant_questions(
        payload.course_id, payload.wrong_question_id, payload.count, payload.difficulty
    )


@app.get("/api/exam-scope")
def list_exam_scope(course_id: int, status: str | None = None) -> list[dict]:
    return services.list_exam_scope(course_id, status)


@app.post("/api/exam-scope")
def upsert_exam_scope(payload: ScopeUpsert) -> dict:
    return services.upsert_exam_scope(payload)


@app.delete("/api/exam-scope/{scope_id}")
def delete_exam_scope(scope_id: int) -> dict:
    return services.delete_exam_scope(scope_id)


@app.get("/api/mock-exams")
def list_mock_exams(course_id: int | None = None) -> list[dict]:
    return services.list_mock_exams(course_id)


@app.post("/api/mock-exams")
async def generate_mock_exam(payload: MockExamRequest) -> dict:
    return await services.generate_mock_exam(payload)


@app.get("/api/openclaw/runs")
def list_openclaw_runs(course_id: int | None = None, limit: int = 10) -> list[dict]:
    return services.list_openclaw_runs(course_id, limit)


@app.get("/api/openclaw/audit")
def list_openclaw_audit(course_id: int | None = None, limit: int = 20) -> list[dict]:
    return services.list_openclaw_audit(course_id, limit)


@app.get("/api/openclaw/runs/{run_id}")
def get_openclaw_run(run_id: int) -> dict:
    return services.get_openclaw_run(run_id)


@app.post("/api/openclaw/study-plan")
async def generate_openclaw_study_plan(payload: OpenClawStudyPlanRequest) -> dict:
    return await services.generate_openclaw_study_plan(payload)


@app.get("/api/exam-schedules")
def list_exam_schedules() -> list[dict]:
    return services.list_exam_schedules()


@app.put("/api/exam-schedules/{course_id}")
def upsert_exam_schedule(course_id: int, payload: ExamScheduleUpdate) -> dict:
    return services.upsert_exam_schedule(course_id, payload)


@app.post("/api/openclaw/exam-calendar")
async def generate_openclaw_exam_calendar(payload: OpenClawExamCalendarRequest) -> dict:
    return await services.generate_openclaw_exam_calendar(payload)


@app.post("/api/openclaw/daily-plan")
async def generate_openclaw_daily_plan(payload: OpenClawDailyPlanRequest) -> dict:
    return await services.generate_openclaw_daily_plan(payload)


@app.get("/api/study-calendars/latest")
def get_latest_study_calendar() -> dict | None:
    return services.get_latest_study_calendar()


@app.get("/api/daily-study-plans")
def list_daily_study_plans(calendar_id: int, plan_date: str | None = None) -> list[dict]:
    return services.list_daily_study_plans(calendar_id, plan_date)


@app.get("/api/study-tasks")
def list_study_tasks(calendar_id: int | None = None) -> list[dict]:
    return services.list_study_tasks(calendar_id)


@app.patch("/api/study-tasks/{task_id}")
def update_study_task(task_id: int, payload: StudyTaskUpdate) -> dict:
    return services.update_study_task(task_id, payload)


@app.post("/api/agent/dispatch")
async def dispatch_agent(payload: AgentDispatchRequest) -> dict:
    return await services.dispatch_agent(payload)


@app.get("/api/agent/messages")
def list_agent_messages(course_id: int | None = None) -> list[dict]:
    return services.list_agent_messages(course_id)


@app.post("/api/agent/messages/clear")
def clear_agent_messages(payload: AgentMessagesClearRequest) -> dict:
    return services.clear_agent_messages(payload.course_id)


@app.get("/api/course-report")
def get_course_report(course_id: int) -> dict:
    return services.get_course_report(course_id)
