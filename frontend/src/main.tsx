import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Archive,
  BookOpen,
  Bot,
  Boxes,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock3,
  Eye,
  FilePlus2,
  FileText,
  Filter,
  Folder,
  FolderOpen,
  GitBranch,
  Layers3,
  MessageSquareText,
  Network,
  Printer,
  RefreshCw,
  Search,
  Send,
  Tags,
  Trash2,
} from "lucide-react";
import "./styles.css";

type Course = {
  id: number;
  code?: string | null;
  name: string;
  term?: string | null;
  description?: string | null;
  active: number | boolean;
};

type Tag = { id: number; course_id: number; name: string; color: string };
type Chapter = { id: number; course_id: number; title: string; parent_id?: number | null; sort_order: number };
type Material = {
  id: number;
  course_id: number;
  source_type: string;
  original_filename: string;
  status: string;
  error?: string | null;
  chapter_id?: number | null;
  chapter_title?: string | null;
  notes?: string | null;
  chunk_count: number;
  tags: Tag[];
  created_at: string;
};
type WrongQuestion = { id: number; question: string; status: string; knowledge_points?: string | null; correct_answer?: string | null };
type ScopeItem = { id: number; topic: string; status: "required" | "excluded"; evidence?: string | null };
type MockExam = { id: number; title: string; format: string; content: string; created_at: string };
type OpenClawRun = {
  id: number;
  status: string;
  response?: string | null;
  error?: string | null;
  created_at: string;
  task_type: string;
  steps?: OperationStep[];
  prompt_summary?: string;
  response_summary?: string;
  duration_ms?: number | null;
  session_key?: string | null;
  usage?: TokenUsage | null;
};
type Category = { id: string; label: string; count: number; items: Material[] };
type LibraryTree = {
  course: Course;
  chapters: Chapter[];
  tags: Tag[];
  categories: Category[];
  collections: {
    wrong_questions: { label: string; count: number; items: WrongQuestion[] };
    required_scope: { label: string; count: number; items: ScopeItem[] };
    excluded_scope: { label: string; count: number; items: ScopeItem[] };
    mock_exams: { label: string; count: number; items: MockExam[] };
    openclaw_runs: { label: string; count: number; items: OpenClawRun[] };
  };
  uncategorized: Material[];
};
type GraphNode = { id: string; type: string; label: string; ref_id: number | string; color?: string };
type GraphEdge = { from: string; to: string; label: string };
type Graph = { course: Course; nodes: GraphNode[]; edges: GraphEdge[] };
type TokenUsage = {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  budget_tokens: number;
  remaining_percent: number;
  estimated: boolean;
};
type OperationStep = { label: string; detail: string; status: "running" | "ready" | "error"; created_at?: string };
type OperationStatus = { key: string; title: string; status: "running" | "ready" | "error"; steps: OperationStep[]; usage?: TokenUsage | null };
type Citation = {
  chunk_id: number;
  material_id: number;
  original_filename: string;
  source_type: string;
  location?: string | null;
  chunk_index: number;
  score: number;
  text: string;
  highlights: string[];
};
type AgentMessage = { id?: number; role: "user" | "agent"; text: string; module?: string | null; usage?: TokenUsage | null; citations?: Citation[] };
type MaterialPreview = { material: Material; preview_type: "markdown" | "text"; content: string; truncated: boolean };
type QualityReport = {
  id: number;
  material_id: number;
  course_id: number;
  score: number;
  status: "good" | "warning" | "poor";
  issues: string[];
  suggestions: string[];
  openclaw_summary?: string | null;
  created_at: string;
  material?: Material;
};
type ExamSchedule = {
  course_id: number;
  course_name: string;
  course_code?: string | null;
  exam_at?: string | null;
  location?: string | null;
  notes?: string | null;
  review_enabled: boolean;
  course: Course;
};
type StudyTask = {
  id: number;
  calendar_id: number;
  course_id?: number | null;
  course_name?: string | null;
  task_date: string;
  slot: "morning" | "afternoon" | "evening";
  title: string;
  detail?: string | null;
  status: "pending" | "done";
};
type StudyCalendar = {
  id: number;
  status: string;
  error?: string | null;
  summary_markdown?: string | null;
  start_date: string;
  end_date?: string | null;
  created_at: string;
  tasks: StudyTask[];
};
type DailyStudyPlan = {
  id: number;
  calendar_id: number;
  plan_date: string;
  markdown?: string | null;
  status: string;
  error?: string | null;
  usage?: TokenUsage | null;
  created_at: string;
};

const sourceLabels: Record<string, string> = {
  lecture: "课件",
  homework: "作业题",
  past_exam: "历年卷",
  solution: "答案解析",
  required_scope: "必考点资料",
  excluded_scope: "不考点资料",
  other: "其他",
};

