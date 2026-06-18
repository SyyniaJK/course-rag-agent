from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile

from app.config import settings
from app.db import connect, row_to_dict, rows_to_dicts
from app.llm import (
    build_usage,
    enrich_wrong_question_fields,
    generate_answer,
    generate_mock_exam_content,
    generate_variants,
    get_last_usage,
    rewrite_material_section_to_markdown,
    to_latex,
)
from app.parsers import ParseError, parse_file
from app.retrieval import chunk_text, normalize_text, score_chunks, tokenize
from app.schemas import (
    MockExamRequest,
    OpenClawDailyPlanRequest,
    OpenClawExamCalendarRequest,
    OpenClawStudyPlanRequest,
)


def get_course(course_id: int) -> dict:
    with connect() as conn:
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    course = row_to_dict(row)
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")
    return course


def list_courses(include_inactive: bool = False) -> list[dict]:
    sql = "SELECT * FROM courses"
    params: tuple = ()
    if not include_inactive:
        sql += " WHERE active = 1"
    sql += " ORDER BY active DESC, name"
    with connect() as conn:
        return rows_to_dicts(conn.execute(sql, params).fetchall())


def create_course(payload) -> dict:
    with connect() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO courses (name, code, term, description)
                VALUES (?, ?, ?, ?)
                """,
                (payload.name, payload.code, payload.term, payload.description),
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not create course: {exc}") from exc
        conn.commit()
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (cur.lastrowid,)).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


def update_course(course_id: int, payload) -> dict:
    get_course(course_id)
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return get_course(course_id)
    fields = [f"{key} = ?" for key in updates]
    values = list(updates.values()) + [course_id]
    with connect() as conn:
        conn.execute(
            f"UPDATE courses SET {', '.join(fields)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            values,
        )
        conn.commit()
    return get_course(course_id)


def archive_course(course_id: int) -> dict:
    return update_course(course_id, type("Payload", (), {"model_dump": lambda self, exclude_unset=True: {"active": False}})())


def token_usage(prompt: str | None, response: str | None, raw_usage: dict | None = None, budget_tokens: int | None = None) -> dict:
    return build_usage(prompt, response, raw_usage, budget_tokens)


def extract_usage_from_value(value: Any) -> dict | None:
    if isinstance(value, dict):
        if any(key in value for key in ("prompt_tokens", "completion_tokens", "total_tokens")):
            return {
                "prompt_tokens": value.get("prompt_tokens") or 0,
                "completion_tokens": value.get("completion_tokens") or 0,
                "total_tokens": value.get("total_tokens") or 0,
                "estimated": False,
            }
        for key in ("usage", "token_usage", "tokens"):
            found = extract_usage_from_value(value.get(key))
            if found:
                return found
        for child in value.values():
            found = extract_usage_from_value(child)
            if found:
                return found
    if isinstance(value, list):
        for child in value:
            found = extract_usage_from_value(child)
            if found:
                return found
    return None


def extract_openclaw_usage(stdout: str, prompt: str, response: str) -> dict:
    candidates: list[Any] = []
    for text in [stdout.strip(), response.strip()]:
        if not text:
            continue
        try:
            candidates.append(json.loads(text))
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", text, flags=re.S)
            if match:
                try:
                    candidates.append(json.loads(match.group(0)))
                except json.JSONDecodeError:
                    pass
    for candidate in candidates:
        raw_usage = extract_usage_from_value(candidate)
        if raw_usage:
            return token_usage(prompt, response, raw_usage, settings.openclaw_token_budget)
    return token_usage(prompt, response, None, settings.openclaw_token_budget)


async def ingest_material(course_id: int, source_type: str, file: UploadFile) -> dict:
    return await ingest_material_file(course_id, source_type, file)


async def ingest_material_file(
    course_id: int,
    source_type: str,
    file: UploadFile,
    chapter_id: int | None = None,
    notes: str | None = None,
    tag_ids: list[int] | None = None,
) -> dict:
    get_course(course_id)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".pdf", ".ppt", ".pptx", ".md", ".txt", ".tex"}:
        raise HTTPException(status_code=400, detail="Supported types: pdf, ppt, pptx, md, txt, tex")
    if chapter_id:
        get_chapter(chapter_id)
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    course_dir = settings.upload_dir / str(course_id)
    course_dir.mkdir(parents=True, exist_ok=True)
    stored_path = course_dir / stored_name
    with stored_path.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO materials
            (course_id, source_type, original_filename, stored_path, content_type, status, chapter_id, notes, updated_at)
            VALUES (?, ?, ?, ?, ?, 'processing', ?, ?, CURRENT_TIMESTAMP)
            """,
            (course_id, source_type, file.filename, str(stored_path), file.content_type, chapter_id, notes),
        )
        material_id = cur.lastrowid
        conn.commit()
    try:
        sections = parse_file(stored_path)
        chunk_index = 0
        with connect() as conn:
            for location, text in sections:
                prepared_text = await rewrite_material_section_to_markdown(
                    filename=file.filename or stored_name,
                    source_type=source_type,
                    location=location,
                    text=text,
                )
                for chunk in chunk_text(prepared_text):
                    clean = normalize_text(chunk)
                    if not clean:
                        continue
                    conn.execute(
                        """
                        INSERT INTO chunks (course_id, material_id, chunk_index, location, text, token_text)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (course_id, material_id, chunk_index, location, clean, " ".join(tokenize(clean))),
                    )
                    chunk_index += 1
            conn.execute(
                "UPDATE materials SET status = 'ready', error = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (material_id,),
            )
            conn.commit()
        if tag_ids is not None:
            set_material_tags(material_id, tag_ids)
    except ParseError as exc:
        with connect() as conn:
            conn.execute(
                "UPDATE materials SET status = 'error', error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (str(exc), material_id),
            )
            conn.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_material(material_id)


async def ingest_materials_batch(
    course_id: int,
    source_type: str,
    files: list[UploadFile],
    chapter_id: int | None = None,
    notes: str | None = None,
    tag_ids: list[int] | None = None,
) -> dict:
    get_course(course_id)
    results = []
    for file in files:
        try:
            material = await ingest_material_file(course_id, source_type, file, chapter_id, notes, tag_ids)
            results.append({"filename": file.filename, "status": "ready", "material": material, "error": None})
        except HTTPException as exc:
            results.append({"filename": file.filename, "status": "error", "material": None, "error": exc.detail})
    return {
        "course_id": course_id,
        "total": len(results),
        "ready": sum(1 for item in results if item["status"] == "ready"),
        "error": sum(1 for item in results if item["status"] == "error"),
        "results": results,
    }


def get_material(material_id: int) -> dict:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT m.*, c.name AS course_name, cp.title AS chapter_title, COUNT(ch.id) AS chunk_count
            FROM materials m
            JOIN courses c ON c.id = m.course_id
            LEFT JOIN chapters cp ON cp.id = m.chapter_id
            LEFT JOIN chunks ch ON ch.material_id = m.id
            WHERE m.id = ?
            GROUP BY m.id
            """,
            (material_id,),
        ).fetchone()
    material = row_to_dict(row)
    if not material:
        raise HTTPException(status_code=404, detail="Material not found")
    material["tags"] = list_material_tags(material_id)
    return material


def list_materials(
    course_id: int | None = None,
    source_type: str | None = None,
    chapter_id: int | None = None,
    tag_id: int | None = None,
    query: str | None = None,
) -> list[dict]:
    params: list = []
    clauses = []
    if course_id:
        clauses.append("m.course_id = ?")
        params.append(course_id)
    if source_type:
        clauses.append("m.source_type = ?")
        params.append(source_type)
    if chapter_id is not None:
        clauses.append("m.chapter_id = ?")
        params.append(chapter_id)
    if tag_id:
        clauses.append("EXISTS (SELECT 1 FROM material_tags mt WHERE mt.material_id = m.id AND mt.tag_id = ?)")
        params.append(tag_id)
    if query:
        clauses.append("(m.original_filename LIKE ? OR COALESCE(m.notes, '') LIKE ?)")
        params.extend([f"%{query}%", f"%{query}%"])
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with connect() as conn:
        rows = rows_to_dicts(
            conn.execute(
                f"""
                SELECT m.*, c.name AS course_name, cp.title AS chapter_title, COUNT(ch.id) AS chunk_count
                FROM materials m
                JOIN courses c ON c.id = m.course_id
                LEFT JOIN chapters cp ON cp.id = m.chapter_id
                LEFT JOIN chunks ch ON ch.material_id = m.id
                {where}
                GROUP BY m.id
                ORDER BY m.created_at DESC
                """,
                params,
            ).fetchall()
        )
    for item in rows:
        item["tags"] = list_material_tags(item["id"])
    return rows


def update_material(material_id: int, payload) -> dict:
    material = get_material(material_id)
    updates = payload.model_dump(exclude_unset=True)
    tag_ids = updates.pop("tag_ids", None)
    if updates:
        if updates.get("chapter_id"):
            get_chapter(updates["chapter_id"])
        fields = [f"{key} = ?" for key in updates]
        values = list(updates.values()) + [material_id]
        with connect() as conn:
            conn.execute(
                f"UPDATE materials SET {', '.join(fields)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                values,
            )
            conn.commit()
    if tag_ids is not None:
        set_material_tags(material_id, tag_ids)
    return get_material(material_id)


def delete_material(material_id: int) -> dict:
    material = get_material(material_id)
    with connect() as conn:
        conn.execute("DELETE FROM materials WHERE id = ?", (material_id,))
        conn.commit()
    stored_path = material.get("stored_path")
    if stored_path:
        try:
            Path(stored_path).unlink(missing_ok=True)
        except OSError:
            pass
    return {"deleted": True, "item": material}


