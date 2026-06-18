from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Any, Literal


SourceType = Literal["lecture", "homework", "past_exam", "solution", "required_scope", "excluded_scope", "other"]
WrongStatus = Literal["unmastered", "reviewing", "mastered"]
ScopeStatus = Literal["required", "excluded"]
MockExamFormat = Literal["markdown", "latex"]
StudySlot = Literal["morning", "afternoon", "evening"]
StudyTaskStatus = Literal["pending", "done"]


class CourseCreate(BaseModel):
    name: str = Field(min_length=1)
    code: str | None = None
    term: str | None = None
    description: str | None = None


class CourseUpdate(BaseModel):
    name: str | None = None
    code: str | None = None
    term: str | None = None
    description: str | None = None
    active: bool | None = None


class SearchRequest(BaseModel):
    course_id: int
    query: str = Field(min_length=1)
    source_types: list[str] = Field(default_factory=list)
    top_k: int = Field(default=6, ge=1, le=20)


class AnswerRequest(BaseModel):
    course_id: int
    question: str = Field(min_length=1)
    source_types: list[str] = Field(default_factory=list)


class WrongQuestionCreate(BaseModel):
    course_id: int
    question: str = Field(min_length=1)
    student_answer: str | None = None
    correct_answer: str | None = None
    explanation: str | None = None
    knowledge_points: str | None = None
    error_reason: str | None = None
    source: str | None = None


class WrongQuestionUpdate(BaseModel):
    question: str | None = None
    student_answer: str | None = None
    correct_answer: str | None = None
    explanation: str | None = None
    knowledge_points: str | None = None
    error_reason: str | None = None
    status: WrongStatus | None = None
    source: str | None = None


class StatusUpdate(BaseModel):
    status: WrongStatus


class VariantRequest(BaseModel):
    course_id: int
    wrong_question_id: int
    count: int = Field(default=3, ge=1, le=10)
    difficulty: str = "medium"


class ScopeUpsert(BaseModel):
    course_id: int
    topic: str = Field(min_length=1)
    status: ScopeStatus
    evidence: str | None = None
    notes: str | None = None


class MockExamRequest(BaseModel):
    course_id: int
    title: str | None = None
    format: MockExamFormat = "markdown"
    total_points: int = Field(default=100, ge=10, le=200)
    duration_minutes: int = Field(default=120, ge=30, le=300)
    question_count: int = Field(default=8, ge=3, le=30)
    difficulty: str = "medium"
    constraints: dict[str, Any] = Field(default_factory=dict)


class OpenClawStudyPlanRequest(BaseModel):
    course_id: int
    horizon_days: int = Field(default=7, ge=1, le=60)
    focus: str = Field(default="期末复习", min_length=1, max_length=500)


class OpenClawExamCalendarRequest(BaseModel):
    focus: str = Field(default="期末复习总规划", min_length=1, max_length=500)
    replan: bool = False


class MaterialUpdate(BaseModel):
    source_type: SourceType | None = None
    chapter_id: int | None = None
    notes: str | None = None
    tag_ids: list[int] | None = None


class ChapterCreate(BaseModel):
    course_id: int
    title: str = Field(min_length=1)
    parent_id: int | None = None
    sort_order: int = 0


class ChapterUpdate(BaseModel):
    title: str | None = None
    parent_id: int | None = None
    sort_order: int | None = None


class TagCreate(BaseModel):
    course_id: int
    name: str = Field(min_length=1)
    color: str = "#1f7a62"


class TagUpdate(BaseModel):
    name: str | None = None
    color: str | None = None


class AgentDispatchRequest(BaseModel):
    message: str = Field(min_length=1)
    course_id: int | None = None


class AgentMessagesClearRequest(BaseModel):
    course_id: int | None = None


class ExamScheduleUpdate(BaseModel):
    exam_at: str | None = None
    location: str | None = None
    notes: str | None = None
    review_enabled: bool = True


class StudyTaskUpdate(BaseModel):
    status: StudyTaskStatus | None = None
    title: str | None = None
    detail: str | None = None


class OpenClawDailyPlanRequest(BaseModel):
    calendar_id: int
    plan_date: str = Field(min_length=10, max_length=10)
    focus: str = Field(default="细化今天的复习安排", min_length=1, max_length=500)