const api = async <T,>(path: string, options: RequestInit = {}): Promise<T> => {
  const response = await fetch(path, {
    headers: options.body instanceof FormData ? undefined : { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.detail || response.statusText);
  }
  return response.json();
};

function UsageBadge({ usage }: { usage?: TokenUsage | null }) {
  if (!usage) return null;
  return (
    <span className="usage-badge" title={usage.estimated ? "估算 token，用于展示进度" : "模型接口返回的真实 token"}>
      Token {usage.total_tokens.toLocaleString()} / 剩余 {usage.remaining_percent}%
      <em>{usage.estimated ? "估算" : "真实"}</em>
    </span>
  );
}

function RuntimeStatus({ operation, usage }: { operation: OperationStatus | null; usage: TokenUsage | null }) {
  if (!operation && !usage) return null;
  return (
    <section className="runtime-status">
      {operation && (
        <div className={`operation-trace ${operation.status}`}>
          <header>
            <strong>{operation.title}</strong>
            <span>{operation.status === "running" ? "执行中" : operation.status === "ready" ? "已完成" : "失败"}</span>
          </header>
          <ol>
            {operation.steps.map((step, index) => (
              <li key={`${step.label}-${index}`} className={step.status}>
                <span />
                <div>
                  <strong>{step.label}</strong>
                  <em>{step.detail}</em>
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}
      <UsageBadge usage={operation?.usage || usage} />
    </section>
  );
}

function operationTrace(key: string, title: string, status: OperationStatus["status"], steps: OperationStep[], usage?: TokenUsage | null): OperationStatus {
  return { key, title, status, steps, usage };
}

function App() {
  const [courses, setCourses] = useState<Course[]>([]);
  const [selectedCourseId, setSelectedCourseId] = useState<number | null>(null);
  const [view, setView] = useState<"agent" | "library" | "openclaw" | "calendar" | "report">("agent");
  const [tree, setTree] = useState<LibraryTree | null>(null);
  const [graph, setGraph] = useState<Graph | null>(null);
  const [report, setReport] = useState<{ markdown: string } | null>(null);
  const [schedules, setSchedules] = useState<ExamSchedule[]>([]);
  const [calendar, setCalendar] = useState<StudyCalendar | null>(null);
  const [operation, setOperation] = useState<OperationStatus | null>(null);
  const [latestUsage, setLatestUsage] = useState<TokenUsage | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const selectedCourse = courses.find((course) => course.id === selectedCourseId) || null;

  const loadCourses = async () => {
    const data = await api<Course[]>("/api/courses?include_inactive=true");
    setCourses(data);
    setSelectedCourseId((current) => current || data.find((course) => course.active)?.id || data[0]?.id || null);
  };

  const refreshCalendar = async () => {
    const [scheduleData, calendarData] = await Promise.all([
      api<ExamSchedule[]>("/api/exam-schedules"),
      api<StudyCalendar | null>("/api/study-calendars/latest"),
    ]);
    setSchedules(scheduleData);
    setCalendar(calendarData);
  };

  const refreshLibrary = async (courseId = selectedCourseId) => {
    if (!courseId) return;
    const [treeData, graphData, reportData] = await Promise.all([
      api<LibraryTree>(`/api/library/tree?course_id=${courseId}`),
      api<Graph>(`/api/library/graph?course_id=${courseId}`),
      api<{ markdown: string }>(`/api/course-report?course_id=${courseId}`),
    ]);
    setTree(treeData);
    setGraph(graphData);
    setReport(reportData);
  };

  useEffect(() => {
    loadCourses().catch((err) => setError(err.message));
    refreshCalendar().catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    refreshLibrary().catch((err) => setError(err.message));
  }, [selectedCourseId]);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">R</div>
          <div>
            <h1>课程智学伴侣</h1>
            <p>RAG · OpenClaw · Knowledge Workspace</p>
          </div>
        </div>
        <nav className="nav">
          <button className={view === "agent" ? "active" : ""} onClick={() => setView("agent")}>
            <Bot size={18} /> Agent 入口
          </button>
          <button className={view === "library" ? "active" : ""} onClick={() => setView("library")}>
            <Boxes size={18} /> 资料库工作台
          </button>
          <button className={view === "openclaw" ? "active" : ""} onClick={() => setView("openclaw")}>
            <Network size={18} /> OpenClaw 规划
          </button>
          <button className={view === "calendar" ? "active" : ""} onClick={() => setView("calendar")}>
            <CalendarDays size={18} /> 复习日历
          </button>
          <button className={view === "report" ? "active" : ""} onClick={() => setView("report")}>
            <Printer size={18} /> 课程报告
          </button>
        </nav>
        <div className="course-switcher">
          <div className="eyebrow">课程上下文</div>
          <div className="course-list">
            {courses
              .filter((course) => course.active)
              .map((course) => (
                <button
                  key={course.id}
                  className={course.id === selectedCourseId ? "course-chip active" : "course-chip"}
                  onClick={() => setSelectedCourseId(course.id)}
                >
                  <span>{course.code || "Course"}</span>
                  {course.name}
                </button>
              ))}
          </div>
        </div>
      </aside>
      <main className="main">
        {error && <div className="error">{error}</div>}
        <RuntimeStatus operation={operation} usage={latestUsage} />
        {view === "agent" && (
          <AgentHome
            courses={courses}
            selectedCourse={selectedCourse}
            setSelectedCourseId={setSelectedCourseId}
            refreshLibrary={refreshLibrary}
            setView={setView}
            setOperation={setOperation}
            setLatestUsage={setLatestUsage}
          />
        )}
        {view === "library" && selectedCourse && tree && graph && (
          <LibraryWorkspace
            course={selectedCourse}
            tree={tree}
            graph={graph}
            refresh={refreshLibrary}
            setError={setError}
            setView={setView}
            setOperation={setOperation}
          />
        )}
        {view === "openclaw" && selectedCourse && tree && (
          <OpenClawPlanner
            course={selectedCourse}
            tree={tree}
            refresh={refreshLibrary}
            setError={setError}
            setOperation={setOperation}
            setLatestUsage={setLatestUsage}
          />
        )}
        {view === "calendar" && (
          <ExamCalendarPage
            schedules={schedules}
            calendar={calendar}
            refresh={refreshCalendar}
            setError={setError}
            setOperation={setOperation}
            setLatestUsage={setLatestUsage}
          />
        )}
        {view === "report" && selectedCourse && report && tree && (
          <CourseReport course={selectedCourse} report={report.markdown} tree={tree} />
        )}
      </main>
    </div>
  );
}

function AgentHome({
  courses,
  selectedCourse,
  setSelectedCourseId,
  refreshLibrary,
  setView,
  setOperation,
  setLatestUsage,
}: {
  courses: Course[];
  selectedCourse: Course | null;
  setSelectedCourseId: (id: number) => void;
  refreshLibrary: (courseId?: number | null) => Promise<void>;
  setView: (view: "agent" | "library" | "openclaw" | "calendar" | "report") => void;
  setOperation: (operation: OperationStatus | null) => void;
  setLatestUsage: (usage: TokenUsage | null) => void;
}) {
  const [messages, setMessages] = useState<AgentMessage[]>([
    {
      role: "agent",
      text: "告诉我你的学习目标。我会自动判断该查资料库、问答、错题本、考点、模拟卷，还是调用 OpenClaw 复习规划。",
    },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const path = selectedCourse?.id ? `/api/agent/messages?course_id=${selectedCourse.id}` : "/api/agent/messages";
    api<any[]>(path)
      .then((items) => {
        if (cancelled) return;
        if (!items.length) {
          setMessages([
            {
              role: "agent",
              text: "告诉我你的学习目标。我会自动判断该查资料库、问答、错题本、考点、模拟卷，还是调用 OpenClaw 复习规划。",
            },
          ]);
          return;
        }
        setMessages(
          items.map((item) => ({
            id: item.id,
            role: item.role,
            text: item.content,
            module: item.module,
            usage: item.usage,
          })),
        );
      })
      .catch(() => {
        if (!cancelled) {
          setMessages([
            {
              role: "agent",
              text: "聊天记录暂时无法加载，但你仍然可以继续提问。",
            },
          ]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selectedCourse?.id]);

  const send = async () => {
    const message = input.trim();
    if (!message) return;
    setMessages((items) => [...items, { role: "user", text: message }]);
    setInput("");
    setBusy(true);
    setOperation(operationTrace("agent-chat", "Agent 工作轨迹", "running", [
      { label: "判断用户意图", detail: "识别要调用问答、资料库、OpenClaw 或日历模块", status: "running" },
    ]));
    try {
      setOperation(operationTrace("agent-chat", "Agent 工作轨迹", "running", [
        { label: "判断用户意图", detail: "已选择候选模块", status: "ready" },
        { label: "调用后端 Agent", detail: "正在读取课程上下文并执行对应功能", status: "running" },
      ]));
      const result = await api<any>("/api/agent/dispatch", {
        method: "POST",
        body: JSON.stringify({ message, course_id: selectedCourse?.id || null }),
      });
      if (result.course?.id) {
        setSelectedCourseId(result.course.id);
      }
      const text = formatAgentResult(result);
      setMessages((items) => [...items, { role: "agent", text, module: result.module, usage: result.usage, citations: result.result?.citations || [] }]);
      if (result.usage) setLatestUsage(result.usage);
      if (result.module === "library") setView("library");
      if (result.module === "openclaw") setView("openclaw");
      if (result.module === "calendar") setView("calendar");
      setOperation(operationTrace("agent-chat", "Agent 工作轨迹", "ready", [
        { label: "判断用户意图", detail: `路由到 ${result.module}`, status: "ready" },
        { label: "生成回答", detail: "模块结果已返回", status: "ready" },
        { label: "保存聊天记录", detail: "回答已保存到当前课程对话", status: "ready" },
      ], result.usage));
      await refreshLibrary(result.course?.id || selectedCourse?.id);
    } catch (err) {
      setMessages((items) => [...items, { role: "agent", text: err instanceof Error ? err.message : String(err) }]);
      setOperation(operationTrace("agent-chat", "Agent 工作轨迹", "error", [
        { label: "处理失败", detail: err instanceof Error ? err.message : String(err), status: "error" },
      ]));
    } finally {
      setBusy(false);
    }
  };

  const clearMessages = async () => {
    if (!window.confirm("确定清除当前课程的全部 Agent 对话吗？资料库和 OpenClaw 记录不会被删除。")) return;
    setOperation(operationTrace("agent-clear", "Agent 工作轨迹", "running", [
      { label: "清除对话", detail: "只清除当前课程聊天记录", status: "running" },
    ]));
    try {
      await api("/api/agent/messages/clear", {
        method: "POST",
        body: JSON.stringify({ course_id: selectedCourse?.id || null }),
      });
      setMessages([
        {
          role: "agent",
          text: "当前课程的对话已清空。你可以继续输入新的学习目标。",
        },
      ]);
      setOperation(operationTrace("agent-clear", "Agent 工作轨迹", "ready", [
        { label: "清除对话", detail: "当前课程聊天记录已删除", status: "ready" },
      ]));
    } catch (err) {
      setOperation(operationTrace("agent-clear", "Agent 工作轨迹", "error", [
        { label: "清除失败", detail: err instanceof Error ? err.message : String(err), status: "error" },
      ]));
    } finally {
    }
  };

  return (
    <section className="agent-home">
      <div className="hero">
        <div>
          <div className="eyebrow">智能课程入口</div>
          <h2>直接说你要完成什么，系统会选择资料库模块。</h2>
          <p>例如：整理计算机网络第一章、根据错题生成复习计划、查课件里的 TCP/IP 分层、查看排考日历。</p>
        </div>
        <div className="context-pill">
          当前：<strong>{selectedCourse?.name || "未选择课程"}</strong>
        </div>
      </div>
      <div className="course-row">
        {courses
          .filter((course) => course.active)
          .map((course) => (
            <button
              key={course.id}
              className={selectedCourse?.id === course.id ? "mini-chip active" : "mini-chip"}
              onClick={() => setSelectedCourseId(course.id)}
            >
              {course.name}
            </button>
          ))}
      </div>
      <div className="chat-panel">
        <div className="chat-toolbar">
          <span>{selectedCourse?.name || "全局 Agent"} · 对话记录会自动保存</span>
          <button className="secondary compact" onClick={clearMessages} disabled={busy}>
            <Trash2 size={16} /> 清除当前对话
          </button>
        </div>
        <div className="messages">
          {messages.map((message, index) => (
            <div key={index} className={`message ${message.role}`}>
              <div className="message-meta">{message.role === "user" ? "你" : `Agent${message.module ? ` · ${message.module}` : ""}`}</div>
              <Markdown content={message.text} />
              {message.citations && message.citations.length > 0 && <CitationCards citations={message.citations} />}
              <UsageBadge usage={message.usage} />
            </div>
          ))}
        </div>
        <div className="composer">
          <input
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") send();
            }}
            placeholder="输入：整理计算机网络第一章并生成复习计划"
          />
          <button onClick={send} disabled={busy}>
            {busy ? <RefreshCw size={18} /> : <Send size={18} />} 发送
          </button>
        </div>
      </div>
    </section>
  );
}

function formatAgentResult(result: any): string {
  if (result.intent === "choose_course") {
    return `${result.result.message}\n\n${result.result.courses.map((course: Course) => `- ${course.name}`).join("\n")}`;
  }
  if (result.module === "answer") {
    return result.result.answer;
  }
  if (result.module === "openclaw") {
    return result.result.plan || result.result.openclaw?.error || "OpenClaw 没有返回内容。";
  }
  if (result.module === "mock_exams") {
    return result.result.content || `已生成模拟卷：${result.result.title}`;
  }
  if (result.module === "wrongbook") {
    return `找到 ${result.result.length} 条错题。\n\n${result.result.map((item: WrongQuestion) => `- ${item.question}`).join("\n")}`;
  }
  if (result.module === "scope") {
    return `必考点 ${result.result.required.length} 条，不考点 ${result.result.excluded.length} 条。`;
  }
  if (result.module === "library") {
    return `已打开 ${result.course.name} 的资料库工作台。`;
  }
  if (result.module === "calendar") {
    return result.result?.message || "已打开考试安排与复习日历。";
  }
  return JSON.stringify(result.result, null, 2);
}

function CitationCards({ citations }: { citations: Citation[] }) {
  const [expanded, setExpanded] = useState(false);
  const visible = expanded ? citations : citations.slice(0, 3);
  return (
    <div className="citation-panel">
      <button className="secondary compact" onClick={() => setExpanded((value) => !value)}>
        <Search size={15} /> {expanded ? "收起引用来源" : `查看 ${citations.length} 条引用来源`}
      </button>
      {expanded && (
        <div className="citation-list">
          {visible.map((citation, index) => (
            <article key={`${citation.chunk_id}-${index}`} className="citation-card">
              <div className="citation-title">
                <strong>{index + 1}. {citation.original_filename}</strong>
                <span>{sourceLabels[citation.source_type] || citation.source_type} · chunk {citation.chunk_index} · {citation.score}</span>
              </div>
              <p>{citation.location || "未标注位置"}</p>
              <HighlightedText text={citation.text} terms={citation.highlights || []} />
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

function HighlightedText({ text, terms }: { text: string; terms: string[] }) {
  if (!terms.length) return <p className="citation-snippet">{text.slice(0, 420)}</p>;
  const escaped = terms
    .filter(Boolean)
    .sort((a, b) => b.length - a.length)
    .map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(`(${escaped.join("|")})`, "gi");
  const parts = text.slice(0, 520).split(pattern);
  return (
    <p className="citation-snippet">
      {parts.map((part, index) =>
        terms.some((term) => term.toLowerCase() === part.toLowerCase()) ? <mark key={index}>{part}</mark> : <React.Fragment key={index}>{part}</React.Fragment>,
      )}
    </p>
  );
}

function LibraryWorkspace({
  course,
  tree,
  graph,
  refresh,
  setError,
  setView,
  setOperation,
}: {
  course: Course;
  tree: LibraryTree;
  graph: Graph;
  refresh: () => Promise<void>;
  setError: (error: string) => void;
  setView: (view: "agent" | "library" | "openclaw" | "calendar" | "report") => void;
  setOperation: (operation: OperationStatus | null) => void;
}) {
  const [section, setSection] = useState<string>("tree");
  const [query, setQuery] = useState("");
  const [chapterFilter, setChapterFilter] = useState<number | "">("");
  const [tagFilter, setTagFilter] = useState<number | "">("");
  const [selectedMaterial, setSelectedMaterial] = useState<Material | null>(null);

  const materials = useMemo(() => {
    let items = tree.categories.flatMap((category) => category.items);
    if (section.startsWith("source:")) items = items.filter((item) => item.source_type === section.replace("source:", ""));
    if (chapterFilter !== "") items = items.filter((item) => item.chapter_id === chapterFilter);
    if (tagFilter !== "") items = items.filter((item) => item.tags.some((tag) => tag.id === tagFilter));
    if (query) items = items.filter((item) => `${item.original_filename} ${item.notes || ""}`.toLowerCase().includes(query.toLowerCase()));
    return items;
  }, [tree, section, query, chapterFilter, tagFilter]);

  return (
    <section className="workspace">
      <header className="section-header">
        <div>
          <div className="eyebrow">资料库工作台</div>
          <h2>{course.name}</h2>
        </div>
        <div className="actions">
          <button onClick={() => setView("report")}>
            <Printer size={18} /> 打印报告
          </button>
          <button className="secondary" onClick={() => refresh()}>
            <RefreshCw size={18} /> 刷新
          </button>
        </div>
      </header>
      <div className="workspace-grid">
        <aside className="tree-pane">
          <TreeButton active={section === "tree"} onClick={() => setSection("tree")} icon={<FolderOpen size={16} />} label="文件目录" count={tree.categories.reduce((sum, item) => sum + item.count, 0)} />
          <TreeButton active={section === "overview"} onClick={() => setSection("overview")} icon={<Layers3 size={16} />} label="入库与结构" count={tree.chapters.length + tree.tags.length} />
          <div className="tree-group-title">资料分类</div>
          {tree.categories.map((category) => (
            <TreeButton key={category.id} active={section === `source:${category.id}`} onClick={() => { setSection(`source:${category.id}`); setSelectedMaterial(null); }} icon={<FileText size={16} />} label={category.label} count={category.count} />
          ))}
          <div className="tree-group-title">学习对象</div>
          <TreeButton active={section === "wrong"} onClick={() => setSection("wrong")} icon={<BookOpen size={16} />} label="错题本" count={tree.collections.wrong_questions.count} />
          <TreeButton active={section === "required"} onClick={() => setSection("required")} icon={<Filter size={16} />} label="必考点" count={tree.collections.required_scope.count} />
          <TreeButton active={section === "excluded"} onClick={() => setSection("excluded")} icon={<Archive size={16} />} label="不考点" count={tree.collections.excluded_scope.count} />
          <TreeButton active={section === "mock"} onClick={() => setSection("mock")} icon={<FileText size={16} />} label="模拟卷" count={tree.collections.mock_exams.count} />
          <TreeButton active={section === "graph"} onClick={() => setSection("graph")} icon={<GitBranch size={16} />} label="知识地图" count={graph.nodes.length} />
        </aside>
        <div className="detail-pane">
          {section === "tree" && (
            <FileTreeWorkspace
              tree={tree}
              selectedMaterial={selectedMaterial}
              onSelectMaterial={setSelectedMaterial}
              refresh={refresh}
              setError={setError}
              setOperation={setOperation}
            />
          )}
          {section === "overview" && (
            <Overview tree={tree} refresh={refresh} setError={setError} setSection={setSection} setOperation={setOperation} />
          )}
          {section.startsWith("source:") && (
            <MaterialManager
              course={course}
              tree={tree}
              materials={materials}
              query={query}
              setQuery={setQuery}
              chapterFilter={chapterFilter}
              setChapterFilter={setChapterFilter}
              tagFilter={tagFilter}
              setTagFilter={setTagFilter}
              refresh={refresh}
              setError={setError}
            />
          )}
          {section === "wrong" && <WrongList items={tree.collections.wrong_questions.items} refresh={refresh} />}
          {section === "required" && <ScopeList course={course} status="required" items={tree.collections.required_scope.items} refresh={refresh} />}
          {section === "excluded" && <ScopeList course={course} status="excluded" items={tree.collections.excluded_scope.items} refresh={refresh} />}
          {section === "mock" && <MockList items={tree.collections.mock_exams.items} />}
          {section === "graph" && <KnowledgeMap graph={graph} tree={tree} onSelect={(node) => {
            if (node.type === "material") {
              const material = tree.categories.flatMap((category) => category.items).find((item) => item.id === node.ref_id);
              if (material) {
                setSelectedMaterial(material);
                setSection("tree");
              }
              return;
            }
            if (node.type === "chapter") {
              setChapterFilter(Number(node.ref_id));
              setSection("source:lecture");
              return;
            }
            if (node.type === "wrong") setSection("wrong");
            else if (node.type === "required") setSection("required");
            else if (node.type === "excluded") setSection("excluded");
            else if (node.type === "mock") setSection("mock");
            else setSection("tree");
          }} />}
        </div>
      </div>
    </section>
  );
}

function FileTreeWorkspace({
  tree,
  selectedMaterial,
  onSelectMaterial,
  refresh,
  setError,
  setOperation,
}: {
  tree: LibraryTree;
  selectedMaterial: Material | null;
  onSelectMaterial: (material: Material) => void;
  refresh: () => Promise<void>;
  setError: (error: string) => void;
  setOperation: (operation: OperationStatus | null) => void;
}) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const allMaterials = tree.categories.flatMap((category) => category.items);
  const selected = selectedMaterial || allMaterials[0] || null;
  const toggle = (id: string) => {
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };
  const materialsForChapter = (chapterId: number | null) =>
    allMaterials.filter((material) => (chapterId === null ? material.chapter_id == null : material.chapter_id === chapterId));

  return (
    <div className="file-workspace">
      <section className="surface file-tree-surface">
        <div className="file-tree-header">
          <div>
            <div className="eyebrow">全部资料</div>
            <h3><FolderOpen size={18} /> {tree.course.name}</h3>
          </div>
          <span>{allMaterials.length} 个文件</span>
        </div>
        <div className="folder-tree">
          {[...tree.chapters.map((chapter) => ({ id: chapter.id, title: chapter.title })), { id: null, title: "未归类" }].map((chapter) => {
            const chapterKey = `chapter:${chapter.id ?? "uncategorized"}`;
            const chapterMaterials = materialsForChapter(chapter.id);
            const open = !collapsed.has(chapterKey);
            return (
              <div key={chapterKey} className="folder-node">
                <button className="folder-row" onClick={() => toggle(chapterKey)}>
                  {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                  {open ? <FolderOpen size={16} /> : <Folder size={16} />}
                  <span>{chapter.title}</span>
                  <strong>{chapterMaterials.length}</strong>
                </button>
                {open && (
                  <div className="folder-children">
                    {tree.categories.map((category) => {
                      const sourceMaterials = chapterMaterials.filter((material) => material.source_type === category.id);
                      const sourceKey = `${chapterKey}:source:${category.id}`;
                      const sourceOpen = !collapsed.has(sourceKey);
                      return (
                        <div key={sourceKey} className="folder-node">
                          <button className="folder-row compact" onClick={() => toggle(sourceKey)}>
                            {sourceOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                            <Folder size={15} />
                            <span>{category.label}</span>
                            <strong>{sourceMaterials.length}</strong>
                          </button>
                          {sourceOpen && (
                            <div className="folder-children file-children">
                              {sourceMaterials.length === 0 && <div className="empty-file">暂无文件</div>}
                              {sourceMaterials.map((material) => (
                                <button
                                  key={material.id}
                                  className={selected?.id === material.id ? "file-node active" : "file-node"}
                                  onClick={() => onSelectMaterial(material)}
                                  title={material.original_filename}
                                >
                                  <FileText size={15} />
                                  <span>{material.original_filename}</span>
                                  <em>{material.chunk_count}</em>
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>
      <MaterialDetail material={selected} tree={tree} refresh={refresh} setError={setError} setOperation={setOperation} />
    </div>
  );
}

function MaterialDetail({
  material,
  tree,
  refresh,
  setError,
  setOperation,
}: {
  material: Material | null;
  tree: LibraryTree;
  refresh: () => Promise<void>;
  setError: (error: string) => void;
  setOperation: (operation: OperationStatus | null) => void;
}) {
  const [preview, setPreview] = useState<MaterialPreview | null>(null);
  const [previewMessage, setPreviewMessage] = useState("");
  const [qualityReports, setQualityReports] = useState<QualityReport[]>([]);
  const [qualityBusy, setQualityBusy] = useState(false);

  useEffect(() => {
    setPreview(null);
    setPreviewMessage("");
    setQualityReports([]);
    if (material?.id) {
      api<QualityReport[]>(`/api/materials/${material.id}/quality-reports`)
        .then(setQualityReports)
        .catch(() => setQualityReports([]));
    }
  }, [material?.id]);

  if (!material) {
    return <section className="surface material-detail"><h3>暂无资料</h3><p className="hint">先批量上传课件、历年卷或 Markdown 笔记。</p></section>;
  }

  const remove = async () => {
    try {
      await api(`/api/materials/${material.id}`, { method: "DELETE" });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const updateChapter = async (chapterId: string) => {
    try {
      await api(`/api/materials/${material.id}`, {
        method: "PATCH",
        body: JSON.stringify({ chapter_id: chapterId ? Number(chapterId) : null, tag_ids: material.tags.map((tag) => tag.id) }),
      });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const loadPreview = async () => {
    try {
      const payload = await api<MaterialPreview>(`/api/materials/${material.id}/preview`);
      setPreview(payload);
      setPreviewMessage(payload.truncated ? "文件较长，已展示前 200000 字符。" : "");
    } catch (err) {
      setPreview(null);
      setPreviewMessage(err instanceof Error ? err.message : String(err));
    }
  };

  const runQualityCheck = async () => {
    setQualityBusy(true);
    setOperation(operationTrace("quality-check", "Agent 工作轨迹", "running", [
      { label: "读取资料", detail: material.original_filename, status: "ready" },
      { label: "检测 RAG 入库质量", detail: "检查 chunk、乱码、重复率、章节和标签", status: "running" },
    ]));
    try {
      const report = await api<QualityReport>(`/api/materials/${material.id}/quality-check`, { method: "POST" });
      setQualityReports((items) => [report, ...items]);
      setOperation(operationTrace("quality-check", "Agent 工作轨迹", report.status === "poor" ? "error" : "ready", [
        { label: "读取资料", detail: material.original_filename, status: "ready" },
        { label: "检测 RAG 入库质量", detail: `评分 ${report.score}，状态 ${report.status}`, status: report.status === "poor" ? "error" : "ready" },
        { label: "保存检测报告", detail: "报告已写入资料质量记录", status: "ready" },
      ]));
    } catch (err) {
      setOperation(operationTrace("quality-check", "Agent 工作轨迹", "error", [
        { label: "质量检测失败", detail: err instanceof Error ? err.message : String(err), status: "error" },
      ]));
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setQualityBusy(false);
    }
  };

  return (
    <section className="surface material-detail">
      <div className="material-title-row">
        <div>
          <div className="eyebrow">资料详情</div>
          <h3><FileText size={18} /> {material.original_filename}</h3>
        </div>
        <div className="row-actions">
          <button className="secondary" onClick={runQualityCheck} disabled={qualityBusy}><Search size={16} /> 质量检测</button>
          <button className="secondary" onClick={loadPreview}><Eye size={16} /> 预览</button>
          <button className="danger" onClick={remove}><Trash2 size={16} /> 删除</button>
        </div>
      </div>
      <div className="material-facts">
        <span>{sourceLabels[material.source_type]}</span>
        <span>{material.status}</span>
        <span>{material.chunk_count} chunks</span>
        <span>{material.chapter_title || "未归类"}</span>
      </div>
      <div className="inline-form">
        <select value={material.chapter_id || ""} onChange={(event) => updateChapter(event.target.value)}>
          <option value="">未归类</option>
          {tree.chapters.map((chapter) => <option key={chapter.id} value={chapter.id}>{chapter.title}</option>)}
        </select>
        <button className="secondary" onClick={loadPreview}><Eye size={16} /> 查看 txt/md</button>
      </div>
      <div className="chips">{material.tags.map((tag) => <span key={tag.id} style={{ borderColor: tag.color }}>{tag.name}</span>)}</div>
      {material.error && <p className="error">{material.error}</p>}
      {previewMessage && <p className="hint">{previewMessage}</p>}
      {preview && (
        <div className="preview-panel">
          {preview.preview_type === "markdown" ? <Markdown content={preview.content} /> : <pre>{preview.content}</pre>}
        </div>
      )}
      {qualityReports[0] && <QualityReportCard report={qualityReports[0]} />}
    </section>
  );
}

function QualityReportCard({ report }: { report: QualityReport }) {
  return (
    <article className={`quality-card ${report.status}`}>
      <header>
        <strong>RAG 资料质量检测</strong>
        <span>{report.score}/100 · {report.status}</span>
      </header>
      {report.issues.length > 0 && (
        <div>
          <b>问题</b>
          <ul>{report.issues.map((issue) => <li key={issue}>{issue}</li>)}</ul>
        </div>
      )}
      {report.suggestions.length > 0 && (
        <div>
          <b>建议</b>
          <ul>{report.suggestions.map((suggestion) => <li key={suggestion}>{suggestion}</li>)}</ul>
        </div>
      )}
      {report.openclaw_summary && <p className="hint">OpenClaw 复核：{report.openclaw_summary}</p>}
    </article>
  );
}

function TreeButton({ active, onClick, icon, label, count }: { active: boolean; onClick: () => void; icon: React.ReactNode; label: string; count: number }) {
  return (
    <button className={active ? "tree-button active" : "tree-button"} onClick={onClick}>
      <span>{icon}</span>
      {label}
      <strong>{count}</strong>
    </button>
  );
}

function Overview({
  tree,
  refresh,
  setError,
  setSection,
  setOperation,
}: {
  tree: LibraryTree;
  refresh: () => Promise<void>;
  setError: (error: string) => void;
  setSection: (section: string) => void;
  setOperation: (operation: OperationStatus | null) => void;
}) {
  return (
    <div className="overview-grid">
      <UploadPanel tree={tree} refresh={refresh} setError={setError} setOperation={setOperation} />
      <StructurePanel tree={tree} refresh={refresh} setError={setError} />
      <div className="metric-band">
        {tree.categories.map((category) => (
          <button key={category.id} onClick={() => setSection(`source:${category.id}`)}>
            <span>{category.label}</span>
            <strong>{category.count}</strong>
          </button>
        ))}
      </div>
    </div>
  );
}

function UploadPanel({
  tree,
  refresh,
  setError,
  setOperation,
}: {
  tree: LibraryTree;
  refresh: () => Promise<void>;
  setError: (error: string) => void;
  setOperation: (operation: OperationStatus | null) => void;
}) {
  const [files, setFiles] = useState<FileList | null>(null);
  const [sourceType, setSourceType] = useState("lecture");
  const [chapterId, setChapterId] = useState("");
  const [tagIds, setTagIds] = useState<number[]>([]);
  const [result, setResult] = useState("");
  const [uploading, setUploading] = useState(false);
  const [fileStatuses, setFileStatuses] = useState<{ filename: string; status: string; error?: string | null }[]>([]);

  const upload = async () => {
    if (!files || files.length === 0) return;
    const form = new FormData();
    form.append("course_id", String(tree.course.id));
    form.append("source_type", sourceType);
    if (chapterId) form.append("chapter_id", chapterId);
    if (tagIds.length) form.append("tag_ids", tagIds.join(","));
    Array.from(files).forEach((file) => form.append("files", file));
    const selectedFiles = Array.from(files).map((file) => ({ filename: file.name, status: "入库中", error: null }));
    setFileStatuses(selectedFiles);
    setUploading(true);
    setOperation(operationTrace("material-upload", "Agent 工作轨迹", "running", [
      { label: "上传资料", detail: `正在处理 ${selectedFiles.length} 个文件`, status: "running" },
      { label: "解析并切分", detail: "入库后会生成知识库 chunk", status: "running" },
    ]));
    try {
      const payload = await api<any>("/api/materials/batch", { method: "POST", body: form });
      setFileStatuses(
        (payload.results || []).map((item: any) => ({
          filename: item.filename,
          status: item.status === "ready" ? "成功" : "失败",
          error: item.error,
        })),
      );
      setOperation(operationTrace("material-upload", "Agent 工作轨迹", payload.error ? "error" : "ready", [
        { label: "上传资料", detail: `${selectedFiles.length} 个文件已提交`, status: "ready" },
        { label: "解析并切分", detail: `成功 ${payload.ready} 个，失败 ${payload.error} 个`, status: payload.error ? "error" : "ready" },
      ]));
      setResult(`上传完成：成功 ${payload.ready}，失败 ${payload.error}`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setOperation(operationTrace("material-upload", "Agent 工作轨迹", "error", [
        { label: "资料入库失败", detail: err instanceof Error ? err.message : String(err), status: "error" },
      ]));
    } finally {
      setUploading(false);
    }
  };

  return (
    <section className="surface">
      <h3><FilePlus2 size={18} /> 批量入库</h3>
      <div className="form-grid">
        <select value={sourceType} onChange={(event) => setSourceType(event.target.value)}>
          {Object.entries(sourceLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <select value={chapterId} onChange={(event) => setChapterId(event.target.value)}>
          <option value="">未归类</option>
          {tree.chapters.map((chapter) => <option key={chapter.id} value={chapter.id}>{chapter.title}</option>)}
        </select>
        <input
          type="file"
          multiple
          accept=".pdf,.ppt,.pptx,.md,.txt,.tex"
          onChange={(event) => {
            setFiles(event.target.files);
            setFileStatuses(Array.from(event.target.files || []).map((file) => ({ filename: file.name, status: "等待", error: null })));
          }}
        />
      </div>
      <div className="tag-row">
        {tree.tags.map((tag) => (
          <label key={tag.id} style={{ borderColor: tag.color }}>
            <input
              type="checkbox"
              checked={tagIds.includes(tag.id)}
              onChange={(event) => setTagIds((ids) => event.target.checked ? [...ids, tag.id] : ids.filter((id) => id !== tag.id))}
            />
            {tag.name}
          </label>
        ))}
      </div>
      <button onClick={upload} disabled={uploading}><FilePlus2 size={18} /> 上传并入库</button>
      {fileStatuses.length > 0 && (
        <div className="upload-status-list">
          {fileStatuses.map((item) => (
            <div key={item.filename} className={`upload-status ${item.status === "失败" ? "error-state" : item.status === "成功" ? "done-state" : ""}`}>
              <span>{item.filename}</span>
              <strong>{item.status}</strong>
              {item.error && <em>{item.error}</em>}
            </div>
          ))}
        </div>
      )}
      {result && <p className="hint">{result}</p>}
    </section>
  );
}

function StructurePanel({ tree, refresh, setError }: { tree: LibraryTree; refresh: () => Promise<void>; setError: (error: string) => void }) {
  const [chapterTitle, setChapterTitle] = useState("");
  const [tagName, setTagName] = useState("");

  const createChapter = async () => {
    if (!chapterTitle.trim()) return;
    try {
      await api("/api/chapters", { method: "POST", body: JSON.stringify({ course_id: tree.course.id, title: chapterTitle }) });
      setChapterTitle("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const createTag = async () => {
    if (!tagName.trim()) return;
    try {
      await api("/api/tags", { method: "POST", body: JSON.stringify({ course_id: tree.course.id, name: tagName, color: "#E799B0" }) });
      setTagName("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <section className="surface">
      <h3><Tags size={18} /> 章节与标签</h3>
      <div className="inline-form">
        <input value={chapterTitle} onChange={(event) => setChapterTitle(event.target.value)} placeholder="新增章节，如 第一章 网络概述" />
        <button onClick={createChapter}>新增章节</button>
      </div>
      <div className="inline-form">
        <input value={tagName} onChange={(event) => setTagName(event.target.value)} placeholder="新增标签，如 高频考点" />
        <button onClick={createTag}>新增标签</button>
      </div>
      <div className="chips">
        {tree.chapters.map((chapter) => <span key={chapter.id}>{chapter.title}</span>)}
        {tree.tags.map((tag) => <span key={tag.id} style={{ borderColor: tag.color }}>{tag.name}</span>)}
      </div>
    </section>
  );
}

function MaterialManager({
  tree,
  materials,
  query,
  setQuery,
  chapterFilter,
  setChapterFilter,
  tagFilter,
  setTagFilter,
  refresh,
  setError,
}: {
  course: Course;
  tree: LibraryTree;
  materials: Material[];
  query: string;
  setQuery: (query: string) => void;
  chapterFilter: number | "";
  setChapterFilter: (value: number | "") => void;
  tagFilter: number | "";
  setTagFilter: (value: number | "") => void;
  refresh: () => Promise<void>;
  setError: (error: string) => void;
}) {
  const remove = async (id: number) => {
    try {
      await api(`/api/materials/${id}`, { method: "DELETE" });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const updateChapter = async (material: Material, chapterId: string) => {
    try {
      await api(`/api/materials/${material.id}`, {
        method: "PATCH",
        body: JSON.stringify({ chapter_id: chapterId ? Number(chapterId) : null, tag_ids: material.tags.map((tag) => tag.id) }),
      });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  return (
    <section className="surface">
      <div className="detail-toolbar">
        <div className="searchbox"><Search size={16} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索文件名或备注" /></div>
        <select value={chapterFilter} onChange={(event) => setChapterFilter(event.target.value ? Number(event.target.value) : "")}>
          <option value="">全部章节</option>
          {tree.chapters.map((chapter) => <option key={chapter.id} value={chapter.id}>{chapter.title}</option>)}
        </select>
        <select value={tagFilter} onChange={(event) => setTagFilter(event.target.value ? Number(event.target.value) : "")}>
          <option value="">全部标签</option>
          {tree.tags.map((tag) => <option key={tag.id} value={tag.id}>{tag.name}</option>)}
        </select>
      </div>
      <div className="data-list">
        {materials.map((material) => (
          <article key={material.id} className="data-row">
            <div>
              <h3>{material.original_filename}</h3>
              <p>{sourceLabels[material.source_type]} · {material.status} · {material.chunk_count} chunks · {material.chapter_title || "未归类"}</p>
              <div className="chips">{material.tags.map((tag) => <span key={tag.id} style={{ borderColor: tag.color }}>{tag.name}</span>)}</div>
            </div>
            <div className="row-actions">
              <select value={material.chapter_id || ""} onChange={(event) => updateChapter(material, event.target.value)}>
                <option value="">未归类</option>
                {tree.chapters.map((chapter) => <option key={chapter.id} value={chapter.id}>{chapter.title}</option>)}
              </select>
              <button className="danger" onClick={() => remove(material.id)}><Trash2 size={16} /> 删除</button>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function WrongList({ items, refresh }: { items: WrongQuestion[]; refresh: () => Promise<void> }) {
  const remove = async (id: number) => {
    await api(`/api/wrong-questions/${id}`, { method: "DELETE" });
    await refresh();
  };
  return <EntityList title="错题本" items={items.map((item) => ({ id: item.id, title: item.question, meta: `${item.status} · ${item.knowledge_points || "-"}` }))} onDelete={remove} />;
}

function ScopeList({ course, status, items, refresh }: { course: Course; status: "required" | "excluded"; items: ScopeItem[]; refresh: () => Promise<void> }) {
  const [topic, setTopic] = useState("");
  const add = async () => {
    if (!topic.trim()) return;
    await api("/api/exam-scope", { method: "POST", body: JSON.stringify({ course_id: course.id, topic, status }) });
    setTopic("");
    await refresh();
  };
  const remove = async (id: number) => {
    await api(`/api/exam-scope/${id}`, { method: "DELETE" });
    await refresh();
  };
  return (
    <section className="surface">
      <div className="inline-form">
        <input value={topic} onChange={(event) => setTopic(event.target.value)} placeholder={`新增${status === "required" ? "必考点" : "不考点"}`} />
        <button onClick={add}>保存</button>
      </div>
      <EntityList title={status === "required" ? "必考点" : "不考点"} items={items.map((item) => ({ id: item.id, title: item.topic, meta: item.evidence || "" }))} onDelete={remove} />
    </section>
  );
}

function MockList({ items }: { items: MockExam[] }) {
  return <EntityList title="模拟卷" items={items.map((item) => ({ id: item.id, title: item.title, meta: `${item.format} · ${item.created_at}` }))} />;
}

function EntityList({ title, items, onDelete }: { title: string; items: { id: number; title: string; meta: string }[]; onDelete?: (id: number) => void }) {
  return (
    <section className="surface">
      <h3>{title}</h3>
      <div className="data-list">
        {items.map((item) => (
          <article key={item.id} className="data-row">
            <div>
              <h3>{item.title}</h3>
              <p>{item.meta}</p>
            </div>
            {onDelete && <button className="danger" onClick={() => onDelete(item.id)}><Trash2 size={16} /> 删除</button>}
          </article>
        ))}
      </div>
    </section>
  );
}

function ExamCalendarPage({
  schedules,
  calendar,
  refresh,
  setError,
  setOperation,
  setLatestUsage,
}: {
  schedules: ExamSchedule[];
  calendar: StudyCalendar | null;
  refresh: () => Promise<void>;
  setError: (error: string) => void;
  setOperation: (operation: OperationStatus | null) => void;
  setLatestUsage: (usage: TokenUsage | null) => void;
}) {
  const [drafts, setDrafts] = useState<Record<number, ExamSchedule>>({});
  const [focus, setFocus] = useState("根据全部考试安排生成考前每日三时段复习计划");
  const [busy, setBusy] = useState(false);
  const [dailyPlans, setDailyPlans] = useState<Record<string, DailyStudyPlan>>({});
  const [dailyBusy, setDailyBusy] = useState<string | null>(null);
  const [selectedPlanDate, setSelectedPlanDate] = useState<string | null>(null);
  const [drawerCollapsed, setDrawerCollapsed] = useState(false);

  useEffect(() => {
    setDrafts(Object.fromEntries(schedules.map((schedule) => [schedule.course_id, { ...schedule }])));
  }, [schedules]);

  useEffect(() => {
    if (!calendar?.id) {
      setDailyPlans({});
      setSelectedPlanDate(null);
      return;
    }
    api<DailyStudyPlan[]>(`/api/daily-study-plans?calendar_id=${calendar.id}`)
      .then((plans) => {
        const latestByDate: Record<string, DailyStudyPlan> = {};
        plans.forEach((plan) => {
          if (!latestByDate[plan.plan_date]) latestByDate[plan.plan_date] = plan;
        });
        setDailyPlans(latestByDate);
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [calendar?.id]);

  const saveSchedule = async (courseId: number) => {
    const draft = drafts[courseId];
    if (!draft) return;
    try {
      await api(`/api/exam-schedules/${courseId}`, {
        method: "PUT",
        body: JSON.stringify({
          exam_at: draft.exam_at || null,
          location: draft.location || null,
          notes: draft.notes || null,
          review_enabled: draft.review_enabled,
        }),
      });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const generate = async (replan: boolean) => {
    setBusy(true);
    setOperation(operationTrace("exam-calendar", "Agent 工作轨迹", "running", [
      { label: "汇总考试安排", detail: "读取参与复习的课程和排考时间", status: "running" },
      { label: "汇总课程资料", detail: "准备资料、错题、考点和模拟卷上下文", status: "running" },
    ]));
    try {
      setOperation(operationTrace("exam-calendar", "Agent 工作轨迹", "running", [
        { label: "汇总考试安排", detail: "已读取考试时间", status: "ready" },
        { label: "汇总课程资料", detail: "已准备跨课程上下文", status: "ready" },
        { label: "调用 OpenClaw", detail: replan ? "重排未完成和未来任务" : "生成每日三时段 todo", status: "running" },
      ]));
      const result = await api<any>("/api/openclaw/exam-calendar", {
        method: "POST",
        body: JSON.stringify({ focus, replan }),
      });
      if (result.usage) setLatestUsage(result.usage);
      setOperation(operationTrace("exam-calendar", "Agent 工作轨迹", "ready", [
        { label: "汇总考试安排", detail: "已读取考试时间", status: "ready" },
        { label: "调用 OpenClaw", detail: "全局复习日历已生成", status: "ready" },
        { label: "保存任务", detail: `${result.tasks?.length || 0} 个 todo 已保存`, status: "ready" },
      ], result.usage));
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setOperation(operationTrace("exam-calendar", "Agent 工作轨迹", "error", [
        { label: "日历生成失败", detail: err instanceof Error ? err.message : String(err), status: "error" },
      ]));
    } finally {
      setBusy(false);
    }
  };

  const updateTask = async (task: StudyTask) => {
    setOperation(operationTrace("task-update", "Agent 工作轨迹", "running", [
      { label: "更新任务状态", detail: `${task.task_date} ${slotLabel(task.slot)}`, status: "running" },
    ]));
    try {
      await api(`/api/study-tasks/${task.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: task.status === "done" ? "pending" : "done" }),
      });
      setOperation(operationTrace("task-update", "Agent 工作轨迹", "ready", [
        { label: "更新任务状态", detail: "复习 todo 已保存", status: "ready" },
      ]));
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setOperation(operationTrace("task-update", "Agent 工作轨迹", "error", [
        { label: "任务更新失败", detail: err instanceof Error ? err.message : String(err), status: "error" },
      ]));
    }
  };

  const generateDailyPlan = async (day: string) => {
    if (!calendar?.id) return;
    setDailyBusy(day);
    setSelectedPlanDate(day);
    setDrawerCollapsed(false);
    setOperation(operationTrace("daily-plan", "Agent 工作轨迹", "running", [
      { label: "读取当天 todo", detail: day, status: "running" },
      { label: "准备课程上下文", detail: "汇总资料、错题、考点和知识库片段", status: "running" },
    ]));
    try {
      setOperation(operationTrace("daily-plan", "Agent 工作轨迹", "running", [
        { label: "读取当天 todo", detail: day, status: "ready" },
        { label: "准备课程上下文", detail: "上下文已准备", status: "ready" },
        { label: "调用 OpenClaw", detail: "生成上午、下午、晚上详细 Markdown", status: "running" },
      ]));
      const result = await api<any>("/api/openclaw/daily-plan", {
        method: "POST",
        body: JSON.stringify({ calendar_id: calendar.id, plan_date: day, focus: `细化 ${day} 的上午、下午、晚上复习安排` }),
      });
      if (result.usage) setLatestUsage(result.usage);
      setDailyPlans((items) => ({ ...items, [day]: result.plan }));
      setOperation(operationTrace("daily-plan", "Agent 工作轨迹", "ready", [
        { label: "读取当天 todo", detail: day, status: "ready" },
        { label: "调用 OpenClaw", detail: "当天详细计划已生成", status: "ready" },
        { label: "保存 Markdown", detail: "右侧窗口已打开", status: "ready" },
      ], result.usage));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setOperation(operationTrace("daily-plan", "Agent 工作轨迹", "error", [
        { label: "当天计划生成失败", detail: err instanceof Error ? err.message : String(err), status: "error" },
      ]));
    } finally {
      setDailyBusy(null);
    }
  };

  const today = new Date().toISOString().slice(0, 10);
  const tasks = calendar?.tasks || [];
  const unfinishedDue = tasks.some((task) => task.status !== "done" && task.task_date <= today);
  const dates = Array.from(new Set(tasks.map((task) => task.task_date))).sort();
  const selectedPlan = selectedPlanDate ? dailyPlans[selectedPlanDate] : null;

  return (
    <section className="calendar-page">
      <header className="section-header">
        <div>
          <div className="eyebrow">OpenClaw 全局编排</div>
          <h2>考试安排与复习日历</h2>
        </div>
        <div className="actions">
          <button className="secondary" onClick={() => refresh()}><RefreshCw size={18} /> 刷新</button>
          <button onClick={() => generate(false)} disabled={busy}><CalendarDays size={18} /> 生成日历</button>
        </div>
      </header>

      <section className="surface">
        <h3><Clock3 size={18} /> 排考时间</h3>
        <div className="schedule-grid">
          {schedules.map((schedule) => {
            const draft = drafts[schedule.course_id] || schedule;
            return (
              <article key={schedule.course_id} className={draft.review_enabled ? "schedule-card" : "schedule-card muted-card"}>
                <div className="schedule-title">
                  <div>
                    <strong>{schedule.course_name}</strong>
                    <span>{schedule.course_code || "Course"}</span>
                  </div>
                  <label className="switch-row">
                    <input
                      type="checkbox"
                      checked={draft.review_enabled}
                      onChange={(event) => setDrafts((items) => ({ ...items, [schedule.course_id]: { ...draft, review_enabled: event.target.checked } }))}
                    />
                    参与复习
                  </label>
                </div>
                <input
                  type="datetime-local"
                  value={(draft.exam_at || "").slice(0, 16)}
                  onChange={(event) => setDrafts((items) => ({ ...items, [schedule.course_id]: { ...draft, exam_at: event.target.value } }))}
                />
                <input
                  value={draft.location || ""}
                  onChange={(event) => setDrafts((items) => ({ ...items, [schedule.course_id]: { ...draft, location: event.target.value } }))}
                  placeholder="考试地点"
                />
                <input
                  value={draft.notes || ""}
                  onChange={(event) => setDrafts((items) => ({ ...items, [schedule.course_id]: { ...draft, notes: event.target.value } }))}
                  placeholder="备注，如闭卷、重点章节"
                />
                <button className="secondary" onClick={() => saveSchedule(schedule.course_id)}>保存排考</button>
              </article>
            );
          })}
        </div>
      </section>

      <section className="surface">
        <h3><Bot size={18} /> OpenClaw 日历生成</h3>
        <div className="calendar-compose">
          <textarea value={focus} onChange={(event) => setFocus(event.target.value)} />
          <div className="calendar-actions">
            <button onClick={() => generate(false)} disabled={busy}><Bot size={18} /> 生成全局计划</button>
            <button className={unfinishedDue ? "" : "secondary"} onClick={() => generate(true)} disabled={busy}>
              <RefreshCw size={18} /> 重排未完成
            </button>
          </div>
        </div>
        {unfinishedDue && <p className="warning-line">有今天或过去日期未完成的任务，建议重排未完成计划。</p>}
        {calendar?.summary_markdown && <div className="calendar-summary"><Markdown content={calendar.summary_markdown} /></div>}
      </section>

      <div className={selectedPlanDate && !drawerCollapsed ? "calendar-layout with-drawer" : "calendar-layout"}>
        <section className="calendar-board">
          {dates.length === 0 && <div className="surface"><p className="hint">暂无复习任务。先填写排考时间，再生成 OpenClaw 全局计划。</p></div>}
          {dates.map((day) => (
            <article key={day} className={selectedPlanDate === day ? "day-card active" : "day-card"} onClick={() => setSelectedPlanDate(day)}>
              <header>
                <strong>{day}</strong>
                <span>{day < today ? "已过" : day === today ? "今天" : "待复习"}</span>
              </header>
              <div className="daily-plan-actions">
                <button className="secondary compact" onClick={(event) => { event.stopPropagation(); generateDailyPlan(day); }} disabled={dailyBusy === day || busy}>
                  <Bot size={16} /> {dailyPlans[day] ? "重新生成当天详细计划" : "生成当天详细计划"}
                </button>
                {dailyPlans[day] && (
                  <button className="secondary compact" onClick={(event) => { event.stopPropagation(); setSelectedPlanDate(day); setDrawerCollapsed(false); }}>
                    <Eye size={16} /> 右侧预览
                  </button>
                )}
              </div>
              {dailyPlans[day] && <p className="daily-plan-chip">已生成详细 Markdown 计划</p>}
              {(["morning", "afternoon", "evening"] as const).map((slot) => (
                <div key={slot} className="slot-block">
                  <div className="slot-title">{slotLabel(slot)}</div>
                  {tasks.filter((task) => task.task_date === day && task.slot === slot).map((task) => (
                    <button key={task.id} className={task.status === "done" ? "task-item done" : "task-item"} onClick={(event) => { event.stopPropagation(); updateTask(task); }}>
                      <CheckCircle2 size={16} />
                      <span>
                        <strong>{task.course_name || "综合复习"} · {task.title}</strong>
                        {task.detail && <em>{task.detail}</em>}
                      </span>
                    </button>
                  ))}
                </div>
              ))}
            </article>
          ))}
        </section>

        {selectedPlanDate && !drawerCollapsed && (
          <aside className="daily-plan-drawer">
            <header>
              <div>
                <div className="eyebrow">当天详细计划</div>
                <h3>{selectedPlanDate}</h3>
              </div>
              <button className="secondary compact" onClick={() => setDrawerCollapsed(true)}><ChevronRight size={16} /> 折叠</button>
            </header>
            {selectedPlan ? (
              <div className={selectedPlan.status === "error" ? "daily-plan-preview error-state" : "daily-plan-preview"}>
                <div className="preview-meta">
                  <span>{selectedPlan.status === "ready" ? "OpenClaw 当天计划" : selectedPlan.status}</span>
                  <UsageBadge usage={selectedPlan.usage} />
                </div>
                {selectedPlan.error ? <p className="warning-line">{selectedPlan.error}</p> : <Markdown content={selectedPlan.markdown || ""} />}
              </div>
            ) : (
              <div className="empty-drawer">
                <p className="hint">这一天还没有详细 Markdown 计划。</p>
                <button onClick={() => generateDailyPlan(selectedPlanDate)} disabled={!!dailyBusy || busy}><Bot size={16} /> 生成当天详细计划</button>
              </div>
            )}
          </aside>
        )}
        {selectedPlanDate && drawerCollapsed && (
          <button className="drawer-reopen" onClick={() => setDrawerCollapsed(false)}><ChevronLeftIcon /> 打开当天计划</button>
        )}
      </div>
    </section>
  );
}

function ChevronLeftIcon() {
  return <ChevronRight size={16} style={{ transform: "rotate(180deg)" }} />;
}

function slotLabel(slot: StudyTask["slot"]) {
  if (slot === "morning") return "上午";
  if (slot === "afternoon") return "下午";
  return "晚上";
}

function KnowledgeMap({ graph, tree, onSelect }: { graph: Graph; tree: LibraryTree; onSelect: (node: GraphNode) => void }) {
  const nodesByType = (type: string) => graph.nodes.filter((node) => node.type === type);
  const courseNode = graph.nodes.find((node) => node.type === "course");
  const collectionNodes = graph.nodes.filter((node) => ["collection", "wrong", "required", "excluded", "mock"].includes(node.type));
  const materialCount = tree.categories.reduce((sum, category) => sum + category.count, 0);
  return (
    <section className="surface graph-surface">
      <h3><GitBranch size={18} /> 可点击知识地图</h3>
      <div className="map-board">
        {courseNode && (
          <button className="map-card course-card" onClick={() => onSelect(courseNode)}>
            <span className="map-kind">课程中心</span>
            <strong>{courseNode.label}</strong>
            <em>{tree.chapters.length} 章节 · {materialCount} 资料 · {graph.edges.length} 关系</em>
          </button>
        )}
        <MapLane title="章节" nodes={nodesByType("chapter")} onSelect={onSelect} empty="暂无章节" />
        <MapLane title="资料类型" nodes={nodesByType("category")} onSelect={onSelect} empty="暂无分类" />
        <MapLane title="文件资料" nodes={nodesByType("material")} onSelect={onSelect} empty="暂无文件" />
        <MapLane title="标签" nodes={nodesByType("tag")} onSelect={onSelect} empty="暂无标签" />
        <MapLane title="学习对象" nodes={collectionNodes} onSelect={onSelect} empty="暂无错题/考点/模拟卷" />
      </div>
    </section>
  );
}

function MapLane({ title, nodes, onSelect, empty }: { title: string; nodes: GraphNode[]; onSelect: (node: GraphNode) => void; empty: string }) {
  return (
    <div className="map-lane">
      <div className="map-lane-title">{title}<span>{nodes.length}</span></div>
      <div className="map-card-grid">
        {nodes.length === 0 && <p className="hint">{empty}</p>}
        {nodes.slice(0, 60).map((node) => (
          <button key={node.id} className={`map-card ${node.type}`} onClick={() => onSelect(node)} title={node.label}>
            <span className="map-kind">{mapTypeLabel(node.type)}</span>
            <strong>{node.label}</strong>
          </button>
        ))}
      </div>
    </div>
  );
}

function mapTypeLabel(type: string) {
  const labels: Record<string, string> = {
    chapter: "章节",
    category: "分类",
    material: "文件",
    tag: "标签",
    collection: "集合",
    wrong: "错题",
    required: "必考",
    excluded: "不考",
    mock: "模拟卷",
  };
  return labels[type] || type;
}

function OpenClawPlanner({
  course,
  tree,
  refresh,
  setError,
  setOperation,
  setLatestUsage,
}: {
  course: Course;
  tree: LibraryTree;
  refresh: () => Promise<void>;
  setError: (error: string) => void;
  setOperation: (operation: OperationStatus | null) => void;
  setLatestUsage: (usage: TokenUsage | null) => void;
}) {
  const [focus, setFocus] = useState(`整理${course.name}并生成 7 天复习计划`);
  const [days, setDays] = useState(7);
  const [plan, setPlan] = useState(tree.collections.openclaw_runs.items.find((run) => run.status === "ready")?.response || "");
  const [selectedRun, setSelectedRun] = useState<OpenClawRun | null>(tree.collections.openclaw_runs.items[0] || null);
  const [busy, setBusy] = useState(false);
  const generate = async () => {
    setBusy(true);
    setOperation(operationTrace("openclaw-study-plan", "Agent 工作轨迹", "running", [
      { label: "汇总课程资料", detail: "读取资料、错题、考点和知识库片段", status: "running" },
      { label: "构造 Prompt", detail: "准备 OpenClaw 复习规划任务", status: "running" },
    ]));
    try {
      setOperation(operationTrace("openclaw-study-plan", "Agent 工作轨迹", "running", [
        { label: "汇总课程资料", detail: "课程上下文已准备", status: "ready" },
        { label: "调用 OpenClaw", detail: "正在生成 Markdown 复习计划", status: "running" },
      ]));
      const result = await api<any>("/api/openclaw/study-plan", {
        method: "POST",
        body: JSON.stringify({ course_id: course.id, horizon_days: days, focus }),
      });
      setPlan(result.plan || result.openclaw?.error || "");
      if (result.run) setSelectedRun(result.run);
      if (result.usage) setLatestUsage(result.usage);
      const steps = result.run?.steps?.length ? result.run.steps : [
        { label: "调用 OpenClaw", detail: "复习规划已生成", status: "ready" },
        { label: "保存审计日志", detail: "Markdown 计划已保存到 OpenClaw 记录", status: "ready" },
      ];
      setOperation(operationTrace("openclaw-study-plan", "Agent 工作轨迹", result.status === "ready" ? "ready" : "error", steps, result.usage));
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setOperation(operationTrace("openclaw-study-plan", "Agent 工作轨迹", "error", [
        { label: "复习规划生成失败", detail: err instanceof Error ? err.message : String(err), status: "error" },
      ]));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="planner">
      <header className="section-header">
        <div>
          <div className="eyebrow">OpenClaw Agent</div>
          <h2>{course.name} 复习规划</h2>
        </div>
        <button onClick={() => window.print()}><Printer size={18} /> 打印报告</button>
      </header>
      <div className="planner-grid">
        <section className="surface">
          <textarea value={focus} onChange={(event) => setFocus(event.target.value)} />
          <input type="number" min={1} max={60} value={days} onChange={(event) => setDays(Number(event.target.value))} />
          <button onClick={generate} disabled={busy}>{busy ? <RefreshCw size={18} /> : <Bot size={18} />} 生成复习计划</button>
          <div className="data-list">
            {tree.collections.openclaw_runs.items.map((run) => (
              <button key={run.id} className="run-button" onClick={() => { setPlan(run.response || run.error || ""); setSelectedRun(run); }}>
                {run.status} · {run.created_at}
              </button>
            ))}
          </div>
          <OpenClawAuditPanel run={selectedRun} />
        </section>
        <section className="surface markdown-frame">
          <Markdown content={plan || "暂无复习计划。"} />
        </section>
      </div>
    </section>
  );
}

function OpenClawAuditPanel({ run }: { run: OpenClawRun | null }) {
  if (!run) {
    return (
      <article className="audit-card">
        <header>
          <div>
            <strong>OpenClaw 审计日志</strong>
            <span>暂无运行记录</span>
          </div>
        </header>
        <p className="hint">生成一次复习计划后，这里会展示 OpenClaw 的上下文收集、CLI 调用、输出解析和保存步骤。</p>
      </article>
    );
  }
  return (
    <article className="audit-card">
      <header>
        <div>
          <strong>OpenClaw 审计日志</strong>
          <span>run #{run.id} · {run.status}</span>
        </div>
        <UsageBadge usage={run.usage} />
      </header>
      <div className="audit-meta">
        <span>{run.task_type}</span>
        {run.session_key && <span>{run.session_key}</span>}
        {run.duration_ms != null && <span>{run.duration_ms} ms</span>}
      </div>
      <ol className="audit-steps">
        {(run.steps || []).map((step, index) => (
          <li key={`${step.label}-${index}`} className={step.status}>
            <span />
            <div>
              <strong>{step.label}</strong>
              <em>{step.detail}</em>
            </div>
          </li>
        ))}
      </ol>
      {run.error && <p className="warning-line">{run.error}</p>}
    </article>
  );
}

function CourseReport({ course, report, tree }: { course: Course; report: string; tree: LibraryTree }) {
  return (
    <section>
      <header className="section-header no-print">
        <div>
          <div className="eyebrow">打印报告</div>
          <h2>{course.name}</h2>
        </div>
        <button onClick={() => window.print()}><Printer size={18} /> 打印整门课程报告</button>
      </header>
      <article className="print-report">
        <Markdown content={report} />
        <h2>资料清单</h2>
        <table>
          <thead><tr><th>文件</th><th>类型</th><th>章节</th><th>标签</th></tr></thead>
          <tbody>
            {tree.categories.flatMap((category) => category.items).map((material) => (
              <tr key={material.id}>
                <td>{material.original_filename}</td>
                <td>{sourceLabels[material.source_type]}</td>
                <td>{material.chapter_title || "未归类"}</td>
                <td>{material.tags.map((tag) => tag.name).join("、") || "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </article>
    </section>
  );
}

function Markdown({ content }: { content: string }) {
  const blocks = parseMarkdown(content || "");
  return <div className="markdown">{blocks.map((block, index) => renderBlock(block, index))}</div>;
}

type MdBlock =
  | { type: "heading"; level: number; text: string }
  | { type: "paragraph"; text: string }
  | { type: "quote"; text: string }
  | { type: "list"; items: string[] }
  | { type: "code"; text: string }
  | { type: "table"; rows: string[][] };

function parseMarkdown(markdown: string): MdBlock[] {
  const lines = markdown.replace(/\r\n/g, "\n").split("\n");
  const blocks: MdBlock[] = [];
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (!line.trim()) continue;
    if (line.startsWith("```")) {
      const code: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].startsWith("```")) code.push(lines[i++]);
      blocks.push({ type: "code", text: code.join("\n") });
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      blocks.push({ type: "heading", level: heading[1].length, text: heading[2] });
      continue;
    }
    if (line.startsWith(">")) {
      blocks.push({ type: "quote", text: line.replace(/^>\s?/, "") });
      continue;
    }
    if (line.includes("|") && lines[i + 1]?.includes("---")) {
      const rows: string[][] = [];
      rows.push(splitTable(line));
      i += 2;
      while (i < lines.length && lines[i].includes("|")) rows.push(splitTable(lines[i++]));
      i -= 1;
      blocks.push({ type: "table", rows });
      continue;
    }
    if (/^\s*(-|\d+\.)\s+/.test(line)) {
      const items = [line.replace(/^\s*(-|\d+\.)\s+/, "")];
      while (i + 1 < lines.length && /^\s*(-|\d+\.)\s+/.test(lines[i + 1])) {
        i += 1;
        items.push(lines[i].replace(/^\s*(-|\d+\.)\s+/, ""));
      }
      blocks.push({ type: "list", items });
      continue;
    }
    const para = [line];
    while (i + 1 < lines.length && lines[i + 1].trim() && !/^(#{1,4})\s+/.test(lines[i + 1]) && !/^\s*(-|\d+\.)\s+/.test(lines[i + 1]) && !lines[i + 1].includes("|")) {
      i += 1;
      para.push(lines[i]);
    }
    blocks.push({ type: "paragraph", text: para.join(" ") });
  }
  return blocks;
}

function splitTable(line: string) {
  return line.split("|").map((cell) => cell.trim()).filter(Boolean);
}

function renderInline(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, index) => part.startsWith("**") && part.endsWith("**") ? <strong key={index}>{part.slice(2, -2)}</strong> : <React.Fragment key={index}>{part}</React.Fragment>);
}

function renderBlock(block: MdBlock, index: number) {
  if (block.type === "heading") {
    if (block.level <= 1) return <h2 key={index}>{renderInline(block.text)}</h2>;
    if (block.level === 2) return <h3 key={index}>{renderInline(block.text)}</h3>;
    return <h4 key={index}>{renderInline(block.text)}</h4>;
  }
  if (block.type === "paragraph") return <p key={index}>{renderInline(block.text)}</p>;
  if (block.type === "quote") return <blockquote key={index}>{renderInline(block.text)}</blockquote>;
  if (block.type === "list") return <ul key={index}>{block.items.map((item, i) => <li key={i}>{renderInline(item)}</li>)}</ul>;
  if (block.type === "code") return <pre key={index}><code>{block.text}</code></pre>;
  return (
    <table key={index}>
      <thead><tr>{block.rows[0].map((cell, i) => <th key={i}>{renderInline(cell)}</th>)}</tr></thead>
      <tbody>{block.rows.slice(1).map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{renderInline(cell)}</td>)}</tr>)}</tbody>
    </table>
  );
}

createRoot(document.getElementById("root")!).render(<App />);

