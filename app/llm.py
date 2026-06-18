from __future__ import annotations

import json
import re
from typing import Any

from app.config import settings


SYSTEM_PROMPT = """你是课程 RAG 智学伴侣。回答必须基于给定资料，不知道就说明知识库没有足够依据。不要处理图片或 OCR。"""
_LAST_USAGE: dict[str, Any] | None = None


def estimate_token_count(text: str | None) -> int:
    if not text:
        return 0
    ascii_chars = sum(1 for char in text if ord(char) < 128)
    non_ascii_chars = len(text) - ascii_chars
    return max(1, (ascii_chars + 3) // 4 + (non_ascii_chars + 1) // 2)


def build_usage(
    prompt_text: str | None,
    completion_text: str | None,
    raw_usage: dict[str, Any] | None = None,
    budget_tokens: int | None = None,
) -> dict[str, Any]:
    budget = max(1, budget_tokens or settings.ai_token_budget)
    if raw_usage:
        prompt_tokens = int(raw_usage.get("prompt_tokens") or 0)
        completion_tokens = int(raw_usage.get("completion_tokens") or 0)
        total_tokens = int(raw_usage.get("total_tokens") or prompt_tokens + completion_tokens)
        estimated = bool(raw_usage.get("estimated", False))
    else:
        prompt_tokens = estimate_token_count(prompt_text)
        completion_tokens = estimate_token_count(completion_text)
        total_tokens = prompt_tokens + completion_tokens
        estimated = True
    remaining_percent = max(0.0, round((budget - total_tokens) / budget * 100, 2))
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "budget_tokens": budget,
        "remaining_percent": remaining_percent,
        "estimated": estimated,
    }


def messages_to_text(messages: list[dict[str, str]]) -> str:
    return "\n".join(f"{message.get('role', '')}: {message.get('content', '')}" for message in messages)


def get_last_usage() -> dict[str, Any] | None:
    return _LAST_USAGE


def reset_last_usage() -> None:
    global _LAST_USAGE
    _LAST_USAGE = None


def ai_available() -> bool:
    return bool(settings.ai_api_key)


async def call_llm(messages: list[dict[str, str]], temperature: float = 0.2) -> str | None:
    global _LAST_USAGE
    _LAST_USAGE = None
    if not settings.ai_api_key:
        return None
    try:
        from openai import AsyncOpenAI
    except Exception:
        return None
    client_kwargs: dict[str, str] = {"api_key": settings.ai_api_key}
    if settings.ai_base_url:
        client_kwargs["base_url"] = settings.ai_base_url
    client = AsyncOpenAI(**client_kwargs)
    response = await client.chat.completions.create(
        model=settings.ai_model,
        messages=messages,
        temperature=temperature,
    )
    content = response.choices[0].message.content or ""
    usage = getattr(response, "usage", None)
    raw_usage = None
    if usage:
        raw_usage = {
            "prompt_tokens": getattr(usage, "prompt_tokens", 0),
            "completion_tokens": getattr(usage, "completion_tokens", 0),
            "total_tokens": getattr(usage, "total_tokens", 0),
            "estimated": False,
        }
    _LAST_USAGE = build_usage(messages_to_text(messages), content, raw_usage, settings.ai_token_budget)
    return content


async def rewrite_material_section_to_markdown(
    *,
    filename: str,
    source_type: str,
    location: str,
    text: str,
) -> str:
    clean = text.strip()
    if not clean or not settings.ai_ingest_rewrite:
        return clean
    if not ai_available():
        return clean
    sample = clean[: settings.ai_ingest_max_chars]
    content = await call_llm(
        [
            {
                "role": "system",
                "content": (
                    "你是课程资料入库前的格式审查员。任务是把 PDF/PPT/文本抽取结果整理成可检索的 Markdown。"
                    "只整理格式，不新增事实，不解答原文没有答案的题目。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"文件名：{filename}\n资料类型：{source_type}\n位置：{location}\n\n"
                    "请按以下规则输出 Markdown，且只输出 Markdown：\n"
                    "1. 修复明显断行、页眉页脚、项目符号和编号。\n"
                    "2. 如果是题目资料，整理为“题目 / 选项 / 答案 / 解析”结构；缺失项不要编造。\n"
                    "3. 如果是课件，保留标题层级、公式、定义、例题和关键结论。\n"
                    "4. 如果文本噪声很重，在开头加一行：> 入库提示：原文抽取质量较低，已尽量整理。\n"
                    "5. 不处理图片、扫描件、手写内容或 OCR 不可见内容。\n\n"
                    f"原始抽取文本：\n{sample}"
                ),
            },
        ],
        temperature=0.1,
    )
    return content.strip() if content and content.strip() else clean


