# OpenClaw API Tools

Register the FastAPI backend as HTTP tools in OpenClaw. The full machine-readable schema is available from:

```text
http://127.0.0.1:8000/openapi.json
```

Recommended tool endpoints:

- `GET /api/courses`
- `POST /api/courses`
- `PATCH /api/courses/{course_id}`
- `DELETE /api/courses/{course_id}`
- `POST /api/materials`
- `POST /api/search`
- `POST /api/answer`
- `GET /api/wrong-questions`
- `POST /api/wrong-questions`
- `PATCH /api/wrong-questions/{wrong_question_id}/status`
- `DELETE /api/wrong-questions/{wrong_question_id}`
- `POST /api/wrong-questions/variants`
- `GET /api/exam-scope`
- `POST /api/exam-scope`
- `POST /api/mock-exams`
- `GET /api/openclaw/runs`
- `POST /api/openclaw/study-plan`

Use `openclaw/course-learning-agent.skill.md` as the Agent behavior instructions.

## Local setup checklist

1. Start the backend first:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

2. Confirm the backend is reachable:

```text
http://127.0.0.1:8000/api/health
```

3. Register the OpenAPI schema in OpenClaw:

```text
http://127.0.0.1:8000/openapi.json
```

4. If OpenClaw itself uses DeepSeek, run onboarding with the DeepSeek API key provider:

```bash
openclaw onboard --install-daemon --auth-choice deepseek-api-key
```

The backend app reads its own DeepSeek key from `.env` or environment variables; OpenClaw's model provider setting and this app's backend setting are separate.