def get_material_preview(material_id: int) -> dict:
    material = get_material(material_id)
    path = Path(material["stored_path"])
    suffix = path.suffix.lower()
    if suffix not in {".txt", ".md"}:
        raise HTTPException(status_code=415, detail="Only txt and md materials can be previewed directly")
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stored material file not found")
    content = None
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            content = path.read_text(encoding=encoding)
            break
        except UnicodeDecodeError:
            continue
    if content is None:
        raise HTTPException(status_code=422, detail="Could not decode text material")
    return {
        "material": material,
        "preview_type": "markdown" if suffix == ".md" else "text",
        "content": content[:200_000],
        "truncated": len(content) > 200_000,
    }


def list_material_chunks(material_id: int) -> list[dict]:
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                """
                SELECT *
                FROM chunks
                WHERE material_id = ?
                ORDER BY chunk_index
                """,
                (material_id,),
            ).fetchall()
        )


def detect_material_quality(material: dict, chunks: list[dict]) -> dict:
    issues: list[str] = []
    suggestions: list[str] = []
    score = 100
    texts = [chunk["text"] for chunk in chunks]
    joined = "\n".join(texts)
    if material["status"] != "ready":
        issues.append(f"资料状态为 {material['status']}，可能没有成功入库。")
        suggestions.append("重新上传或检查解析错误信息。")
        score -= 35
    if not chunks:
        issues.append("没有生成任何知识库 chunk，RAG 无法检索这份资料。")
        suggestions.append("如果是扫描版 PDF，请先转成可复制文本或 Markdown。")
        score -= 45
    else:
        avg_len = sum(len(text) for text in texts) / len(texts)
        if avg_len < 80:
            issues.append("chunk 平均长度偏短，可能是解析断裂或内容过少。")
            suggestions.append("检查原文件是否只有目录、页眉页脚或碎片化文本。")
            score -= 15
        if len(chunks) == 1 and len(joined) < 500:
            issues.append("资料总文本过短，对问答支撑有限。")
            suggestions.append("补充完整课件、讲义或题目解析。")
            score -= 15
    if joined:
        weird_count = len(re.findall(r"[�\ue000-\uf8ff]|閿|鐠|閸|娑|缁||€", joined))
        weird_ratio = weird_count / max(len(joined), 1)
        if weird_ratio > 0.01:
            issues.append("检测到较多乱码或异常字符。")
            suggestions.append("尝试用 UTF-8/Markdown 版本重新入库，或手动清洗文本。")
            score -= 20
        unique_ratio = len(set(texts)) / max(len(texts), 1)
        if len(texts) >= 4 and unique_ratio < 0.7:
            issues.append("chunk 重复率偏高，可能存在重复页眉页脚或重复上传。")
            suggestions.append("删除重复资料，或清理页眉页脚后重新上传。")
            score -= 15
        if not re.search(r"(^|\n)\s{0,3}#{1,6}\s+|第[一二三四五六七八九十\d]+[章节]|Chapter\s+\d+", joined, re.I):
            issues.append("没有明显章节/标题结构。")
            suggestions.append("建议整理为带标题层级的 Markdown，便于检索和复习规划。")
            score -= 10
    if not material.get("chapter_id"):
        issues.append("资料未绑定章节。")
        suggestions.append("在资料库工作台中把资料归入对应章节。")
        score -= 8
    if not material.get("tags"):
        issues.append("资料未设置标签。")
        suggestions.append("添加“重点”“历年卷”“第一章”等标签，方便筛选。")
        score -= 6
    score = max(0, min(100, score))
    if score >= 80:
        status = "good"
    elif score >= 60:
        status = "warning"
    else:
        status = "poor"
    return {"score": score, "status": status, "issues": issues, "suggestions": suggestions}


async def check_material_quality(material_id: int) -> dict:
    material = get_material(material_id)
    chunks = list_material_chunks(material_id)
    result = detect_material_quality(material, chunks)
    openclaw_summary = None
    if settings.openclaw_enabled and result["status"] != "good":
        prompt = "\n".join(
            [
                "请作为资料入库质量审计 Agent，根据检测结果给出不超过 120 字的复核建议。",
                f"文件：{material['original_filename']}",
                f"状态：{material['status']}，chunk 数：{len(chunks)}，评分：{result['score']}",
                "问题：" + "；".join(result["issues"]),
                "建议：" + "；".join(result["suggestions"]),
            ]
        )
        session_key = f"course-rag-quality-{material_id}"
        steps = [audit_step("准备资料质量复核", material["original_filename"], "ready")]
        try:
            cli = run_openclaw_cli(prompt, session_key, "quality-check-prompt", steps)
            if cli["result"].returncode == 0:
                openclaw_summary = extract_openclaw_text(cli["result"].stdout)[:500]
        except HTTPException:
            openclaw_summary = None
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO material_quality_reports
            (material_id, course_id, score, status, issues_json, suggestions_json, openclaw_summary)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                material_id,
                material["course_id"],
                result["score"],
                result["status"],
                json.dumps(result["issues"], ensure_ascii=False),
                json.dumps(result["suggestions"], ensure_ascii=False),
                openclaw_summary,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM material_quality_reports WHERE id = ?", (cur.lastrowid,)).fetchone()
    report = decode_quality_report(row_to_dict(row))  # type: ignore[arg-type]
    report["material"] = material
    return report


def decode_quality_report(report: dict) -> dict:
    report["issues"] = json.loads(report.get("issues_json") or "[]")
    report["suggestions"] = json.loads(report.get("suggestions_json") or "[]")
    return report


def list_material_quality_reports(material_id: int) -> list[dict]:
    get_material(material_id)
    with connect() as conn:
        rows = rows_to_dicts(
            conn.execute(
                """
                SELECT *
                FROM material_quality_reports
                WHERE material_id = ?
                ORDER BY created_at DESC, id DESC
                """,
                (material_id,),
            ).fetchall()
        )
    return [decode_quality_report(row) for row in rows]


def list_library_quality(course_id: int) -> list[dict]:
    get_course(course_id)
    with connect() as conn:
        rows = rows_to_dicts(
            conn.execute(
                """
                SELECT m.id AS material_id, m.original_filename, m.source_type, m.status AS material_status,
                       q.id AS report_id, q.score, q.status, q.issues_json, q.suggestions_json, q.created_at
                FROM materials m
                LEFT JOIN material_quality_reports q ON q.id = (
                    SELECT id FROM material_quality_reports
                    WHERE material_id = m.id
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                )
                WHERE m.course_id = ?
                ORDER BY COALESCE(q.score, -1), m.created_at DESC
                """,
                (course_id,),
            ).fetchall()
        )
    for row in rows:
        row["issues"] = json.loads(row.get("issues_json") or "[]")
        row["suggestions"] = json.loads(row.get("suggestions_json") or "[]")
    return rows


def list_material_tags(material_id: int) -> list[dict]:
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                """
                SELECT t.*
                FROM tags t
                JOIN material_tags mt ON mt.tag_id = t.id
                WHERE mt.material_id = ?
                ORDER BY t.name
                """,
                (material_id,),
            ).fetchall()
        )


def set_material_tags(material_id: int, tag_ids: list[int]) -> None:
    material = get_material(material_id)
    with connect() as conn:
        if tag_ids:
            placeholders = ",".join("?" for _ in tag_ids)
            rows = rows_to_dicts(
                conn.execute(
                    f"SELECT id, course_id FROM tags WHERE id IN ({placeholders})",
                    tag_ids,
                ).fetchall()
            )
            if len(rows) != len(set(tag_ids)) or any(row["course_id"] != material["course_id"] for row in rows):
                raise HTTPException(status_code=400, detail="One or more tags do not belong to this material's course")
        conn.execute("DELETE FROM material_tags WHERE material_id = ?", (material_id,))
        for tag_id in dict.fromkeys(tag_ids):
            conn.execute("INSERT INTO material_tags (material_id, tag_id) VALUES (?, ?)", (material_id, tag_id))
        conn.commit()


def get_chapter(chapter_id: int) -> dict:
    with connect() as conn:
        row = conn.execute("SELECT * FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
    chapter = row_to_dict(row)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
    return chapter


def list_chapters(course_id: int) -> list[dict]:
    get_course(course_id)
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                "SELECT * FROM chapters WHERE course_id = ? ORDER BY parent_id IS NOT NULL, sort_order, title",
                (course_id,),
            ).fetchall()
        )


