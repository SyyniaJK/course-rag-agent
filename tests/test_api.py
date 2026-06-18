import json
import os
from pathlib import Path
from types import SimpleNamespace

os.environ["COURSE_RAG_DATA_DIR"] = "data/test"
os.environ["COURSE_RAG_DB"] = "data/test/test.db"
os.environ["COURSE_RAG_UPLOAD_DIR"] = "data/test/uploads"
os.environ["AI_API_KEY"] = ""
os.environ["DEEPSEEK_API_KEY"] = ""
os.environ["OPENAI_API_KEY"] = ""
os.environ["AI_INGEST_REWRITE"] = "false"

from fastapi.testclient import TestClient

from app.config import settings
from app import services
from app.main import app


client = TestClient(app)


def setup_module():
    db = Path("data/test/test.db")
    if db.exists():
        db.unlink()
    with client:
        client.get("/api/health")


def test_course_material_rag_wrongbook_scope_and_mock_exam():
    courses = client.get("/api/courses").json()
    assert len(courses) >= 6
    course_id = courses[0]["id"]

    created = client.post(
        "/api/courses",
        json={"name": "测试课程", "code": "TST", "term": "2026 Fall"},
    )
    assert created.status_code == 200
    new_course_id = created.json()["id"]

    upload = client.post(
        "/api/materials",
        data={"course_id": new_course_id, "source_type": "lecture"},
        files={"file": ("notes.md", b"# SVM\nSVM maximizes margin and can use kernel tricks.", "text/markdown")},
    )
    assert upload.status_code == 200
    assert upload.json()["chunk_count"] >= 1

    search = client.post("/api/search", json={"course_id": new_course_id, "query": "SVM margin"})
    assert search.status_code == 200
    assert search.json()[0]["original_filename"] == "notes.md"

    answer = client.post("/api/answer", json={"course_id": new_course_id, "question": "SVM margin 是什么？"})
    assert answer.status_code == 200
    assert answer.json()["wrongbook_prompt"]["should_ask"] is True

    wrong = client.post(
        "/api/wrong-questions",
        json={
            "course_id": new_course_id,
            "question": "SVM margin 是什么？",
            "correct_answer": "SVM maximizes margin.",
            "knowledge_points": "SVM margin",
        },
    )
    assert wrong.status_code == 200
    wrong_id = wrong.json()["id"]

    status = client.patch(f"/api/wrong-questions/{wrong_id}/status", json={"status": "mastered"})
    assert status.status_code == 200
    assert status.json()["status"] == "mastered"

    variants = client.post(
        "/api/wrong-questions/variants",
        json={"course_id": new_course_id, "wrong_question_id": wrong_id, "count": 2, "difficulty": "medium"},
    )
    assert variants.status_code == 200
    assert "变式题" in variants.json()["variants"]

    scope = client.post(
        "/api/exam-scope",
        json={"course_id": new_course_id, "topic": "SVM margin", "status": "required", "evidence": "lecture"},
    )
    assert scope.status_code == 200

    mock = client.post(
        "/api/mock-exams",
        json={"course_id": new_course_id, "format": "markdown", "question_count": 3, "total_points": 30},
    )
    assert mock.status_code == 200
    assert "模拟卷" in mock.json()["title"]

    archived = client.delete(f"/api/courses/{new_course_id}")
    assert archived.status_code == 200
    assert archived.json()["active"] in (0, False)


