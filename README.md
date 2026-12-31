# 研迹 LabTrace

研迹是一个本地项目资料整理 Agent。导入组会纪要、实验日志或团队记录后，可以追查某项决定的依据、继续追问负责人，或按日期生成可下载的简报。每条引用都可以回看原文。

## 技术栈与 Agent 框架

**Agent 是原生 Python 编排，核心入口是 [`agent.ask()`](labtrace/agent.py#L95)。** 问答按固定步骤执行检索、可选图谱查询、证据汇总和回答，模型可参与检索规划与回答。FastAPI 是 Web/API 框架。

| 技术 | 在项目中的用途 |
| --- | --- |
| Python、FastAPI、Uvicorn、Pydantic | 服务、文档上传、API 和结构化结果校验 |
| SQLite、FTS5、稀疏词项向量 | 资料与会话持久化、全文召回和相似度重排 |
| SQLite 关系表 | 保存带原文出处的知识图谱边，支持两跳查询 |
| Chat Completions 兼容接口 | 可选的模型规划、回答、关系抽取和简报归纳 |
| 原生 HTML、CSS、JavaScript | 本地工作台、文件浏览和引用定位 |

查阅[项目技术文档](docs/architecture.md)可了解每项技术对应的文件、数据流、模型参与边界和扩展入口。评测方法和实际结果见[评测记录](BENCHMARK.md)。

## 启动

在项目目录里使用 Python 3.11 或更新版本。Windows PowerShell 的启动命令如下。

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -e .
./.venv/Scripts/python.exe -m uvicorn labtrace.app:app
```

macOS 和 Linux 使用 `.venv/bin/python` 执行对应命令。启动后打开 [研迹工作台](http://127.0.0.1:8000/) 或 [API 文档](http://127.0.0.1:8000/docs)。应用默认面向单机、本地使用。SQLite 文件保存在 `data/labtrace.sqlite3`，可用 `LABTRACE_DB` 指定其他路径。

初次使用，可以点「载入示例」，选择「科研项目」或「通用项目」。用科研示例试问「为什么更换评估指标？」，再问「那目前用的是什么？」。通用项目示例可以试问「上线前还卡在哪一步？」，再生成示例日期范围内的项目周报。

回答中的每条引用可打开原文，再用「查看上下文」定位到文件里的对应段落。资料库支持按文件名筛选，打开文件后可搜索正文。「关系图谱」可按实体和关系类型筛选，点实体可以继续追查它的其他关系，每条关系均可查阅来源。

## 导入自己的资料

支持 UTF-8 Markdown、UTF-8 TXT 和 DOCX，每份文件限 5 MB。引用的「位置」对应文本行号或 Word 正文段落序号。相同内容在同一个知识库里只索引一次。

本地摘录模式可直接搜索自由文本。下面是可选的标记格式，适合用于有明确日期、关系和简报分组的资料。

```markdown
# 2026-07-23 实验同步

Hybrid-02 | 负责 | 周宁
Hybrid-02 | 依赖 | 分词表 v2

已完成：复核 BM25 基线。
阻塞：分词表 v2 等待回归测试。
下一步：周宁提交重跑记录。
待确认：对齐内存读数。
```

没有日期的资料仍可被检索。日期简报读取落在所选区间的片段，本地模式按示例中的分组标记归类。配置了模型后，简报可直接归纳自由文本。

## 接入模型与 API

模型为可选项。设置 `LABTRACE_MODEL_URL` 为兼容 Chat Completions 的 API 基址，例如 `https://api.example.com/v1`，设置 `LABTRACE_MODEL` 为模型名。需要鉴权时通过环境变量提供 `LABTRACE_MODEL_KEY`，再重启服务。问答与简报会把相关片段发送给所配置的服务。导入时使用模型抽取自由文本关系需额外设置 `LABTRACE_MODEL_EXTRACT=1`，最多处理每份资料的前 80 个非标题片段。本地模式也会从关系行和部分简单句式抽取关系。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/profiles` | 获取场景模板列表和模型接入状态 |
| `POST /api/projects` | 用 `name` 和 `profile` 创建知识库 |
| `POST /api/projects/{id}/documents` | 用 multipart 字段 `file` 上传资料 |
| `GET /api/projects/{id}/documents/{document}/passages` | 用 `q` 搜索文档原文，用 `after` 翻页，或用 `anchor` 定位引用上下文 |
| `POST /api/projects/{id}/ask` | 传入 `question`，可带上一轮返回的 `session`，用 `graph` 控制图谱查询 |
| `GET /api/projects/{id}/evidence/{passage}` | 获取引用对应的原文 |
| `GET /api/projects/{id}/relations` | 用 `q` 搜索实体、用 `relation` 筛选关系类型 |
| `POST /api/projects/{id}/brief` | 传入 ISO 日期 `start` 和 `end`，获得简报与引用 |

想新增一种资料整理场景，可以在 [profiles.py](labtrace/profiles.py) 注册模板，设置实体类型、关系词汇、推荐问题和简报分组。Web 和 API 从同一个模板表读取选项。飞书或微信可以作为独立客户端通过 API 接入。当前 API 按本机使用设计，共享部署前需接入身份验证和权限控制。

## 工作流程

```mermaid
flowchart LR
    Files["项目资料"] --> Parse["解析与分段"]
    Parse --> Search["SQLite FTS 与稀疏词项向量"]
    Parse --> Graph["带原文出处的关系图"]
    Query["问题与历史"] --> Plan["规划与有限工具调用"]
    Plan --> Search
    Plan --> Graph
    Search --> Result["回答与引用"]
    Graph --> Result
    Parse --> Brief["日期简报与 Markdown"]
```

问答先按关键词检索，再用稀疏向量重排，可追加两跳关系查询。模型提供规划和结构化回答，引用编号必须存在于本轮读到的原文中。模型不可用或引用校验失败时自动回到摘录模式。引用校验检查出处是否存在，语义是否支持结论仍需结合作答内容核验。

## 测试与评测

```powershell
./.venv/Scripts/python.exe -m pip install -e '.[dev]'
./.venv/Scripts/python.exe -m unittest discover -s tests -v
./.venv/Scripts/python.exe -m labtrace.benchmark --output reports/benchmark.json
```

指定 `--model` 会用同一个已配置模型运行两组对照。JSON 包含逐题回答、期待结果、引用、工具记录和耗时，可用于查看失败用例。[首轮对照结果与评测口径](BENCHMARK.md)