def create_chapter(payload) -> dict:
    get_course(payload.course_id)
    if payload.parent_id:
        parent = get_chapter(payload.parent_id)
        if parent["course_id"] != payload.course_id:
            raise HTTPException(status_code=400, detail="Parent chapter belongs to another course")
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO chapters (course_id, title, parent_id, sort_order)
            VALUES (?, ?, ?, ?)
            """,
            (payload.course_id, payload.title, payload.parent_id, payload.sort_order),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM chapters WHERE id = ?", (cur.lastrowid,)).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


def update_chapter(chapter_id: int, payload) -> dict:
    chapter = get_chapter(chapter_id)
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("parent_id"):
        parent = get_chapter(updates["parent_id"])
        if parent["course_id"] != chapter["course_id"] or parent["id"] == chapter_id:
            raise HTTPException(status_code=400, detail="Invalid parent chapter")
    if updates:
        fields = [f"{key} = ?" for key in updates]
        values = list(updates.values()) + [chapter_id]
        with connect() as conn:
            conn.execute(
                f"UPDATE chapters SET {', '.join(fields)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                values,
            )
            conn.commit()
    return get_chapter(chapter_id)


def delete_chapter(chapter_id: int) -> dict:
    chapter = get_chapter(chapter_id)
    with connect() as conn:
        conn.execute("UPDATE materials SET chapter_id = NULL, updated_at = CURRENT_TIMESTAMP WHERE chapter_id = ?", (chapter_id,))
        conn.execute("UPDATE chapters SET parent_id = NULL WHERE parent_id = ?", (chapter_id,))
        conn.execute("DELETE FROM chapters WHERE id = ?", (chapter_id,))
        conn.commit()
    return {"deleted": True, "item": chapter}


def get_tag(tag_id: int) -> dict:
    with connect() as conn:
        row = conn.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
    tag = row_to_dict(row)
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    return tag


def list_tags(course_id: int) -> list[dict]:
    get_course(course_id)
    with connect() as conn:
        return rows_to_dicts(conn.execute("SELECT * FROM tags WHERE course_id = ? ORDER BY name", (course_id,)).fetchall())


def create_tag(payload) -> dict:
    get_course(payload.course_id)
    with connect() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO tags (course_id, name, color) VALUES (?, ?, ?)",
                (payload.course_id, payload.name, payload.color),
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not create tag: {exc}") from exc
        conn.commit()
        row = conn.execute("SELECT * FROM tags WHERE id = ?", (cur.lastrowid,)).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


def update_tag(tag_id: int, payload) -> dict:
    get_tag(tag_id)
    updates = payload.model_dump(exclude_unset=True)
    if updates:
        fields = [f"{key} = ?" for key in updates]
        values = list(updates.values()) + [tag_id]
        with connect() as conn:
            conn.execute(f"UPDATE tags SET {', '.join(fields)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?", values)
            conn.commit()
    return get_tag(tag_id)


def delete_tag(tag_id: int) -> dict:
    tag = get_tag(tag_id)
    with connect() as conn:
        conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
        conn.commit()
    return {"deleted": True, "item": tag}


def search_knowledge(course_id: int, query: str, source_types: list[str] | None = None, top_k: int = 6) -> list[dict]:
    get_course(course_id)
    params: list = [course_id]
    source_filter = ""
    if source_types:
        placeholders = ",".join("?" for _ in source_types)
        source_filter = f" AND m.source_type IN ({placeholders})"
        params.extend(source_types)
    with connect() as conn:
        rows = rows_to_dicts(
            conn.execute(
                f"""
                SELECT ch.*, m.source_type, m.original_filename, c.name AS course_name
                FROM chunks ch
                JOIN materials m ON m.id = ch.material_id
                JOIN courses c ON c.id = ch.course_id
                WHERE ch.course_id = ? AND m.status = 'ready' {source_filter}
                """,
                params,
            ).fetchall()
        )
    return [enrich_citation(item, query) for item in score_chunks(query, rows)[:top_k]]


def citation_highlights(query: str, text: str) -> list[str]:
    terms: list[str] = []
    phrase = query.strip()
    if len(phrase) >= 2 and phrase.lower() in text.lower():
        terms.append(phrase)
    for token in tokenize(query):
        if len(token) < 2 and not re.match(r"[\u4e00-\u9fff]", token):
            continue
        if token.lower() in text.lower() and token not in terms:
            terms.append(token)
        if len(terms) >= 12:
            break
    return terms


def enrich_citation(item: dict, query: str) -> dict:
    enriched = dict(item)
    enriched["chunk_id"] = enriched.get("id")
    enriched["highlights"] = citation_highlights(query, enriched.get("text") or "")
    return enriched


def get_chunk(chunk_id: int) -> dict:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT ch.*, ch.id AS chunk_id, m.source_type, m.original_filename, c.name AS course_name
            FROM chunks ch
            JOIN materials m ON m.id = ch.material_id
            JOIN courses c ON c.id = ch.course_id
            WHERE ch.id = ?
            """,
            (chunk_id,),
        ).fetchone()
    chunk = row_to_dict(row)
    if not chunk:
        raise HTTPException(status_code=404, detail="Chunk not found")
    return chunk


async def answer_question(course_id: int, question: str, source_types: list[str] | None = None) -> dict:
    course = get_course(course_id)
    contexts = search_knowledge(course_id, question, source_types, 6)
    answer = await generate_answer(question, contexts)
    knowledge_points = infer_knowledge_points(question, contexts)
    prompt_text = question + "\n\n" + "\n\n".join(item["text"] for item in contexts)
    usage = get_last_usage() or token_usage(prompt_text, answer, None, settings.ai_token_budget)
    return {
        "course": course,
        "question": question,
        "answer": answer,
        "citations": contexts,
        "usage": usage,
        "wrongbook_prompt": {
            "should_ask": True,
            "message": f"是否将这个问题或知识点加入《{course['name']}》错题本？",
            "knowledge_points": knowledge_points,
        },
    }


def infer_knowledge_points(question: str, contexts: list[dict]) -> str:
    tokens = [token for token in tokenize(question) if len(token) > 1]
    if tokens:
        return "、".join(tokens[:8])
    if contexts:
        return contexts[0]["text"][:80]
    return question[:80]


async def add_wrong_question(payload) -> dict:
    get_course(payload.course_id)
    data = await enrich_wrong_question_fields(payload)
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO wrong_questions
            (course_id, question, student_answer, correct_answer, explanation, knowledge_points, error_reason, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["course_id"],
                data["question"],
                data.get("student_answer"),
                data.get("correct_answer"),
                data.get("explanation"),
                data.get("knowledge_points"),
                data.get("error_reason"),
                data.get("source"),
            ),
        )
        conn.commit()
        return get_wrong_question(cur.lastrowid)


def get_wrong_question(wrong_question_id: int) -> dict:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT wq.*, c.name AS course_name
            FROM wrong_questions wq
            JOIN courses c ON c.id = wq.course_id
            WHERE wq.id = ?
            """,
            (wrong_question_id,),
        ).fetchone()
    item = row_to_dict(row)
    if not item:
        raise HTTPException(status_code=404, detail="Wrong question not found")
    return item


def list_wrong_questions(course_id: int | None = None, status: str | None = None) -> list[dict]:
    clauses = []
    params = []
    if course_id:
        clauses.append("wq.course_id = ?")
        params.append(course_id)
    if status:
        clauses.append("wq.status = ?")
        params.append(status)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                f"""
                SELECT wq.*, c.name AS course_name
                FROM wrong_questions wq
                JOIN courses c ON c.id = wq.course_id
                {where}
                ORDER BY wq.updated_at DESC, wq.id DESC
                """,
                params,
            ).fetchall()
        )


def update_wrong_question(wrong_question_id: int, payload) -> dict:
    get_wrong_question(wrong_question_id)
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return get_wrong_question(wrong_question_id)
    fields = [f"{key} = ?" for key in updates]
    values = list(updates.values()) + [wrong_question_id]
    with connect() as conn:
        conn.execute(
            f"UPDATE wrong_questions SET {', '.join(fields)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            values,
        )
        conn.commit()
    return get_wrong_question(wrong_question_id)


def delete_wrong_question(wrong_question_id: int) -> dict:
    item = get_wrong_question(wrong_question_id)
    with connect() as conn:
        conn.execute("DELETE FROM wrong_questions WHERE id = ?", (wrong_question_id,))
        conn.commit()
    return {"deleted": True, "item": item}


async def generate_variant_questions(course_id: int, wrong_question_id: int, count: int, difficulty: str) -> dict:
    get_course(course_id)
    wrong = get_wrong_question(wrong_question_id)
    if wrong["course_id"] != course_id:
        raise HTTPException(status_code=400, detail="Wrong question does not belong to this course")
    content = await generate_variants(wrong, count, difficulty)
    return {"wrong_question": wrong, "variants": content}


def upsert_exam_scope(payload) -> dict:
    get_course(payload.course_id)
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO exam_scope (course_id, topic, status, evidence, notes)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(course_id, topic, status) DO UPDATE SET
                evidence = excluded.evidence,
                notes = excluded.notes,
                updated_at = CURRENT_TIMESTAMP
            """,
            (payload.course_id, payload.topic, payload.status, payload.evidence, payload.notes),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM exam_scope WHERE course_id = ? AND topic = ? AND status = ?",
            (payload.course_id, payload.topic, payload.status),
        ).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


def list_exam_scope(course_id: int, status: str | None = None) -> list[dict]:
    get_course(course_id)
    params: list = [course_id]
    status_filter = ""
    if status:
        status_filter = " AND status = ?"
        params.append(status)
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                f"SELECT * FROM exam_scope WHERE course_id = ? {status_filter} ORDER BY status, topic",
                params,
            ).fetchall()
        )


def delete_exam_scope(scope_id: int) -> dict:
    with connect() as conn:
        row = conn.execute("SELECT * FROM exam_scope WHERE id = ?", (scope_id,)).fetchone()
        item = row_to_dict(row)
        if not item:
            raise HTTPException(status_code=404, detail="Exam scope item not found")
        conn.execute("DELETE FROM exam_scope WHERE id = ?", (scope_id,))
        conn.commit()
    return {"deleted": True, "item": item}


async def generate_mock_exam(request: MockExamRequest) -> dict:
    course = get_course(request.course_id)
    required = list_exam_scope(request.course_id, "required")
    excluded = list_exam_scope(request.course_id, "excluded")
    query = " ".join([item["topic"] for item in required]) or course["name"]
    retrieved = search_knowledge(request.course_id, query, ["past_exam", "homework", "lecture", "solution"], 10)
    markdown = await generate_mock_exam_content(course, required, excluded, retrieved, request)
    content = to_latex(markdown) if request.format == "latex" else markdown
    title = request.title or f"{course['name']} 模拟卷"
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO mock_exams (course_id, title, format, content, constraints_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (request.course_id, title, request.format, content, json.dumps(request.model_dump(), ensure_ascii=False)),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM mock_exams WHERE id = ?", (cur.lastrowid,)).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


def list_mock_exams(course_id: int | None = None) -> list[dict]:
    params = []
    where = ""
    if course_id:
        where = "WHERE me.course_id = ?"
        params.append(course_id)
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                f"""
                SELECT me.*, c.name AS course_name
                FROM mock_exams me
                JOIN courses c ON c.id = me.course_id
                {where}
                ORDER BY me.created_at DESC
                """,
                params,
            ).fetchall()
        )