async def generate_answer(question: str, contexts: list[dict]) -> str:
    context_text = "\n\n".join(
        f"[{i + 1}] {item['course_name']} / {item['source_type']} / {item['original_filename']} / {item.get('location') or 'chunk'}\n{item['text']}"
        for i, item in enumerate(contexts)
    )
    content = await call_llm(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"问题：{question}\n\n可用资料：\n{context_text}\n\n"
                    "请用中文给出结构化回答：先直接回答，再列出关键依据，最后给出复习建议。"
                    "每个事实性结论都要在句末引用 [1]、[2] 等来源编号。"
                    "如果资料不足，明确说明不足，不要凭空补充。"
                ),
            },
        ]
    )
    if content:
        return content.strip()
    if not contexts:
        return "知识库中没有检索到足够相关的资料，无法给出有依据的回答。"
    bullets = []
    for i, item in enumerate(contexts[:3], start=1):
        snippet = item["text"].strip().replace("\n", " ")
        bullets.append(f"- {snippet[:260]}... [{i}]")
    return "根据当前知识库，最相关的资料片段如下：\n" + "\n".join(bullets)


def parse_json_object(text: str) -> dict[str, Any]:
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}


async def enrich_wrong_question_fields(payload: Any) -> dict[str, Any]:
    data = payload.model_dump()
    if not ai_available():
        return data
    needs_ai = not data.get("knowledge_points") or not data.get("error_reason") or not data.get("explanation")
    if not needs_ai:
        return data
    content = await call_llm(
        [
            {
                "role": "system",
                "content": "你是课程错题本整理助手。请基于学生提供的信息补全错题元数据，不要编造题目没有的信息。",
            },
            {
                "role": "user",
                "content": (
                    "请返回严格 JSON，对缺失字段进行补全。字段包括："
                    "knowledge_points、error_reason、explanation。"
                    "如果无法判断，字段值用空字符串。\n\n"
                    f"错题信息：{json.dumps(data, ensure_ascii=False)}"
                ),
            },
        ],
        temperature=0.1,
    )
    if not content:
        return data
    enriched = parse_json_object(content)
    for key in ("knowledge_points", "error_reason", "explanation"):
        if not data.get(key) and enriched.get(key):
            data[key] = str(enriched[key]).strip()
    return data


async def generate_variants(wrong_question: dict, count: int, difficulty: str) -> str:
    payload = json.dumps(wrong_question, ensure_ascii=False)
    content = await call_llm(
        [
            {"role": "system", "content": "你是课程助教，负责基于错题生成举一反三变式题。"},
            {
                "role": "user",
                "content": f"错题信息：{payload}\n请生成 {count} 道 {difficulty} 难度变式题，每题包含题目、答案、解析，保持知识点一致但题面不同。",
            },
        ],
        temperature=0.4,
    )
    if content:
        return content.strip()
    topic = wrong_question.get("knowledge_points") or "相同知识点"
    return "\n\n".join(
        f"### 变式题 {i}\n题目：围绕“{topic}”构造一道与原题同类型但条件不同的问题。\n\n答案：按该知识点的标准步骤求解。\n\n解析：先识别核心概念，再套用对应公式、定理或推理流程。"
        for i in range(1, count + 1)
    )


