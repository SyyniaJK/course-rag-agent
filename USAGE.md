# Course RAG Agent 使用手册

这份手册面向“已经第一次配置过项目、之后每天继续使用”的场景。

项目路径：

```bash
/home/syynia/course-rag-agent
```

网页地址：

```text
http://127.0.0.1:8000
```

API 文档：

```text
http://127.0.0.1:8000/docs
```

OpenAPI schema：

```text
http://127.0.0.1:8000/openapi.json
```

## 每次启动流程

建议开两个 WSL 终端：

- 终端 A：运行课程项目后端。
- 终端 B：运行 OpenClaw。

### 1. 启动课程项目后端

在终端 A 执行：

```bash
cd /home/syynia/course-rag-agent
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

看到类似下面内容，说明后端已经启动：

```text
Uvicorn running on http://127.0.0.1:8000
```

这个终端不要关闭。关闭后，网页和 OpenClaw 都无法访问项目 API。

### 2. 检查后端是否正常

另开一个终端，执行：

```bash
curl http://127.0.0.1:8000/api/health
```

正常结果应该包含：

```json
{
  "ok": true,
  "ocr": false,
  "ai": {
    "enabled": true,
    "provider": "deepseek"
  }
}
```

如果 `ai.enabled` 是 `false`，检查项目根目录的 `.env`：

```bash
cd /home/syynia/course-rag-agent
nano .env
```

应包含类似配置：

```text
AI_PROVIDER=deepseek
DEEPSEEK_API_KEY=你的DeepSeek_Key
AI_BASE_URL=https://api.deepseek.com
AI_MODEL=deepseek-v4-flash
AI_INGEST_REWRITE=true
AI_INGEST_MAX_CHARS=9000
OPENCLAW_ENABLED=true
OPENCLAW_BIN=openclaw
OPENCLAW_TIMEOUT_SECONDS=120
```

### 3. 打开网页使用

浏览器打开：

```text
http://127.0.0.1:8000
```

常用顺序：

1. 在首页 Agent 输入学习目标。
2. 在“资料库工作台”选择课程并批量上传课件、作业、历年卷、答案解析。
3. 使用左侧树状结构查看课件、错题本、考点、不考点、模拟卷和 OpenClaw 记录。
4. 使用“知识地图”查看课程、章节、资料、错题和考点之间的关系。
5. 在“OpenClaw 规划”生成跨资料、错题和考点的复习计划。
6. 在“课程报告”打印整门课程报告。

### 4. 启动 OpenClaw

在终端 B 执行：

```bash
openclaw tui --local
```

进入 TUI 后，先发送这段初始化提示：

```text
你是我的课程 RAG 学习助手。我的课程项目后端运行在 http://127.0.0.1:8000，OpenAPI schema 是 http://127.0.0.1:8000/openapi.json。

请读取 /home/syynia/course-rag-agent/openclaw/course-learning-agent.skill.md，并把它作为本会话的行为规则。

处理课程问题时，优先调用课程项目 API，不要只靠模型记忆回答。回答课程问题使用 /api/answer，并引用返回的 citations。错题本、考点、模拟卷也都使用课程项目 API。
```

然后做一次连通性检查：

```text
请访问 http://127.0.0.1:8000/api/health，确认课程项目后端是否可用，并告诉我 AI 是否启用。
```

如果 OpenClaw TUI 不能访问 HTTP API，不影响网页里的“OpenClaw 复习规划”。网页会通过后端调用本地 `openclaw agent --local --json`。

## 每次测试流程

测试前不需要启动 `uvicorn`。测试会直接加载 FastAPI app。

执行：

```bash
cd /home/syynia/course-rag-agent
source .venv/bin/activate
pytest -q
```

正常结果：

```text
1 passed
```

再做一次语法编译检查：

```bash
python -m compileall -q app tests
```

没有输出就代表通过。

如果改过前端源码，还要执行：

```bash
cd /home/syynia/course-rag-agent/frontend
npm install
npm run build
```

构建结果会写入 `/home/syynia/course-rag-agent/static`，FastAPI 会直接托管这个目录。

## 手动功能测试清单

每次改动代码后，建议按这个顺序手动检查：

### 1. 健康检查

```bash
curl http://127.0.0.1:8000/api/health
```

确认：

- `ok` 是 `true`
- `ocr` 是 `false`
- `ai.enabled` 是 `true`
- `ai.provider` 是 `deepseek`

### 2. 课程列表

```bash
curl http://127.0.0.1:8000/api/courses
```

应该返回课程数组。

### 3. 网页是否能打开

浏览器访问：

```text
http://127.0.0.1:8000
```

确认页面能正常显示 Agent 首页、资料库工作台、OpenClaw 规划和课程报告。

### 4. 上传一份小文本资料

可以准备一个临时 Markdown 文件：

```bash
cat > /tmp/test-notes.md <<'EOF'
# SVM