def build_openclaw_study_plan_prompt(
    course: dict,
    materials: list[dict],
    wrong_questions: list[dict],
    required_scope: list[dict],
    excluded_scope: list[dict],
    retrieved: list[dict],
    request: OpenClawStudyPlanRequest,
) -> str:
    material_lines = [
        f"- {item['original_filename']} | 类型：{item['source_type']} | 状态：{item['status']} | chunks：{item['chunk_count']}"
        for item in materials[:20]
    ]
    wrong_lines = [
        f"- 状态：{item['status']} | 知识点：{item.get('knowledge_points') or '未标注'} | 题目：{item['question'][:160]}"
        for item in wrong_questions[:12]
    ]
    required_lines = [f"- {item['topic']}（依据：{item.get('evidence') or '未填写'}）" for item in required_scope]
    excluded_lines = [f"- {item['topic']}（依据：{item.get('evidence') or '未填写'}）" for item in excluded_scope]
    retrieved_lines = [
        f"- [{index}] {item['original_filename']} / {item.get('location') or 'chunk'} / score {item.get('score')}\n  {item['text'][:260]}"
        for index, item in enumerate(retrieved[:8], start=1)
    ]
    return "\n".join(
        [
            "你是 OpenClaw 课程复习规划 Agent。请只基于下面的课程系统上下文生成复习计划，不要声称看过未入库资料。",
            "",
            f"课程：{course['name']}（代码：{course.get('code') or '-'}，学期：{course.get('term') or '-'}）",
            f"复习周期：{request.horizon_days} 天",
            f"用户目标：{request.focus}",
            "",
            "已入库资料：",
            "\n".join(material_lines) or "- 暂无资料",
            "",
            "未掌握/复习中错题：",
            "\n".join(wrong_lines) or "- 暂无未掌握或复习中错题",
            "",
            "必考点：",
            "\n".join(required_lines) or "- 未设置",
            "",
            "不考点：",
            "\n".join(excluded_lines) or "- 未设置",
            "",
            "围绕用户目标检索到的知识库片段：",
            "\n".join(retrieved_lines) or "- 未检索到相关片段",
            "",
            "请输出清晰 Markdown，必须包含这些小节：",
            "## 复习目标判断",
            "## 章节/知识点优先级",
            f"## {request.horizon_days} 天复习安排",
            "## 错题处理策略",
            "## 模拟卷建议",
            "## 需要补充上传的资料",
            "",
            "要求：体现你是 OpenClaw 在做跨模块编排；避免不考点；引用资料文件名或片段编号作为依据。",
        ]
    )


def extract_openclaw_text(stdout: str) -> str:
    text = stdout.strip()
    if not text:
        return ""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return text
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, dict):
        return text
    payloads = payload.get("payloads")
    if isinstance(payloads, list):
        for item in payloads:
            if isinstance(item, dict):
                value = item.get("text")
                if isinstance(value, str) and value.strip():
                    return repair_openclaw_text(value.strip())
    for key in ("finalAssistantRawText", "assistantRawText"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return repair_openclaw_text(value.strip())
    for key in ("message", "content", "response", "reply", "text", "output"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return repair_openclaw_text(value.strip())
    result = payload.get("result")
    if isinstance(result, dict):
        payloads = result.get("payloads")
        if isinstance(payloads, list):
            for item in payloads:
                if isinstance(item, dict):
                    value = item.get("text")
                    if isinstance(value, str) and value.strip():
                        return repair_openclaw_text(value.strip())
        for key in ("message", "content", "response", "reply", "text", "output"):
            value = result.get(key)
            if isinstance(value, str) and value.strip():
                return repair_openclaw_text(value.strip())
    return json.dumps(payload, ensure_ascii=False, indent=2)


def repair_openclaw_text(text: str) -> str:
    if not looks_mojibake(text):
        return text
    try:
        repaired = text.encode("gb18030").decode("utf-8")
    except UnicodeError:
        return text
    return repaired if score_mojibake(repaired) < score_mojibake(text) else text


def looks_mojibake(text: str) -> bool:
    return score_mojibake(text) >= 3


def score_mojibake(text: str) -> int:
    markers = ("锛", "銆", "鈥", "璺", "鍙", "涔", "绔", "塡", "\ue632", "\ue5b8")
    return sum(text.count(marker) for marker in markers)


def audit_step(label: str, detail: str, status: str = "ready") -> dict:
    return {"label": label, "detail": detail, "status": status, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}


def openclaw_command(session_key: str, prompt: str) -> list[str]:
    return [
        settings.openclaw_bin,
        "agent",
        "--local",
        "--json",
        "--session-key",
        session_key,
        "--timeout",
        str(settings.openclaw_timeout_seconds),
        "--message",
        prompt,
    ]


def openclaw_command_label(session_key: str, prompt_label: str) -> str:
    return f"{settings.openclaw_bin} agent --local --json --session-key {session_key} --message <{prompt_label}>"


def run_openclaw_cli(prompt: str, session_key: str, prompt_label: str, steps: list[dict]) -> dict:
    command = openclaw_command(session_key, prompt)
    command_label = openclaw_command_label(session_key, prompt_label)
    started = time.perf_counter()
    steps.append(audit_step("调用 OpenClaw CLI", command_label, "running"))
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=settings.openclaw_timeout_seconds + 10,
        )
    except FileNotFoundError as exc:
        duration_ms = int((time.perf_counter() - started) * 1000)
        error = f"OpenClaw executable not found: {settings.openclaw_bin}"
        steps[-1]["status"] = "error"
        steps.append(audit_step("OpenClaw 调用失败", error, "error"))
        raise HTTPException(status_code=503, detail=error) from exc
    except subprocess.TimeoutExpired as exc:
        duration_ms = int((time.perf_counter() - started) * 1000)
        error = f"OpenClaw timed out after {settings.openclaw_timeout_seconds} seconds"
        steps[-1]["status"] = "error"
        steps.append(audit_step("OpenClaw 调用超时", error, "error"))
        raise HTTPException(status_code=504, detail=error) from exc
    duration_ms = int((time.perf_counter() - started) * 1000)
    steps[-1]["status"] = "ready" if result.returncode == 0 else "error"
    return {
        "result": result,
        "command": command,
        "command_label": command_label,
        "duration_ms": duration_ms,
    }


def decode_openclaw_run(row: dict) -> dict:
    for source, target, default in (
        ("steps_json", "steps", []),
        ("command_json", "command_args", None),
        ("usage_json", "usage", None),
    ):
        value = row.get(source)
        if value:
            try:
                row[target] = json.loads(value)
            except json.JSONDecodeError:
                row[target] = default
        else:
            row[target] = default
    row["prompt_summary"] = (row.get("prompt") or "")[:500]
    row["response_summary"] = (row.get("response") or "")[:500]
    return row


def insert_openclaw_run(
    course_id: int,
    task_type: str,
    prompt: str,
    response: str | None,
    status: str,
    error: str | None,
    steps: list[dict] | None = None,
    command: list[str] | None = None,
    usage: dict | None = None,
    duration_ms: int | None = None,
    session_key: str | None = None,
) -> dict:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO openclaw_runs
            (course_id, task_type, prompt, response, status, error, steps_json, command_json, usage_json, duration_ms, session_key)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                course_id,
                task_type,
                prompt,
                response,
                status,
                error,
                json.dumps(steps or [], ensure_ascii=False),
                json.dumps(command, ensure_ascii=False) if command else None,
                json.dumps(usage, ensure_ascii=False) if usage else None,
                duration_ms,
                session_key,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM openclaw_runs WHERE id = ?", (cur.lastrowid,)).fetchone()
    return decode_openclaw_run(row_to_dict(row))  # type: ignore[arg-type]


def list_openclaw_runs(course_id: int | None = None, limit: int = 10) -> list[dict]:
    params: list[Any] = []
    where = ""
    if course_id:
        where = "WHERE ocr.course_id = ?"
        params.append(course_id)
    params.append(limit)
    with connect() as conn:
        runs = rows_to_dicts(
            conn.execute(
                f"""
                SELECT ocr.*, c.name AS course_name
                FROM openclaw_runs ocr
                JOIN courses c ON c.id = ocr.course_id
                {where}
                ORDER BY ocr.created_at DESC, ocr.id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        )
    return [decode_openclaw_run(run) for run in runs]


def get_openclaw_run(run_id: int) -> dict:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT ocr.*, c.name AS course_name
            FROM openclaw_runs ocr
            JOIN courses c ON c.id = ocr.course_id
            WHERE ocr.id = ?
            """,
            (run_id,),
        ).fetchone()
    run = row_to_dict(row)
    if not run:
        raise HTTPException(status_code=404, detail="OpenClaw run not found")
    return decode_openclaw_run(run)


def list_openclaw_audit(course_id: int | None = None, limit: int = 20) -> list[dict]:
    return list_openclaw_runs(course_id, limit)


SOURCE_TYPE_LABELS = {
    "lecture": "课件",
    "homework": "作业题",
    "past_exam": "历年卷",
    "solution": "答案解析",
    "required_scope": "必考点资料",
    "excluded_scope": "不考点资料",
    "other": "其他资料",
}


def get_library_tree(course_id: int) -> dict:
    course = get_course(course_id)
    materials = list_materials(course_id)
    chapters = list_chapters(course_id)
    tags = list_tags(course_id)
    wrong_questions = list_wrong_questions(course_id)
    required_scope = list_exam_scope(course_id, "required")
    excluded_scope = list_exam_scope(course_id, "excluded")
    mock_exams = list_mock_exams(course_id)
    openclaw_runs = list_openclaw_runs(course_id, 10)
    categories = []
    for source_type, label in SOURCE_TYPE_LABELS.items():
        items = [item for item in materials if item["source_type"] == source_type]
        categories.append({"id": source_type, "label": label, "count": len(items), "items": items})
    return {
        "course": course,
        "chapters": chapters,
        "tags": tags,
        "categories": categories,
        "collections": {
            "wrong_questions": {"label": "错题本", "count": len(wrong_questions), "items": wrong_questions},
            "required_scope": {"label": "必考点", "count": len(required_scope), "items": required_scope},
            "excluded_scope": {"label": "不考点", "count": len(excluded_scope), "items": excluded_scope},
            "mock_exams": {"label": "模拟卷", "count": len(mock_exams), "items": mock_exams},
            "openclaw_runs": {"label": "OpenClaw 记录", "count": len(openclaw_runs), "items": openclaw_runs},
        },
        "uncategorized": [item for item in materials if item.get("chapter_id") is None],
    }


def get_library_graph(course_id: int) -> dict:
    tree = get_library_tree(course_id)
    course = tree["course"]
    nodes = [{"id": f"course:{course['id']}", "type": "course", "label": course["name"], "ref_id": course["id"]}]
    edges = []
    for chapter in tree["chapters"]:
        node_id = f"chapter:{chapter['id']}"
        nodes.append({"id": node_id, "type": "chapter", "label": chapter["title"], "ref_id": chapter["id"]})
        parent_id = f"chapter:{chapter['parent_id']}" if chapter.get("parent_id") else f"course:{course['id']}"
        edges.append({"from": parent_id, "to": node_id, "label": "contains"})
    for category in tree["categories"]:
        cat_id = f"category:{category['id']}"
        nodes.append({"id": cat_id, "type": "category", "label": category["label"], "ref_id": category["id"]})
        edges.append({"from": f"course:{course['id']}", "to": cat_id, "label": "has"})
        for material in category["items"][:40]:
            node_id = f"material:{material['id']}"
            nodes.append({"id": node_id, "type": "material", "label": material["original_filename"], "ref_id": material["id"]})
            edges.append({"from": cat_id, "to": node_id, "label": "contains"})
            if material.get("chapter_id"):
                edges.append({"from": f"chapter:{material['chapter_id']}", "to": node_id, "label": "uses"})
            for tag in material.get("tags", []):
                tag_id = f"tag:{tag['id']}"
                if not any(node["id"] == tag_id for node in nodes):
                    nodes.append({"id": tag_id, "type": "tag", "label": tag["name"], "ref_id": tag["id"], "color": tag["color"]})
                    edges.append({"from": f"course:{course['id']}", "to": tag_id, "label": "tag"})
                edges.append({"from": tag_id, "to": node_id, "label": "marks"})
    for key, node_type in (("wrong_questions", "wrong"), ("required_scope", "required"), ("excluded_scope", "excluded"), ("mock_exams", "mock")):
        collection = tree["collections"][key]
        collection_id = f"collection:{key}"
        nodes.append({"id": collection_id, "type": "collection", "label": collection["label"], "ref_id": key})
        edges.append({"from": f"course:{course['id']}", "to": collection_id, "label": "has"})
        for item in collection["items"][:30]:
            label = item.get("question") or item.get("topic") or item.get("title") or str(item["id"])
            node_id = f"{node_type}:{item['id']}"
            nodes.append({"id": node_id, "type": node_type, "label": label[:42], "ref_id": item["id"]})
            edges.append({"from": collection_id, "to": node_id, "label": "contains"})
    return {"course": course, "nodes": nodes, "edges": edges}


def get_course_report(course_id: int) -> dict:
    tree = get_library_tree(course_id)
    course = tree["course"]
    latest_plan = None
    ready_runs = [run for run in tree["collections"]["openclaw_runs"]["items"] if run["status"] == "ready" and run.get("response")]
    if ready_runs:
        latest_plan = ready_runs[0]["response"]
    lines = [
        f"# {course['name']} 课程报告",
        "",
        f"- 代码：{course.get('code') or '-'}",
        f"- 学期：{course.get('term') or '-'}",
        f"- 资料总数：{sum(category['count'] for category in tree['categories'])}",
        f"- 错题数：{tree['collections']['wrong_questions']['count']}",
        f"- 必考点：{tree['collections']['required_scope']['count']}",
        f"- 不考点：{tree['collections']['excluded_scope']['count']}",
        "",
        "## 资料分类",
    ]
    for category in tree["categories"]:
        lines.append(f"- {category['label']}：{category['count']} 份")
    lines.extend(["", "## 章节", *(f"- {chapter['title']}" for chapter in tree["chapters"][:30])])
    lines.extend(["", "## 标签", *(f"- {tag['name']}" for tag in tree["tags"][:30])])
    lines.extend(["", "## 最近 OpenClaw 复习计划", latest_plan or "暂无 OpenClaw 复习计划。"])
    return {"course": course, "tree": tree, "latest_openclaw_plan": latest_plan, "markdown": "\n".join(lines)}


def list_exam_schedules() -> list[dict]:
    with connect() as conn:
        rows = rows_to_dicts(
            conn.execute(
                """
                SELECT
                    c.id AS course_id,
                    c.code AS course_code,
                    c.name AS course_name,
                    c.term AS course_term,
                    c.description AS course_description,
                    c.active AS course_active,
                    es.exam_at,
                    es.location,
                    es.notes,
                    COALESCE(es.review_enabled, 1) AS review_enabled,
                    es.created_at,
                    es.updated_at
                FROM courses c
                LEFT JOIN exam_schedules es ON es.course_id = c.id
                WHERE c.active = 1
                ORDER BY COALESCE(es.exam_at, '9999-12-31T23:59'), c.name
                """
            ).fetchall()
        )
    for row in rows:
        row["review_enabled"] = bool(row["review_enabled"])
        row["course"] = {
            "id": row["course_id"],
            "code": row["course_code"],
            "name": row["course_name"],
            "term": row["course_term"],
            "description": row["course_description"],
            "active": row["course_active"],
        }
    return rows


def upsert_exam_schedule(course_id: int, payload) -> dict:
    get_course(course_id)
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO exam_schedules (course_id, exam_at, location, notes, review_enabled, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(course_id) DO UPDATE SET
                exam_at = excluded.exam_at,
                location = excluded.location,
                notes = excluded.notes,
                review_enabled = excluded.review_enabled,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                course_id,
                payload.exam_at,
                payload.location,
                payload.notes,
                1 if payload.review_enabled else 0,
            ),
        )
        conn.commit()
    return next(item for item in list_exam_schedules() if item["course_id"] == course_id)


def get_latest_study_calendar() -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM study_calendars ORDER BY created_at DESC, id DESC LIMIT 1"
        ).fetchone()
    calendar = row_to_dict(row)
    if not calendar:
        return None
    calendar["tasks"] = list_study_tasks(calendar["id"])
    return calendar


