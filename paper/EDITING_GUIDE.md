# TeX 论文编辑教程

本文档说明如何在 Overleaf 和本地 WSL 环境中编辑 `paper/main.tex`。

## 文件结构

```text
course-rag-agent/
├── Paper_pic/              # 论文截图与流程图，文件名建议使用英文
└── paper/
    ├── main.tex            # 论文主文件
    ├── references.bib      # 参考文献
    ├── system_flow.mmd     # Mermaid 系统流程图源码
    └── EDITING_GUIDE.md    # 本教程
```

`main.tex` 已设置：

```tex
\graphicspath{{../Paper_pic/}{figures/}}
```

因此图片优先放到项目根目录的 `Paper_pic/`。如果图片暂时不存在，PDF 中会显示占位框，不会阻塞编译。

## Overleaf 编辑流程

1. 在本地压缩 `paper/` 目录；如果已经准备好图片，也把 `Paper_pic/` 一起放进压缩包。
2. 打开 Overleaf，创建 Blank Project，并上传压缩包。
3. 在 Overleaf 左上角 Menu 中设置：
   - Main document: `main.tex`
   - Compiler: `XeLaTeX`
   - TeX Live: 默认最新版即可
4. 点击 Recompile。首次使用参考文献时，Overleaf 会自动处理 biber；如果参考文献未出现，连续重新编译一次。
5. 从 Overleaf 下载源码时，使用 Download as ZIP，再覆盖回本地 `paper/`。

同步原则：同一时间只在一个地方编辑。若当天在 Overleaf 改过，就先下载 ZIP 回本地；若当天在本地改过，就重新上传 ZIP 到 Overleaf。

## 本地 WSL 编辑流程

当前项目位于：

```bash
/home/syynia/course-rag-agent
```

推荐使用 VS Code + Remote WSL：

```bash
cd /home/syynia/course-rag-agent
code .
```

VS Code 建议安装：

- Remote - WSL
- LaTeX Workshop

如果尚未安装 LaTeX 工具链，在 Ubuntu 22.04 WSL 中执行：

```bash
sudo apt update
sudo apt install -y texlive-xetex texlive-latex-extra texlive-lang-chinese texlive-bibtex-extra latexmk biber
```

本地编译命令：

```bash
cd /home/syynia/course-rag-agent/paper
latexmk -xelatex -interaction=nonstopmode -file-line-error main.tex
```

清理辅助文件：

```bash
latexmk -C
```

## 图片准备

建议截图文件名：

- `frontend_home.png`
- `library_workspace.png`
- `rag_answer_citations.png`
- `knowledge_map.png`
- `openclaw_planner.png`
- `system_flow.png`

Mermaid 流程图可用 VS Code 插件、Mermaid CLI 或在线 Mermaid 渲染器把 `paper/system_flow.mmd` 导出为 `Paper_pic/system_flow.png`。

## 常见问题

中文无法显示：确认使用 XeLaTeX，不要使用 pdfLaTeX。

参考文献不显示：确认 `references.bib` 与 `main.tex` 在同一目录，并使用 biber。Overleaf 通常会自动处理；本地用 `latexmk -xelatex main.tex` 即可。

图片不显示：确认图片位于 `Paper_pic/` 或 `paper/figures/`，文件名与 `main.tex` 中完全一致。

路径出错：不要把图片命名为中文、带空格或特殊符号的文件名。