def test_openclaw_study_plan_disabled_records_run(monkeypatch):
    monkeypatch.setattr(settings, "openclaw_enabled", False)
    course_id = client.get("/api/courses").json()[0]["id"]

    response = client.post(
        "/api/openclaw/study-plan",
        json={"course_id": course_id, "horizon_days": 7, "focus": "准备第一章考试"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "disabled"
    assert payload["openclaw"]["enabled"] is False

    runs = client.get(f"/api/openclaw/runs?course_id={course_id}").json()
    assert runs[0]["status"] == "disabled"
    assert runs[0]["task_type"] == "study_plan"


def test_openclaw_study_plan_calls_cli_and_records_run(monkeypatch):
    monkeypatch.setattr(settings, "openclaw_enabled", True)
    monkeypatch.setattr(settings, "openclaw_bin", "openclaw")
    monkeypatch.setattr(settings, "openclaw_timeout_seconds", 120)
    captured = {}

    def fake_run(command, capture_output, text, timeout):
        captured["command"] = command
        captured["capture_output"] = capture_output
        captured["text"] = text
        captured["timeout"] = timeout
        return SimpleNamespace(
            returncode=0,
            stdout='{"message": "## 复习目标判断\\nOpenClaw 已生成复习计划。"}',
            stderr="",
        )

    monkeypatch.setattr(services.subprocess, "run", fake_run)
    course_id = client.get("/api/courses").json()[0]["id"]

    response = client.post(
        "/api/openclaw/study-plan",
        json={"course_id": course_id, "horizon_days": 7, "focus": "准备第一章考试"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ready"
    assert "OpenClaw 已生成复习计划" in payload["plan"]
    assert captured["command"][:3] == ["openclaw", "agent", "--local"]
    assert "--json" in captured["command"]
    assert "--session-key" in captured["command"]
    assert f"course-rag-{course_id}" in captured["command"]

    runs = client.get(f"/api/openclaw/runs?course_id={course_id}").json()
    assert runs[0]["status"] == "ready"
    assert "OpenClaw 已生成复习计划" in runs[0]["response"]
    assert runs[0]["steps"]
    assert runs[0]["session_key"] == f"course-rag-{course_id}"
    assert runs[0]["duration_ms"] >= 0
    assert runs[0]["usage"]["total_tokens"] > 0

    audit = client.get(f"/api/openclaw/audit?course_id={course_id}").json()
    assert audit[0]["id"] == runs[0]["id"]
    detail = client.get(f"/api/openclaw/runs/{runs[0]['id']}").json()
    assert detail["steps"][0]["label"]


def test_openclaw_study_plan_extracts_payload_text_and_repairs_mojibake(monkeypatch):
    monkeypatch.setattr(settings, "openclaw_enabled", True)
    captured = {}

    def fake_run(command, capture_output, text, timeout):
        captured["command"] = command
        return SimpleNamespace(
            returncode=0,
            stdout='{"payloads":[{"text":"# OpenClaw 璺ㄦā鍧楀涔犺鍒掞細"}]}',
            stderr="",
        )

    monkeypatch.setattr(services.subprocess, "run", fake_run)
    course_id = client.get("/api/courses").json()[0]["id"]

    response = client.post(
        "/api/openclaw/study-plan",
        json={"course_id": course_id, "horizon_days": 7, "focus": "整理计算机网络第一章"},
    )

    assert response.status_code == 200
    assert response.json()["plan"] == "# OpenClaw 跨模块复习计划："


def test_library_batch_upload_chapters_tags_graph_report_and_dispatch():
    created = client.post(
        "/api/courses",
        json={"name": "资料库测试课程", "code": "LIB", "term": "2026 Fall"},
    )
    assert created.status_code == 200
    course_id = created.json()["id"]

    chapter = client.post("/api/chapters", json={"course_id": course_id, "title": "第一章 网络概述"})
    assert chapter.status_code == 200
    chapter_id = chapter.json()["id"]

    tag = client.post("/api/tags", json={"course_id": course_id, "name": "高频考点", "color": "#245f93"})
    assert tag.status_code == 200
    tag_id = tag.json()["id"]

    batch = client.post(
        "/api/materials/batch",
        data={"course_id": course_id, "source_type": "lecture", "chapter_id": chapter_id, "tag_ids": str(tag_id)},
        files=[
            ("files", ("cn-ch1.md", b"# CN\nLayering and packet switching.", "text/markdown")),
            ("files", ("bad.exe", b"bad", "application/octet-stream")),
        ],
    )
    assert batch.status_code == 200
    payload = batch.json()
    assert payload["ready"] == 1
    assert payload["error"] == 1
    material_id = payload["results"][0]["material"]["id"]

    materials = client.get(f"/api/materials?course_id={course_id}&tag_id={tag_id}").json()
    assert len(materials) == 1
    assert materials[0]["chapter_id"] == chapter_id
    assert materials[0]["tags"][0]["name"] == "高频考点"
    preview = client.get(f"/api/materials/{material_id}/preview")
    assert preview.status_code == 200
    assert preview.json()["preview_type"] == "markdown"
    assert "Layering" in preview.json()["content"]

    updated = client.patch(
        f"/api/materials/{material_id}",
        json={"notes": "老师重点讲过", "tag_ids": [tag_id]},
    )
    assert updated.status_code == 200
    assert updated.json()["notes"] == "老师重点讲过"

    tree = client.get(f"/api/library/tree?course_id={course_id}")
    assert tree.status_code == 200
    assert tree.json()["chapters"][0]["title"] == "第一章 网络概述"

    graph = client.get(f"/api/library/graph?course_id={course_id}")
    assert graph.status_code == 200
    assert any(node["type"] == "material" for node in graph.json()["nodes"])

    dispatch = client.post("/api/agent/dispatch", json={"course_id": course_id, "message": "查看资料库"})
    assert dispatch.status_code == 200
    assert dispatch.json()["module"] == "library"

    report = client.get(f"/api/course-report?course_id={course_id}")
    assert report.status_code == 200
    assert "资料库测试课程 课程报告" in report.json()["markdown"]

    deleted = client.delete(f"/api/materials/{material_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.post("/api/search", json={"course_id": course_id, "query": "Layering"}).json() == []


def test_material_preview_rejects_non_txt_md():
    created = client.post("/api/courses", json={"name": "预览限制测试课程", "code": "PVW"})
    course_id = created.json()["id"]
    upload = client.post(
        "/api/materials",
        data={"course_id": course_id, "source_type": "lecture"},
        files={"file": ("formula.tex", b"\\section{A}", "text/plain")},
    )
    assert upload.status_code == 200
    response = client.get(f"/api/materials/{upload.json()['id']}/preview")
    assert response.status_code == 415


def test_rag_citations_include_chunk_highlights_and_chunk_detail():
    created = client.post("/api/courses", json={"name": "Citation Course", "code": "CIT"})
    course_id = created.json()["id"]
    upload = client.post(
        "/api/materials",
        data={"course_id": course_id, "source_type": "lecture"},
        files={"file": ("citation.md", b"# TCP\nTCP congestion control uses slow start.", "text/markdown")},
    )
    assert upload.status_code == 200

    answer = client.post("/api/answer", json={"course_id": course_id, "question": "TCP congestion control"})
    assert answer.status_code == 200
    citation = answer.json()["citations"][0]
    assert citation["chunk_id"] > 0
    assert citation["material_id"] == upload.json()["id"]
    assert "congestion" in [item.lower() for item in citation["highlights"]]

    chunk = client.get(f"/api/chunks/{citation['chunk_id']}")
    assert chunk.status_code == 200
    assert chunk.json()["original_filename"] == "citation.md"
    assert client.get("/api/chunks/999999999").status_code == 404


def test_material_quality_check_reports_poor_short_unclassified_material():
    created = client.post("/api/courses", json={"name": "Quality Course", "code": "QLT"})
    course_id = created.json()["id"]
    upload = client.post(
        "/api/materials",
        data={"course_id": course_id, "source_type": "lecture"},
        files={"file": ("tiny.md", b"tiny", "text/markdown")},
    )
    assert upload.status_code == 200
    material_id = upload.json()["id"]

    report = client.post(f"/api/materials/{material_id}/quality-check")
    assert report.status_code == 200
    payload = report.json()
    assert payload["score"] < 80
    assert payload["status"] in {"warning", "poor"}
    assert payload["issues"]

    reports = client.get(f"/api/materials/{material_id}/quality-reports")
    assert reports.status_code == 200
    assert reports.json()[0]["id"] == payload["id"]

    library = client.get(f"/api/library/quality?course_id={course_id}")
    assert library.status_code == 200
    assert library.json()[0]["material_id"] == material_id


def test_agent_dispatch_persists_course_chat_usage_and_clear():
    course_a = client.post("/api/courses", json={"name": "Agent Chat A", "code": "ACA"}).json()
    course_b = client.post("/api/courses", json={"name": "Agent Chat B", "code": "ACB"}).json()

    response = client.post(
        "/api/agent/dispatch",
        json={"course_id": course_a["id"], "message": "What is this course about?"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["usage"]["total_tokens"] > 0
    assert payload["usage"]["estimated"] is True

    messages_a = client.get(f"/api/agent/messages?course_id={course_a['id']}").json()
    assert [item["role"] for item in messages_a] == ["user", "agent"]
    assert messages_a[1]["usage"]["total_tokens"] == payload["usage"]["total_tokens"]

    messages_b = client.get(f"/api/agent/messages?course_id={course_b['id']}").json()
    assert messages_b == []

    cleared = client.post("/api/agent/messages/clear", json={"course_id": course_a["id"]})
    assert cleared.status_code == 200
    assert cleared.json()["cleared"] == 2
    assert client.get(f"/api/agent/messages?course_id={course_a['id']}").json() == []


def test_exam_calendar_openclaw_tasks_and_replan(monkeypatch):
    monkeypatch.setattr(settings, "openclaw_enabled", True)
    monkeypatch.setattr(settings, "openclaw_bin", "openclaw")
    captured = {"calls": []}

    review_course = client.post("/api/courses", json={"name": "日历复习课程", "code": "CAL"}).json()
    red_course = client.post("/api/courses", json={"name": "红课测试", "code": "RED"}).json()
    client.post(
        "/api/materials",
        data={"course_id": review_course["id"], "source_type": "lecture"},
        files={"file": ("calendar.md", b"# Calendar\nReview transactions.", "text/markdown")},
    )
    client.put(
        f"/api/exam-schedules/{review_course['id']}",
        json={"exam_at": "2026-06-10T09:00", "location": "A101", "notes": "闭卷", "review_enabled": True},
    )
    client.put(
        f"/api/exam-schedules/{red_course['id']}",
        json={"exam_at": "2026-06-09T09:00", "location": "B202", "notes": "红课", "review_enabled": False},
    )

    def fake_run(command, capture_output, text, timeout):
        captured["calls"].append(command)
        if len(captured["calls"]) == 1:
            stdout = json_calendar_payload(
                review_course["id"],
                "2026-06-06",
                "morning",
                "复习事务基础",
            )
        else:
            stdout = json_calendar_payload(
                review_course["id"],
                "2026-06-07",
                "afternoon",
                "重排未完成任务",
            )
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    monkeypatch.setattr(services.subprocess, "run", fake_run)

    response = client.post("/api/openclaw/exam-calendar", json={"focus": "生成总复习日历", "replan": False})
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ready"
    assert payload["tasks"][0]["title"] == "复习事务基础"
    assert captured["calls"][0][:3] == ["openclaw", "agent", "--local"]
    prompt = captured["calls"][0][captured["calls"][0].index("--message") + 1]
    assert "日历复习课程" in prompt
    assert "红课测试" not in prompt

    task_id = payload["tasks"][0]["id"]
    done = client.patch(f"/api/study-tasks/{task_id}", json={"status": "done"})
    assert done.status_code == 200
    assert done.json()["status"] == "done"

    replanned = client.post("/api/openclaw/exam-calendar", json={"focus": "重排未完成计划", "replan": True})
    assert replanned.status_code == 200
    titles = {task["title"]: task["status"] for task in replanned.json()["tasks"]}
    assert titles["复习事务基础"] == "done"
    assert titles["重排未完成任务"] == "pending"


def test_openclaw_daily_plan_saves_markdown_and_keeps_task_status(monkeypatch):
    monkeypatch.setattr(settings, "openclaw_enabled", True)
    monkeypatch.setattr(settings, "openclaw_bin", "openclaw")
    captured = {"calls": []}

    course = client.post("/api/courses", json={"name": "Daily Plan Course", "code": "DPC"}).json()
    client.post(
        "/api/materials",
        data={"course_id": course["id"], "source_type": "lecture"},
        files={"file": ("daily.md", b"# Daily\nMorning review.", "text/markdown")},
    )
    client.put(
        f"/api/exam-schedules/{course['id']}",
        json={"exam_at": "2026-06-12T09:00", "location": "C303", "notes": "daily", "review_enabled": True},
    )

    def fake_run(command, capture_output, text, timeout):
        captured["calls"].append(command)
        if len(captured["calls"]) == 1:
            return SimpleNamespace(
                returncode=0,
                stdout=json_calendar_payload(course["id"], "2026-06-08", "morning", "Review daily basics"),
                stderr="",
            )
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"message": "## Morning\n- Review daily.md\n\n## Afternoon\n- Practice\n\n## Evening\n- Summarize"}),
            stderr="",
        )

    monkeypatch.setattr(services.subprocess, "run", fake_run)

    calendar = client.post("/api/openclaw/exam-calendar", json={"focus": "daily calendar", "replan": False}).json()
    task = calendar["tasks"][0]
    done = client.patch(f"/api/study-tasks/{task['id']}", json={"status": "done"}).json()
    assert done["status"] == "done"

    response = client.post(
        "/api/openclaw/daily-plan",
        json={"calendar_id": calendar["calendar"]["id"], "plan_date": "2026-06-08", "focus": "detail the day"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ready"
    assert "## Morning" in payload["markdown"]
    assert payload["usage"]["total_tokens"] > 0
    assert payload["usage"]["estimated"] is True

    prompt = captured["calls"][1][captured["calls"][1].index("--message") + 1]
    assert "Review daily basics" in prompt
    assert "上午、下午、晚上" in prompt

    plans = client.get(f"/api/daily-study-plans?calendar_id={calendar['calendar']['id']}&plan_date=2026-06-08").json()
    assert plans[0]["status"] == "ready"
    assert client.get(f"/api/study-tasks?calendar_id={calendar['calendar']['id']}").json()[0]["status"] == "done"


def json_calendar_payload(course_id: int, task_date: str, slot: str, title: str) -> str:
    inner = {
        "summary_markdown": "# 全局复习计划\nOpenClaw 已编排。",
        "tasks": [
            {
                "date": task_date,
                "slot": slot,
                "course_id": course_id,
                "title": title,
                "detail": "依据 calendar.md",
            }
        ],
    }
    return json.dumps({"message": json.dumps(inner, ensure_ascii=False)}, ensure_ascii=False)