def list_study_tasks(calendar_id: int | None = None) -> list[dict]:
    if calendar_id is None:
        latest = get_latest_study_calendar()
        if not latest:
            return []
        calendar_id = latest["id"]
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                """
                SELECT st.*, c.name AS course_name, c.code AS course_code
                FROM study_tasks st
                LEFT JOIN courses c ON c.id = st.course_id
                WHERE st.calendar_id = ?
                ORDER BY st.task_date, CASE st.slot WHEN 'morning' THEN 1 WHEN 'afternoon' THEN 2 ELSE 3 END, st.sort_order, st.id
                """,
                (calendar_id,),
            ).fetchall()
        )


def update_study_task(task_id: int, payload) -> dict:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        with connect() as conn:
            row = conn.execute("SELECT * FROM study_tasks WHERE id = ?", (task_id,)).fetchone()
        item = row_to_dict(row)
        if not item:
            raise HTTPException(status_code=404, detail="Study task not found")
        return item
    fields = [f"{key} = ?" for key in updates]
    values = list(updates.values()) + [task_id]
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE study_tasks SET {', '.join(fields)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            values,
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Study task not found")
        conn.commit()
        row = conn.execute(
            """
            SELECT st.*, c.name AS course_name, c.code AS course_code
            FROM study_tasks st
            LEFT JOIN courses c ON c.id = st.course_id
            WHERE st.id = ?
            """,
            (task_id,),
        ).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


async def generate_openclaw_exam_calendar(request: OpenClawExamCalendarRequest) -> dict:
    schedules = [
        item for item in list_exam_schedules() if item["review_enabled"] and item.get("exam_at")
    ]
    if not schedules:
        raise HTTPException(status_code=400, detail="No review-enabled exam schedules with exam time were found")
    start = date.today().isoformat()
    end = max(str(item["exam_at"])[:10] for item in schedules)
    latest = get_latest_study_calendar()
    completed_tasks = [
        task for task in (latest["tasks"] if latest and request.replan else []) if task["status"] == "done"
    ]
    unfinished_tasks = [
        task for task in (latest["tasks"] if latest and request.replan else []) if task["status"] != "done"
    ]
    prompt = build_openclaw_exam_calendar_prompt(schedules, request, start, end, unfinished_tasks)
    if not settings.openclaw_enabled:
        calendar = insert_study_calendar(prompt, None, "", "disabled", "OpenClaw is disabled", start, end, completed_tasks, [])
        usage = token_usage(prompt, "", None, settings.openclaw_token_budget)
        return {
            "status": "disabled",
            "calendar": calendar,
            "tasks": calendar["tasks"],
            "summary_markdown": "",
            "usage": usage,
            "openclaw": {"enabled": False, "error": "OpenClaw is disabled. Set OPENCLAW_ENABLED=true to enable it."},
        }
    session_key = "course-rag-exam-calendar"
    command = [
        settings.openclaw_bin,
        "agent",
        "--local",
        "--json",
        "--session-key",
        session_key,
        "--timeout",
        str(settings.openclaw_timeout_seconds),
        "--message",
        prompt,
    ]
    command_label = f"{settings.openclaw_bin} agent --local --json --session-key {session_key} --message <exam-calendar-prompt>"
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=settings.openclaw_timeout_seconds + 10,
        )
    except FileNotFoundError as exc:
        calendar = insert_study_calendar(prompt, None, "", "error", f"OpenClaw executable not found: {settings.openclaw_bin}", start, end, completed_tasks, [])
        raise HTTPException(status_code=503, detail=calendar["error"]) from exc
    except subprocess.TimeoutExpired as exc:
        calendar = insert_study_calendar(prompt, exc.stdout, "", "error", f"OpenClaw timed out after {settings.openclaw_timeout_seconds} seconds", start, end, completed_tasks, [])
        raise HTTPException(status_code=504, detail=calendar["error"]) from exc
    if result.returncode != 0:
        error = (result.stderr or result.stdout or "OpenClaw command failed").strip()
        calendar = insert_study_calendar(prompt, result.stdout, "", "error", error, start, end, completed_tasks, [])
        usage = extract_openclaw_usage(result.stdout or "", prompt, error)
        return {"status": "error", "calendar": calendar, "tasks": calendar["tasks"], "summary_markdown": "", "usage": usage, "openclaw": {"enabled": True, "command": command_label, "session_key": session_key, "error": error}}
    text = extract_openclaw_text(result.stdout)
    parsed = parse_exam_calendar_output(text)
    tasks = normalize_calendar_tasks(parsed.get("tasks", []), schedules)
    summary = parsed.get("summary_markdown") or text
    calendar = insert_study_calendar(prompt, text, summary, "ready", None, start, end, completed_tasks, tasks)
    usage = extract_openclaw_usage(result.stdout or "", prompt, text)
    return {
        "status": "ready",
        "calendar": calendar,
        "tasks": calendar["tasks"],
        "summary_markdown": summary,
        "usage": usage,
        "openclaw": {"enabled": True, "command": command_label, "session_key": session_key, "error": None},
    }