async def generate_mock_exam_content(
    course: dict,
    required_topics: list[dict],
    excluded_topics: list[dict],
    retrieved: list[dict],
    request: Any,
) -> str:
    required = "、".join(item["topic"] for item in required_topics) or "知识库高频知识点"
    excluded = "、".join(item["topic"] for item in excluded_topics) or "无"
    references = "\n\n".join(f"- {item['text'][:220]}" for item in retrieved[:10])
    prompt = (
        f"课程：{course['name']}\n"
        f"试卷标题：{request.title or course['name'] + ' 模拟卷'}\n"
        f"总分：{request.total_points}\n"
        f"时长：{request.duration_minutes} 分钟\n"
        f"题目数量：{request.question_count}\n"
        f"难度：{request.difficulty}\n"
        f"必须覆盖：{required}\n"
        f"明确不考，禁止出现：{excluded}\n"
        f"参考资料：\n{references}\n"
        "请生成试卷和参考答案，使用清晰 Markdown。"
    )
    content = await call_llm(
        [
            {"role": "system", "content": "你是严谨的课程命题教师，必须遵守必考点和不考点约束。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.5,
    )
    if content:
        return await review_mock_exam_content(content.strip(), course, required_topics, excluded_topics)
    return fallback_mock_exam(course, required_topics, excluded_topics, request)


async def review_mock_exam_content(
    markdown: str,
    course: dict,
    required_topics: list[dict],
    excluded_topics: list[dict],
) -> str:
    if not ai_available():
        return markdown
    required = "、".join(item["topic"] for item in required_topics) or "无明确必考点"
    excluded = "、".join(item["topic"] for item in excluded_topics) or "无"
    content = await call_llm(
        [
            {
                "role": "system",
                "content": "你是试卷质检员。你只能修订格式、覆盖关系和违规考点，不能删除参考答案。",
            },
            {
                "role": "user",
                "content": (
                    f"课程：{course['name']}\n必考点：{required}\n不考点：{excluded}\n\n"
                    "请检查下面模拟卷：确保 Markdown 结构清楚、题目数量合理、必考点被覆盖、"
                    "不考点没有出现。若发现问题，请直接输出修订后的完整 Markdown；"
                    "若没有问题，原样输出。\n\n"
                    f"{markdown}"
                ),
            },
        ],
        temperature=0.1,
    )
    return content.strip() if content and content.strip() else markdown


def fallback_mock_exam(course: dict, required_topics: list[dict], excluded_topics: list[dict], request: Any) -> str:
    required_names = [item["topic"] for item in required_topics] or ["课程核心概念", "典型例题方法", "作业重点"]
    excluded_names = [item["topic"] for item in excluded_topics]
    lines = [
        f"# {request.title or course['name'] + ' 模拟卷'}",
        "",
        f"- 课程：{course['name']}",
        f"- 时间：{request.duration_minutes} 分钟",
        f"- 总分：{request.total_points}",
        f"- 难度：{request.difficulty}",
        "",
        "## 注意",
        f"- 必考点覆盖：{'、'.join(required_names)}",
        f"- 明确不考点：{'、'.join(excluded_names) if excluded_names else '无'}",
        "",
    ]
    per_question = max(request.total_points // request.question_count, 1)
    for i in range(1, request.question_count + 1):
        topic = required_names[(i - 1) % len(required_names)]
        lines.extend(
            [
                f"## 第 {i} 题（{per_question} 分）",
                f"围绕“{topic}”设计一道综合题，要求写出关键步骤和结论。",
                "",
                "**参考答案：**",
                f"应准确说明“{topic}”的定义、适用条件、求解步骤和最终结论。",
                "",
            ]
        )
    return "\n".join(lines)


def to_latex(markdown: str) -> str:
    lines = [
        r"\documentclass[12pt]{article}",
        r"\usepackage[UTF8]{ctex}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{geometry}",
        r"\geometry{a4paper, margin=2.2cm}",
        r"\begin{document}",
    ]
    for raw in markdown.splitlines():
        line = raw.strip()
        escaped = (
            line.replace("\\", r"\textbackslash{}")
            .replace("&", r"\&")
            .replace("%", r"\%")
            .replace("$", r"\$")
            .replace("#", r"\#")
            .replace("_", r"\_")
        )
        if line.startswith("# "):
            lines.append(rf"\section*{{{escaped[2:]}}}")
        elif line.startswith("## "):
            lines.append(rf"\subsection*{{{escaped[3:]}}}")
        elif line.startswith("- "):
            lines.append(rf"\noindent $\bullet$ {escaped[2:]}\\")
        elif line:
            lines.append(escaped + r"\\")
        else:
            lines.append("")
    lines.append(r"\end{document}")
    return "\n".join(lines)