SVM maximizes the margin between classes. Kernel tricks allow SVM to learn nonlinear decision boundaries.
EOF
```

然后在网页“资料入库”上传这个文件，资料类型选“课件”。

上传后确认：

- 状态是 `ready`
- `chunk_count` 大于 0

### 5. RAG 问答

在网页“RAG 问答”输入：

```text
SVM margin 是什么？
```

正常表现：

- 有中文回答。
- 有来源 citations。
- 如果 DeepSeek Key 可用，回答会更结构化。

### 6. 错题本

点击“加入错题本”，然后去“错题本”标签检查：

- 新错题出现。
- 知识点、解析或错误原因可能由 AI 自动补全。

### 7. 考点和模拟卷

在“考点”添加：

```text
SVM margin
```

状态选“必考”。

然后在“模拟卷”生成 Markdown 试卷，确认：

- 生成内容不是空的。
- 题目围绕必考点。
- 没有明显跑题。

### 8. OpenClaw 复习规划

在“OpenClaw 复习规划”输入：

```text
准备计算机网络第一章考试，重点处理错题和必考点。
```

天数保持 `7`，点击生成。

正常表现：

- 页面状态显示 `OpenClaw 已调用`。
- 结果区出现 Markdown 复习计划。
- 运行记录里新增一条 `ready` 记录。
- `uvicorn` 日志出现 `POST /api/openclaw/study-plan`。

## 常见问题

### 端口 8000 被占用

查看占用：

```bash
lsof -i :8000
```

如果是旧的 `uvicorn`，可以停止旧进程，或者换端口：

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

换端口后，网页和 OpenClaw 里的地址也要改成 `8001`。

### DeepSeek 没启用

检查：

```bash
cat /home/syynia/course-rag-agent/.env
```

确认 `DEEPSEEK_API_KEY` 已填写，且启动 `uvicorn` 的终端是在项目根目录启动的。

### OpenClaw 能聊天，但不能调用课程 API

这说明 OpenClaw 模型已配置好，但 HTTP 工具能力还没接好。

先确认后端可用：

```bash
curl http://127.0.0.1:8000/api/health
```

如果后端正常，OpenClaw 仍不能在 TUI 里调用 API，可以先使用网页里的“OpenClaw 复习规划”。这个功能由后端直接调用 OpenClaw CLI，不依赖 TUI 的 HTTP 工具配置。

### 网页 OpenClaw 复习规划失败

先确认 OpenClaw 命令可用：

```bash
openclaw agent --local --json --message "只回复 ok"
```

如果命令不存在，检查 `.env`：

```text
OPENCLAW_BIN=openclaw
OPENCLAW_ENABLED=true
OPENCLAW_TIMEOUT_SECONDS=120
```

如果命令存在但超时，可以把超时时间调大：

```text
OPENCLAW_TIMEOUT_SECONDS=240
```

### 上传 PDF/PPT 后内容很少

本项目是文本抽取，不支持 OCR。

不支持：

- 扫描版 PDF
- 图片里的文字
- 截图
- 手写内容
- 课件里纯图片形式的题目

支持效果较好的资料：

- 可复制文字的 PDF
- `.pptx` 里真实文本框内容
- `.md`
- `.txt`
- `.tex`

## 推荐日常命令速查

启动后端：

```bash
cd /home/syynia/course-rag-agent
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

启动 OpenClaw：

```bash
openclaw tui --local
```

检查健康状态：

```bash
curl http://127.0.0.1:8000/api/health
```

测试 OpenClaw CLI：

```bash
openclaw agent --local --json --message "只回复 ok"
```

运行测试：

```bash
cd /home/syynia/course-rag-agent
source .venv/bin/activate
pytest -q
python -m compileall -q app tests
```