def build_openclaw_exam_calendar_prompt(
    schedules: list[dict],
    request: OpenClawExamCalendarRequest,
    start: str,
    end: str,
    unfinished_tasks: list[dict],
) -> str:
    course_blocks = []
    for schedule in schedules:
        course_id = schedule["course_id"]
        course = get_course(course_id)
        materials = list_materials(course_id)
        wrong_questions = [item for item in list_wrong_questions(course_id) if item["status"] in {"unmastered", "reviewing"}]
        required_scope = list_exam_scope(course_id, "required")
        excluded_scope = list_exam_scope(course_id, "excluded")
        mock_exams = list_mock_exams(course_id)[:3]
        query = " ".join([item["topic"] for item in required_scope[:6]]) or course["name"]
        retrieved = search_knowledge(course_id, query, ["lecture", "homework", "past_exam", "solution"], 5)
        material_summary = "; ".join(
            f"{m['original_filename']}({m['source_type']}, chunks={m['chunk_count']})" for m in materials[:18]
        ) or "暂无资料"
        wrong_summary = "; ".join((q.get("knowledge_points") or q["question"][:40]) for q in wrong_questions[:8]) or "暂无"
        required_summary = "、".join(item["topic"] for item in required_scope[:12]) or "未设置"
        excluded_summary = "、".join(item["topic"] for item in excluded_scope[:12]) or "未设置"
        mock_summary = "; ".join(item["title"] for item in mock_exams) or "暂无"
        retrieved_summary = "\n".join(
            f"  - {item['original_filename']} / {item.get('location') or 'chunk'}：{item['text'][:180]}"
            for item in retrieved
        ) or "  - 未检索到片段"
        course_blocks.append(
            "\n".join(
                [
                    f"### {course['name']}（course_id={course_id}，代码={course.get('code') or '-'}）",
                    f"- 考试时间：{schedule['exam_at']}",
                    f"- 地点：{schedule.get('location') or '-'}",
                    f"- 备注：{schedule.get('notes') or '-'}",
                    f"- 资料：{material_summary}",
                    f"- 未掌握/复习中错题：{wrong_summary}",
                    f"- 必考点：{required_summary}",
                    f"- 不考点：{excluded_summary}",
                    f"- 最近模拟卷：{mock_summary}",
                    "知识库片段：",
                    retrieved_summary,
                ]
            )
        )
    unfinished_lines = [
        f"- {task['task_date']} {task['slot']} {task.get('course_name') or '-'}：{task['title']}"
        for task in unfinished_tasks[:30]
    ]
    return "\n".join(
        [
            "你是 OpenClaw 全局考试复习编排 Agent。请基于课程系统上下文，为所有需要复习的考试科目生成日历计划。",
            "红课或 review_enabled=false 的课程已经被系统排除，不要为缺失的课程编排任务。",
            f"今天日期：{start}",
            f"规划截止日期：{end}",
            f"用户目标：{request.focus}",
            "",
            "如这是重排，请优先吸收这些未完成任务并重新安排：",
            "\n".join(unfinished_lines) or "- 非重排或暂无未完成任务",
            "",
            "课程上下文：",
            "\n\n".join(course_blocks),
            "",
            "请只输出一个 JSON 对象，不要输出额外解释。格式如下：",
            "{",
            '  "summary_markdown": "# 全局复习计划\\n...",',
            '  "tasks": [',
            '    {"date": "2026-06-06", "slot": "morning", "course_id": 6, "title": "复习第一章", "detail": "依据：xxx.md；完成方式：..."}',
            "  ]",
            "}",
            "任务要求：每天最多 morning/afternoon/evening 三个时段；越临近考试越偏向该课程；避开不考点；detail 中引用资料文件名、错题或必考点依据。",
        ]
    )


def parse_exam_calendar_output(text: str) -> dict:
    candidates = [text.strip()]
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    candidates.extend(item.strip() for item in fenced)
    match = re.search(r"\{.*\}", text, flags=re.S)
    if match:
        candidates.append(match.group(0))
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return {"summary_markdown": text, "tasks": []}


def normalize_calendar_tasks(raw_tasks: Any, schedules: list[dict]) -> list[dict]:
    if not isinstance(raw_tasks, list):
        return []
    course_by_id = {item["course_id"]: item for item in schedules}
    course_by_name = {item["course_name"]: item for item in schedules}
    slot_aliases = {"上午": "morning", "早上": "morning", "morning": "morning", "下午": "afternoon", "afternoon": "afternoon", "晚上": "evening", "夜间": "evening", "evening": "evening"}
    tasks = []
    for index, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            continue
        task_date = str(item.get("date") or item.get("task_date") or "")[:10]
        slot = slot_aliases.get(str(item.get("slot") or "").strip().lower()) or slot_aliases.get(str(item.get("slot") or "").strip())
        title = str(item.get("title") or "").strip()
        if not task_date or slot not in {"morning", "afternoon", "evening"} or not title:
            continue
        course_id = item.get("course_id")
        if isinstance(course_id, str) and course_id.isdigit():
            course_id = int(course_id)
        if course_id not in course_by_id:
            course_name = item.get("course") or item.get("course_name")
            course_id = course_by_name.get(course_name, {}).get("course_id")
        tasks.append(
            {
                "course_id": course_id if course_id in course_by_id else None,
                "task_date": task_date,
                "slot": slot,
                "title": title[:180],
                "detail": str(item.get("detail") or item.get("description") or "")[:2000],
                "status": "pending",
                "sort_order": index,
            }
        )
    return tasks


def insert_study_calendar(
    prompt: str,
    response: str | None,
    summary_markdown: str,
    status: str,
    error: str | None,
    start_date: str,
    end_date: str | None,
    completed_tasks: list[dict],
    new_tasks: list[dict],
) -> dict:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO study_calendars (prompt, response, summary_markdown, status, error, start_date, end_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (prompt, response, summary_markdown, status, error, start_date, end_date),
        )
        calendar_id = cur.lastrowid
        seen = set()
        for task in completed_tasks:
            key = (task["task_date"], task["slot"], task["title"])
            if key in seen:
                continue
            seen.add(key)
            insert_study_task_row(conn, calendar_id, task, forced_status="done")
        for task in new_tasks:
            key = (task["task_date"], task["slot"], task["title"])
            if key in seen:
                continue
            seen.add(key)
            insert_study_task_row(conn, calendar_id, task)
        conn.commit()
        row = conn.execute("SELECT * FROM study_calendars WHERE id = ?", (calendar_id,)).fetchone()
    calendar = row_to_dict(row)  # type: ignore[assignment]
    calendar["tasks"] = list_study_tasks(calendar_id)
    return calendar


def insert_study_task_row(conn, calendar_id: int, task: dict, forced_status: str | None = None) -> None:
    conn.execute(
        """
        INSERT INTO study_tasks (calendar_id, course_id, task_date, slot, title, detail, status, sort_order)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            calendar_id,
            task.get("course_id"),
            task["task_date"],
            task["slot"],
            task["title"],
            task.get("detail"),
            forced_status or task.get("status") or "pending",
            task.get("sort_order") or 0,
        ),
    )


def infer_course_from_message(message: str, course_id: int | None = None) -> dict | None:
    if course_id:
        return get_course(course_id)
    courses = list_courses()
    lowered = message.lower()
    for course in courses:
        if course["name"] in message or (course.get("code") and course["code"].lower() in lowered):
            return course
    return None


def get_or_create_agent_chat(course_id: int | None) -> dict:
    if course_id is not None:
        get_course(course_id)
    with connect() as conn:
        if course_id is None:
            row = conn.execute("SELECT * FROM agent_chats WHERE course_id IS NULL ORDER BY id LIMIT 1").fetchone()
        else:
            row = conn.execute("SELECT * FROM agent_chats WHERE course_id = ?", (course_id,)).fetchone()
        if not row:
            title = "Global Agent" if course_id is None else f"course-{course_id}"
            cur = conn.execute("INSERT INTO agent_chats (course_id, title) VALUES (?, ?)", (course_id, title))
            conn.commit()
            row = conn.execute("SELECT * FROM agent_chats WHERE id = ?", (cur.lastrowid,)).fetchone()
    return row_to_dict(row)  # type: ignore[return-value]


def add_agent_message(
    course_id: int | None,
    role: str,
    content: str,
    module: str | None = None,
    usage: dict | None = None,
) -> dict:
    chat = get_or_create_agent_chat(course_id)
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_messages (chat_id, course_id, role, content, module, token_usage_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                chat["id"],
                course_id,
                role,
                content,
                module,
                json.dumps(usage, ensure_ascii=False) if usage else None,
            ),
        )
        conn.execute("UPDATE agent_chats SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (chat["id"],))
        conn.commit()
        row = conn.execute("SELECT * FROM agent_messages WHERE id = ?", (cur.lastrowid,)).fetchone()
    item = row_to_dict(row)  # type: ignore[assignment]
    if item and item.get("token_usage_json"):
        item["usage"] = json.loads(item["token_usage_json"])
    return item


def list_agent_messages(course_id: int | None = None) -> list[dict]:
    chat = get_or_create_agent_chat(course_id)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_messages WHERE chat_id = ? ORDER BY created_at, id",
            (chat["id"],),
        ).fetchall()
    messages = rows_to_dicts(rows)
    for message in messages:
        message["usage"] = json.loads(message["token_usage_json"]) if message.get("token_usage_json") else None
    return messages


def clear_agent_messages(course_id: int | None = None) -> dict:
    chat = get_or_create_agent_chat(course_id)
    with connect() as conn:
        cur = conn.execute("DELETE FROM agent_messages WHERE chat_id = ?", (chat["id"],))
        conn.execute("UPDATE agent_chats SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (chat["id"],))
        conn.commit()
    return {"cleared": cur.rowcount, "course_id": course_id}


def agent_response_text(response: dict) -> str:
    result = response.get("result")
    module = response.get("module")
    if module == "answer" and isinstance(result, dict):
        return str(result.get("answer") or "")
    if module == "openclaw" and isinstance(result, dict):
        return str(result.get("plan") or result.get("openclaw", {}).get("error") or "")
    if module == "calendar" and isinstance(result, dict):
        return str(result.get("message") or "")
    if module == "mock_exams" and isinstance(result, dict):
        return str(result.get("content") or result.get("title") or "")
    if module == "wrongbook" and isinstance(result, list):
        return f"Found {len(result)} wrong questions."
    if module == "library":
        return "Opened the course library workspace."
    if module == "scope":
        return "Loaded the course exam scope."
    if isinstance(result, dict):
        return str(result.get("message") or result)
    return str(result or "")


def response_usage(response: dict, user_message: str) -> dict:
    result = response.get("result")
    if isinstance(result, dict) and result.get("usage"):
        return result["usage"]
    return token_usage(user_message, agent_response_text(response), None, settings.ai_token_budget)


async def dispatch_agent(payload) -> dict:
    message = payload.message.strip()
    if any(keyword in message for keyword in ("排考", "日历", "今天任务", "重排计划", "复习到考试", "考试安排")):
        return {
            "intent": "exam_calendar",
            "module": "calendar",
            "course": None,
            "result": {"message": "已切换到考试安排与 OpenClaw 全局复习日历。", "schedules": list_exam_schedules(), "calendar": get_latest_study_calendar()},
            "actions": ["view_calendar"],
        }
    course = infer_course_from_message(message, payload.course_id)
    if not course:
        return {
            "intent": "choose_course",
            "module": "courses",
            "course": None,
            "result": {"message": "请先选择或说明课程。", "courses": list_courses()},
            "actions": ["select_course"],
        }
    lower = message.lower()
    if any(keyword in message for keyword in ("复习计划", "整理", "规划", "备考")):
        result = await generate_openclaw_study_plan(
            OpenClawStudyPlanRequest(course_id=course["id"], horizon_days=7, focus=message)
        )
        return {"intent": "study_plan", "module": "openclaw", "course": course, "result": result, "actions": ["print_report"]}
    if any(keyword in message for keyword in ("模拟卷", "试卷", "出题")):
        result = await generate_mock_exam(MockExamRequest(course_id=course["id"], question_count=5, total_points=50))
        return {"intent": "mock_exam", "module": "mock_exams", "course": course, "result": result, "actions": ["view_mock_exams"]}
    if any(keyword in message for keyword in ("错题", "错题本")):
        result = list_wrong_questions(course["id"])
        return {"intent": "wrong_questions", "module": "wrongbook", "course": course, "result": result, "actions": ["view_wrongbook"]}
    if any(keyword in message for keyword in ("资料", "课件", "历年卷", "标签", "章节", "资料库")):
        result = get_library_tree(course["id"])
        return {"intent": "library", "module": "library", "course": course, "result": result, "actions": ["view_library"]}
    if any(keyword in message for keyword in ("考点", "必考", "不考")):
        result = {"required": list_exam_scope(course["id"], "required"), "excluded": list_exam_scope(course["id"], "excluded")}
        return {"intent": "exam_scope", "module": "scope", "course": course, "result": result, "actions": ["view_scope"]}
    result = await answer_question(course["id"], message)
    return {"intent": "rag_answer", "module": "answer", "course": course, "result": result, "actions": ["add_to_wrongbook"]}


async def generate_openclaw_study_plan(request: OpenClawStudyPlanRequest) -> dict:
    course = get_course(request.course_id)
    session_key = f"course-rag-{request.course_id}"
    if not settings.openclaw_enabled:
        prompt = f"OpenClaw disabled for course {request.course_id}: {request.focus}"
        usage = token_usage(prompt, "", None, settings.openclaw_token_budget)
        steps = [
            audit_step("检查 OpenClaw 配置", "OPENCLAW_ENABLED=false", "error"),
            audit_step("跳过 CLI 调用", "OpenClaw is disabled", "error"),
        ]
        run = insert_openclaw_run(
            request.course_id,
            "study_plan",
            prompt,
            None,
            "disabled",
            "OpenClaw is disabled",
            steps,
            None,
            usage,
            0,
            session_key,
        )
        return {
            "course": course,
            "status": "disabled",
            "plan": "",
            "run": run,
            "usage": usage,
            "openclaw": {
                "enabled": False,
                "command": None,
                "session_key": session_key,
                "created_at": run["created_at"],
                "error": "OpenClaw is disabled. Set OPENCLAW_ENABLED=true to enable it.",
            },
        }
    materials = list_materials(request.course_id)
    wrong_questions = [
        item for item in list_wrong_questions(request.course_id) if item["status"] in {"unmastered", "reviewing"}
    ]
    required_scope = list_exam_scope(request.course_id, "required")
    excluded_scope = list_exam_scope(request.course_id, "excluded")
    retrieved = search_knowledge(request.course_id, request.focus, ["lecture", "homework", "past_exam", "solution"], 8)
    prompt = build_openclaw_study_plan_prompt(
        course, materials, wrong_questions, required_scope, excluded_scope, retrieved, request
    )
    steps = [
        audit_step("读取课程", course["name"], "ready"),
        audit_step("汇总资料库", f"{len(materials)} 个资料，{len(retrieved)} 个检索片段", "ready"),
        audit_step("汇总错题与考点", f"{len(wrong_questions)} 个待复习错题，{len(required_scope)} 个必考点", "ready"),
        audit_step("构造 OpenClaw Prompt", f"{len(prompt)} 字符", "ready"),
    ]
    try:
        cli = run_openclaw_cli(prompt, session_key, "study-plan-prompt", steps)
    except HTTPException as exc:
        usage = token_usage(prompt, str(exc.detail), None, settings.openclaw_token_budget)
        insert_openclaw_run(
            request.course_id,
            "study_plan",
            prompt,
            None,
            "error",
            str(exc.detail),
            steps,
            openclaw_command(session_key, prompt),
            usage,
            None,
            session_key,
        )
        raise
    result = cli["result"]
    command_label = cli["command_label"]
    if result.returncode != 0:
        error = (result.stderr or result.stdout or "OpenClaw command failed").strip()
        usage = extract_openclaw_usage(result.stdout or "", prompt, error)
        steps.append(audit_step("OpenClaw 返回错误", error[:240], "error"))
        run = insert_openclaw_run(
            request.course_id,
            "study_plan",
            prompt,
            result.stdout,
            "error",
            error,
            steps,
            cli["command"],
            usage,
            cli["duration_ms"],
            session_key,
        )
        return {
            "course": course,
            "status": "error",
            "plan": "",
            "run": run,
            "usage": usage,
            "openclaw": {
                "enabled": True,
                "command": command_label,
                "session_key": session_key,
                "created_at": run["created_at"],
                "error": error,
            },
        }
    plan = extract_openclaw_text(result.stdout)
    usage = extract_openclaw_usage(result.stdout or "", prompt, plan)
    steps.append(audit_step("解析 OpenClaw 输出", f"{len(plan)} 字符 Markdown", "ready"))
    steps.append(audit_step("保存复习规划", "写入 openclaw_runs 审计日志", "ready"))
    run = insert_openclaw_run(
        request.course_id,
        "study_plan",
        prompt,
        plan,
        "ready",
        None,
        steps,
        cli["command"],
        usage,
        cli["duration_ms"],
        session_key,
    )
    return {
        "course": course,
        "status": "ready",
        "plan": plan,
        "run": run,
        "usage": usage,
        "openclaw": {
            "enabled": True,
            "command": command_label,
            "session_key": session_key,
            "created_at": run["created_at"],
            "error": None,
        },
    }


def get_study_calendar(calendar_id: int) -> dict:
    with connect() as conn:
        row = conn.execute("SELECT * FROM study_calendars WHERE id = ?", (calendar_id,)).fetchone()
    calendar = row_to_dict(row)
    if not calendar:
        raise HTTPException(status_code=404, detail="Study calendar not found")
    calendar["tasks"] = list_study_tasks(calendar_id)
    return calendar


def list_daily_study_plans(calendar_id: int, plan_date: str | None = None) -> list[dict]:
    get_study_calendar(calendar_id)
    clauses = ["calendar_id = ?"]
    params: list[Any] = [calendar_id]
    if plan_date:
        clauses.append("plan_date = ?")
        params.append(plan_date[:10])
    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT *
            FROM daily_study_plans
            WHERE {' AND '.join(clauses)}
            ORDER BY created_at DESC, id DESC
            """,
            params,
        ).fetchall()
    plans = rows_to_dicts(rows)
    for plan in plans:
        plan["usage"] = json.loads(plan["token_usage_json"]) if plan.get("token_usage_json") else None
    return plans


def insert_daily_study_plan(
    calendar_id: int,
    plan_date: str,
    prompt: str,
    markdown: str | None,
    status: str,
    error: str | None,
    usage: dict | None,
) -> dict:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO daily_study_plans (calendar_id, plan_date, prompt, markdown, status, error, token_usage_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                calendar_id,
                plan_date[:10],
                prompt,
                markdown,
                status,
                error,
                json.dumps(usage, ensure_ascii=False) if usage else None,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM daily_study_plans WHERE id = ?", (cur.lastrowid,)).fetchone()
    plan = row_to_dict(row)  # type: ignore[assignment]
    if plan and plan.get("token_usage_json"):
        plan["usage"] = json.loads(plan["token_usage_json"])
    return plan


def build_openclaw_daily_plan_prompt(calendar: dict, plan_date: str, tasks: list[dict], focus: str) -> str:
    course_ids = sorted({task["course_id"] for task in tasks if task.get("course_id")})
    task_lines = [
        f"- {task['slot']} | {task.get('course_name') or '综合复习'} | {task['title']} | {task.get('detail') or '-'}"
        for task in tasks
    ]
    course_blocks = []
    for course_id in course_ids:
        course = get_course(course_id)
        materials = list_materials(course_id)
        wrong_questions = [item for item in list_wrong_questions(course_id) if item["status"] in {"unmastered", "reviewing"}]
        required_scope = list_exam_scope(course_id, "required")
        excluded_scope = list_exam_scope(course_id, "excluded")
        mock_exams = list_mock_exams(course_id)[:3]
        query = " ".join([task["title"] for task in tasks if task.get("course_id") == course_id]) or course["name"]
        retrieved = search_knowledge(course_id, query, ["lecture", "homework", "past_exam", "solution"], 5)
        course_blocks.append(
            "\n".join(
                [
                    f"### {course['name']} (course_id={course_id})",
                    "资料：" + ("; ".join(f"{item['original_filename']}({item['source_type']}, chunks={item['chunk_count']})" for item in materials[:16]) or "暂无"),
                    "未掌握/复习中错题：" + ("; ".join((item.get("knowledge_points") or item["question"][:50]) for item in wrong_questions[:8]) or "暂无"),
                    "必考点：" + ("、".join(item["topic"] for item in required_scope[:12]) or "未设置"),
                    "不考点：" + ("、".join(item["topic"] for item in excluded_scope[:12]) or "未设置"),
                    "最近模拟卷：" + ("; ".join(item["title"] for item in mock_exams) or "暂无"),
                    "知识库片段：",
                    "\n".join(f"- {item['original_filename']} / {item.get('location') or 'chunk'}: {item['text'][:220]}" for item in retrieved) or "- 未检索到片段",
                ]
            )
        )
    return "\n".join(
        [
            "你是 OpenClaw 当日复习执行 Agent。请基于课程系统上下文，把指定日期的 todo 细化为可执行的 Markdown 计划。",
            f"日历 ID：{calendar['id']}",
            f"日期：{plan_date[:10]}",
            f"用户目标：{focus}",
            "",
            "当天已有 todo：",
            "\n".join(task_lines) or "- 暂无 todo，请给出轻量复盘和资料补齐建议。",
            "",
            "课程上下文：",
            "\n\n".join(course_blocks) or "暂无关联课程上下文。",
            "",
            "输出要求：只输出 Markdown；必须包含“上午、下午、晚上”三个二级标题；每个时段给出任务、资料依据、完成标准和预计产出；避免安排不考点；不要声称看过未入库资料。",
        ]
    )


async def generate_openclaw_daily_plan(request: OpenClawDailyPlanRequest) -> dict:
    calendar = get_study_calendar(request.calendar_id)
    plan_date = request.plan_date[:10]
    tasks = [task for task in calendar["tasks"] if task["task_date"] == plan_date]
    prompt = build_openclaw_daily_plan_prompt(calendar, plan_date, tasks, request.focus)
    if not settings.openclaw_enabled:
        usage = token_usage(prompt, "", None, settings.openclaw_token_budget)
        plan = insert_daily_study_plan(request.calendar_id, plan_date, prompt, "", "disabled", "OpenClaw is disabled", usage)
        return {"status": "disabled", "plan": plan, "markdown": "", "tasks": tasks, "usage": usage, "openclaw": {"enabled": False, "error": "OpenClaw is disabled. Set OPENCLAW_ENABLED=true to enable it."}}
    session_key = f"course-rag-daily-{request.calendar_id}-{plan_date}"
    command = [
        settings.openclaw_bin,
        "agent",
        "--local",
        "--json",
        "--session-key",
        session_key,
        "--timeout",
        str(settings.openclaw_timeout_seconds),
        "--message",
        prompt,
    ]
    command_label = f"{settings.openclaw_bin} agent --local --json --session-key {session_key} --message <daily-plan-prompt>"
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=settings.openclaw_timeout_seconds + 10,
        )
    except FileNotFoundError as exc:
        error = f"OpenClaw executable not found: {settings.openclaw_bin}"
        usage = token_usage(prompt, error, None, settings.openclaw_token_budget)
        insert_daily_study_plan(request.calendar_id, plan_date, prompt, None, "error", error, usage)
        raise HTTPException(status_code=503, detail=error) from exc
    except subprocess.TimeoutExpired as exc:
        error = f"OpenClaw timed out after {settings.openclaw_timeout_seconds} seconds"
        output = str(exc.stdout or "")
        usage = extract_openclaw_usage(output, prompt, output or error)
        insert_daily_study_plan(request.calendar_id, plan_date, prompt, output, "error", error, usage)
        raise HTTPException(status_code=504, detail=error) from exc
    if result.returncode != 0:
        error = (result.stderr or result.stdout or "OpenClaw command failed").strip()
        usage = extract_openclaw_usage(result.stdout or "", prompt, error)
        plan = insert_daily_study_plan(request.calendar_id, plan_date, prompt, result.stdout, "error", error, usage)
        return {"status": "error", "plan": plan, "markdown": "", "tasks": tasks, "usage": usage, "openclaw": {"enabled": True, "command": command_label, "session_key": session_key, "error": error}}
    markdown = extract_openclaw_text(result.stdout)
    usage = extract_openclaw_usage(result.stdout or "", prompt, markdown)
    plan = insert_daily_study_plan(request.calendar_id, plan_date, prompt, markdown, "ready", None, usage)
    return {"status": "ready", "plan": plan, "markdown": markdown, "tasks": tasks, "usage": usage, "openclaw": {"enabled": True, "command": command_label, "session_key": session_key, "error": None}}


async def dispatch_agent(payload) -> dict:
    message = payload.message.strip()
    if any(keyword in message for keyword in ("排考", "日历", "今天任务", "重排计划", "复习到考试", "考试安排")):
        response = {
            "intent": "exam_calendar",
            "module": "calendar",
            "course": None,
            "result": {"message": "已切换到考试安排与 OpenClaw 全局复习日历。", "schedules": list_exam_schedules(), "calendar": get_latest_study_calendar()},
            "actions": ["view_calendar"],
        }
    else:
        course = infer_course_from_message(message, payload.course_id)
        if not course:
            response = {
                "intent": "choose_course",
                "module": "courses",
                "course": None,
                "result": {"message": "请先选择或说明课程。", "courses": list_courses()},
                "actions": ["select_course"],
            }
        elif any(keyword in message for keyword in ("复习计划", "整理", "规划", "备考")):
            result = await generate_openclaw_study_plan(OpenClawStudyPlanRequest(course_id=course["id"], horizon_days=7, focus=message))
            response = {"intent": "study_plan", "module": "openclaw", "course": course, "result": result, "actions": ["print_report"]}
        elif any(keyword in message for keyword in ("模拟卷", "试卷", "出题")):
            result = await generate_mock_exam(MockExamRequest(course_id=course["id"], question_count=5, total_points=50))
            response = {"intent": "mock_exam", "module": "mock_exams", "course": course, "result": result, "actions": ["view_mock_exams"]}
        elif any(keyword in message for keyword in ("错题", "错题本")):
            result = list_wrong_questions(course["id"])
            response = {"intent": "wrong_questions", "module": "wrongbook", "course": course, "result": result, "actions": ["view_wrongbook"]}
        elif any(keyword in message for keyword in ("资料", "课件", "历年卷", "标签", "章节", "资料库")):
            result = get_library_tree(course["id"])
            response = {"intent": "library", "module": "library", "course": course, "result": result, "actions": ["view_library"]}
        elif any(keyword in message for keyword in ("考点", "必考", "不考")):
            result = {"required": list_exam_scope(course["id"], "required"), "excluded": list_exam_scope(course["id"], "excluded")}
            response = {"intent": "exam_scope", "module": "scope", "course": course, "result": result, "actions": ["view_scope"]}
        else:
            result = await answer_question(course["id"], message)
            response = {"intent": "rag_answer", "module": "answer", "course": course, "result": result, "actions": ["add_to_wrongbook"]}
    usage = response_usage(response, message)
    chat_course_id = response["course"]["id"] if response.get("course") else payload.course_id
    add_agent_message(chat_course_id, "user", message)
    add_agent_message(chat_course_id, "agent", agent_response_text(response), response.get("module"), usage)
    response["usage"] = usage
    response["chat"] = {"course_id": chat_course_id}
    return response
