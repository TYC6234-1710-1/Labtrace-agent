"use strict";

const $ = id => document.getElementById(id);
const state = { profiles: {}, projects: [], project: null, session: null, view: 0, files: [],
    reader: null, relationView: null, evidence: null, coverage: null };
const apiPath = "/api/projects";
const endpoint = (suffix = "") => `${apiPath}/${state.project.id}${suffix}`;

function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
}

function button(text, method, className) {
    const element = node("button", text, className);
    element.type = "button";
    element.addEventListener("click", method);
    return element;
}

async function api(path, options) {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : `请求失败（${response.status}）。`);
    }
    return data;
}

function post(path, payload) {
    return api(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
}

function showMessage(id, message = "") {
    const element = $(id);
    element.textContent = message;
    element.hidden = !message;
}

async function run(control, action, error = "notice") {
    if (control.disabled) return;
    control.disabled = true;
    showMessage(error);
    try {
        await action();
    } catch (failure) {
        showMessage(error, failure.message);
    } finally {
        control.disabled = false;
    }
}

function tab(name) {
    for (const key of ["ask", "relation", "brief"]) {
        const active = name === key;
        $(`${key}-tab`).classList.toggle("active", active);
        $(`${key}-tab`).setAttribute("aria-pressed", String(active));
        $(`${key}-panel`).hidden = !active;
    }
}

function renderProjects() {
    const select = $("projects");
    const options = state.projects.map(project => {
        const option = node("option", project.name);
        option.value = project.id;
        return option;
    });
    select.replaceChildren(...(options.length ? options : [node("option", "暂无知识库")]));
    select.disabled = !options.length;
    if (state.project) select.value = state.project.id;
}

function evidenceButton(projectId, source, label) {
    return button(label, event => run(event.currentTarget, async () => {
        const original = await api(`${apiPath}/${projectId}/evidence/${source.id}`);
        state.evidence = {projectId, original};
        $("evidence-title").textContent = original.filename;
        $("evidence-meta").textContent = [original.source_date, `位置 ${original.location}`].filter(Boolean).join(" · ");
        $("evidence-text").textContent = original.text;
        if (!$("evidence-dialog").open) $("evidence-dialog").showModal();
    }), "evidence-link");
}

function sourceButtons(projectId, sources, compact = false) {
    const group = node("div", undefined, "citations");
    for (const source of sources.filter(Boolean)) {
        const label = `${source.filename}，位置 ${source.location}`;
        const link = evidenceButton(projectId, source, compact ? `[${source.id}]` : label);
        link.setAttribute("aria-label", `查看引用 ${label}`);
        link.title = label;
        group.append(link);
    }
    return group;
}

function edgeRow(projectId, edge, explore = false) {
    const row = node("li", undefined, "edge");
    const path = node("div", undefined, "edge-path");
    const entity = text => explore
        ? button(text, () => {
            $("relation-query").value = text;
            $("relation-kind").value = "";
            searchRelations().catch(error => showMessage("relation-status", error.message));
        }, "entity")
        : node("span", text, "entity");
    path.append(entity(edge.subject), node("span", edge.relation, "relation-word"),
        node("span", "→", "edge-arrow"), entity(edge.object));
    path.querySelector(".edge-arrow").setAttribute("aria-hidden", "true");
    const link = evidenceButton(projectId, edge, edge.filename ? `${edge.filename}，位置 ${edge.location}` : "查阅原文");
    row.append(path, link);
    return row;
}

function renderTurn(question, response) {
    const projectId = state.project.id;
    const turn = node("article", undefined, "turn");
    const prompt = node("h3", question, "turn-question");
    const body = node("div", undefined, "turn-body");
    const status = {conflicting: "资料存在冲突", insufficient: "证据不足"}[response.status];
    if (status) body.append(node("strong", status, "answer-status"));
    if (response.claims?.length) {
        const sources = new Map(response.citations.map(source => [source.id, source]));
        for (const claim of response.claims) {
            const item = node("div", undefined, "claim");
            item.append(node("p", claim.text), sourceButtons(projectId, claim.evidence_ids.map(id => sources.get(id)), true));
            body.append(item);
        }
    } else {
        body.append(node("p", response.answer));
        if (response.citations.length) body.append(sourceButtons(projectId, response.citations));
    }
    turn.append(prompt, body);
    const details = node("details");
    const toolNames = {search: "检索", graph: "图谱", read_evidence: "原文读取", plan: "规划", answer: "回答"};
    details.append(node("summary", response.mode === "extractive" ? "查看摘录过程" : "查看检索过程"));
    for (const step of response.trace) {
        const outcome = step.status === "fallback" ? "已回退" : `${step.passages?.length ?? 0} 处原文`;
        details.append(node("div", `${toolNames[step.tool] || step.tool}，${outcome}`));
    }
    if (response.relations?.length) {
        const edges = node("ol", undefined, "edge-list turn-edges");
        for (const edge of response.relations) edges.append(edgeRow(projectId, edge));
        details.append(edges);
    }
    body.append(details);
    $("history").append(turn);
}

async function documents(projectId, currentView) {
    const list = await api(`${apiPath}/${projectId}/documents`);
    if (state.view !== currentView) return;
    state.files = list;
    const firstDates = list.map(file => file.first_date).filter(Boolean).sort();
    const lastDates = list.map(file => file.last_date).filter(Boolean).sort();
    state.coverage = firstDates.length ? {start: firstDates[0], end: lastDates.at(-1)} : null;
    const passages = list.reduce((total, file) => total + file.passages, 0);
    const coverage = $("project-coverage");
    coverage.textContent = `${list.length} 份资料，${passages} 段原文`;
    if (state.coverage) {
        coverage.append("，", node("time", state.coverage.start), " 至 ", node("time", state.coverage.end));
    }
    $("project-coverage").hidden = false;
    $("brief-coverage").hidden = !state.coverage;
    renderDocuments();
}

function renderDocuments() {
    const query = $("file-filter").value.trim().toLowerCase();
    const files = state.files.filter(file => file.filename.toLowerCase().includes(query));
    $("file-count").textContent = state.files.length;
    $("file-filter").hidden = !state.files.length;
    $("documents").replaceChildren(...files.map(file => {
        const item = node("li");
        const link = button(file.filename, () => openDocument(state.project.id, file.id, file.filename), "file-link");
        const when = file.last_date ? `，${file.last_date}` : "";
        link.append(node("small", `${file.passages} 段${when}`));
        item.append(link);
        return item;
    }));
    if (!files.length) $("documents").append(node("li", query ? "没有匹配的文件" : "导入资料后可在这里查看原文。", "muted"));
}

function highlight(element, text, query) {
    let start = 0;
    if (query) {
        const literal = Array.from(query, character => `\\u{${character.codePointAt(0).toString(16)}}`).join("");
        for (const match of text.matchAll(new RegExp(literal, "giu"))) {
            element.append(document.createTextNode(text.slice(start, match.index)), node("mark", match[0]));
            start = match.index + match[0].length;
        }
    }
    element.append(document.createTextNode(text.slice(start)));
}

async function readDocument(reader, append = false) {
    const parameters = new URLSearchParams({q: reader.query});
    if (append) parameters.set("after", reader.next);
    if (reader.anchor && !append) parameters.set("anchor", reader.anchor);
    const path = `${apiPath}/${reader.projectId}/documents/${reader.id}/passages?${parameters}`;
    const result = await api(path);
    if (state.reader !== reader || !$("document-dialog").open) return;
    reader.next = result.next_after;
    const fragments = result.passages.map(passage => {
        const item = node("li", undefined, passage.id === reader.anchor ? "current-passage" : "");
        item.id = `passage-${passage.id}`;
        const meta = [`位置 ${passage.location}`, passage.source_date].filter(Boolean).join(" · ");
        const text = node("p");
        highlight(text, passage.text, reader.query);
        item.append(node("small", meta), text);
        return item;
    });
    if (!append) $("document-results").replaceChildren();
    $("document-results").append(...fragments);
    $("document-more").hidden = reader.next === null;
    showMessage("document-status", result.passages.length ? "" : "没有找到匹配的原文。");
    if (!append && reader.anchor) $(`passage-${reader.anchor}`)?.scrollIntoView({block: "center"});
}

function openDocument(projectId, id, filename, anchor = null) {
    const reader = {projectId, id, query: "", anchor, next: null};
    state.reader = reader;
    $("document-title").textContent = filename;
    $("document-query").value = "";
    $("document-results").replaceChildren();
    $("document-more").hidden = true;
    showMessage("document-status", "正在读取原文…");
    if (!$("document-dialog").open) $("document-dialog").showModal();
    readDocument(reader).catch(error => {
        if (state.reader === reader) showMessage("document-status", error.message);
    });
}

async function searchRelations(append = false) {
    if (!state.project) return;
    if (!append) {
        state.relationView = {projectId: state.project.id, query: $("relation-query").value.trim(),
            relation: $("relation-kind").value, offset: 0, size: 0};
        $("relation-results").replaceChildren();
        $("relation-columns").hidden = true;
        $("relation-more").hidden = true;
    }
    const view = state.relationView;
    showMessage("relation-status", "正在读取关系…");
    const params = new URLSearchParams({q: view.query, relation: view.relation, offset: view.offset});
    const result = await api(`${apiPath}/${view.projectId}/relations?${params}`);
    if (state.relationView !== view) return;
    view.offset = result.next_offset;
    view.size += result.relations.length;
    $("relation-results").append(...result.relations.map(edge => edgeRow(view.projectId, edge, true)));
    $("relation-columns").hidden = view.size === 0;
    $("relation-more").hidden = view.offset === null;
    showMessage("relation-status", view.size ? `已显示 ${view.size} 条关系` : "没有找到关系。可以更换筛选条件，或导入带关系的资料。");
}

async function selectProject(project, demo = false) {
    const currentView = ++state.view;
    state.project = project;
    state.session = localStorage.getItem(`session:${project.id}`);
    localStorage.setItem("labtrace-project", project.id);
    renderProjects();
    showMessage("notice");
    const profile = state.profiles[project.profile];
    $("profile-label").textContent = profile.name;
    $("profile-label").hidden = false;
    $("project-name").textContent = project.name;
    $("brief-title").textContent = profile.report_title;
    $("welcome").hidden = true;
    $("workspace").hidden = false;
    $("history").replaceChildren();
    $("report").replaceChildren();
    $("documents").replaceChildren();
    state.files = [];
    state.coverage = null;
    state.relationView = null;
    $("project-coverage").hidden = true;
    $("brief-coverage").hidden = true;
    $("relation-results").replaceChildren();
    $("relation-columns").hidden = true;
    $("relation-query").value = "";
    const relationOption = text => {
        const option = node("option", text || "全部关系");
        option.value = text;
        return option;
    };
    $("relation-kind").replaceChildren(...["", ...profile.relations].map(relationOption));
    $("file-filter").value = "";
    $("file-filter").hidden = true;
    $("file-count").textContent = "0";
    $("question").value = "";
    updateQuestionLength();
    $("start-date").value = demo || project.name === `${profile.name}示例` ? "2026-07-01" : "";
    $("end-date").value = $("start-date").value ? "2026-07-31" : "";
    $("suggestions").replaceChildren(...profile.questions.map(question => button(question, () => {
        $("question").value = question;
        updateQuestionLength();
        $("question").focus();
    })));
    tab("ask");
    const restore = state.session ? api(endpoint(`/sessions/${state.session}`)).then(history => {
        if (state.view === currentView && state.session) {
            for (const turn of history) renderTurn(turn.question, turn.response);
        }
    }).catch(() => {
        if (state.view === currentView) {
            state.session = null;
            localStorage.removeItem(`session:${project.id}`);
        }
    }) : Promise.resolve();
    await Promise.all([documents(project.id, currentView), restore]);
}

function renderReport(result) {
    const report = $("report");
    const project = state.project;
    const download = button("下载 Markdown", () => {
        const url = URL.createObjectURL(new Blob([result.markdown], {type: "text/markdown;charset=utf-8"}));
        const link = node("a");
        link.href = url;
        link.download = `${state.profiles[project.profile].report_title}.md`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }, "secondary");
    const preview = node("article", undefined, "report-preview");
    const sources = new Map(result.citations.map(source => [source.id, source]));
    for (const section of result.sections) {
        preview.append(node("h3", section));
        const items = result.items.filter(item => item.section === section);
        if (!items.length) {
            preview.append(node("p", "暂无可引用的记录。", "report-empty"));
            continue;
        }
        const list = node("ul");
        for (const item of items) {
            const entry = node("li", item.text);
            entry.append(sourceButtons(project.id, item.evidence_ids.map(id => sources.get(id))));
            list.append(entry);
        }
        preview.append(list);
    }
    report.replaceChildren(preview, download);
}

$("ask-tab").addEventListener("click", () => tab("ask"));
$("projects").addEventListener("change", event => {
    const project = state.projects.find(item => item.id === event.currentTarget.value);
    if (project) selectProject(project).catch(error => showMessage("notice", error.message));
});
$("relation-tab").addEventListener("click", () => {
    tab("relation");
    if (!state.relationView) searchRelations().catch(error => showMessage("relation-status", error.message));
});
$("brief-tab").addEventListener("click", () => tab("brief"));
$("brief-coverage").addEventListener("click", () => {
    $("start-date").value = state.coverage.start;
    $("end-date").value = state.coverage.end;
});
$("relation-form").addEventListener("submit", event => {
    event.preventDefault();
    run(event.submitter, () => searchRelations(), "relation-status");
});
$("relation-more").addEventListener("click", event => {
    run(event.currentTarget, () => searchRelations(true), "relation-status");
});
$("file-filter").addEventListener("input", renderDocuments);
$("evidence-context").addEventListener("click", () => {
    const {projectId, original} = state.evidence;
    $("evidence-dialog").close();
    openDocument(projectId, original.document_id, original.filename, original.id);
});
$("document-form").addEventListener("submit", event => {
    event.preventDefault();
    const reader = {...state.reader, query: $("document-query").value.trim(), anchor: null, next: null};
    state.reader = reader;
    $("document-results").replaceChildren();
    $("document-more").hidden = true;
    run(event.submitter, () => readDocument(reader), "document-status");
});
$("document-more").addEventListener("click", event => {
    run(event.currentTarget, () => readDocument(state.reader, true), "document-status");
});

function updateQuestionLength() {
    const length = $("question").value.length;
    $("question-length").textContent = `${length} / 500`;
    $("question-length").hidden = length < 400;
}

$("question").addEventListener("input", updateQuestionLength);
$("question").addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.isComposing && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        $("ask-form").requestSubmit($("ask-form").querySelector('button[type="submit"]'));
    }
});
$("reset").addEventListener("click", () => {
    ++state.view;
    localStorage.removeItem(`session:${state.project.id}`);
    state.session = null;
    $("history").replaceChildren();
    $("question").value = "";
    updateQuestionLength();
    $("question").focus();
    documents(state.project.id, state.view).catch(error => showMessage("notice", error.message));
});
for (const id of ["new", "start"]) {
    $(id).addEventListener("click", () => {
        showMessage("project-error");
        $("project-dialog").showModal();
    });
}
$("example").addEventListener("click", () => {
    showMessage("example-error");
    $("example-dialog").showModal();
});
for (const closer of document.querySelectorAll("[data-close]")) {
    closer.addEventListener("click", () => $(closer.dataset.close).close());
}
$("project-form").addEventListener("submit", event => {
    event.preventDefault();
    run(event.submitter, async () => {
        const project = await post(apiPath, {name: $("name").value, profile: $("profile").value});
        $("project-dialog").close();
        $("project-form").reset();
        state.projects.unshift(project);
        await selectProject(project);
    }, "project-error");
});
$("ask-form").addEventListener("submit", event => {
    event.preventDefault();
    const question = $("question").value.trim();
    if (!question || !state.project) return;
    const currentView = state.view;
    run(event.submitter, async () => {
        const response = await post(endpoint("/ask"), {question, session: state.session, graph: $("graph").checked});
        if (state.view !== currentView) return;
        state.session = response.session;
        localStorage.setItem(`session:${state.project.id}`, response.session);
        renderTurn(question, response);
        if ($("question").value.trim() === question) {
            $("question").value = "";
            updateQuestionLength();
        }
    });
});
$("brief-form").addEventListener("submit", event => {
    event.preventDefault();
    const currentView = state.view;
    run(event.submitter, async () => {
        const result = await post(endpoint("/brief"), {start: $("start-date").value, end: $("end-date").value});
        if (state.view === currentView) renderReport(result);
    });
});
$("upload").addEventListener("click", () => $("file").click());
$("file").addEventListener("change", event => {
    const files = [...event.target.files];
    event.target.value = "";
    if (!files.length || !state.project) return;
    const projectId = state.project.id;
    const currentView = state.view;
    run($("upload"), async () => {
        const results = [];
        for (const file of files) {
            const body = new FormData();
            body.set("file", file);
            try {
                const result = await api(`${apiPath}/${projectId}/documents`, {method: "POST", body});
                results.push(`${file.name}：${result.duplicate ? "已在资料库中" : "已导入"}`);
            } catch (error) {
                results.push(`${file.name}：${error.message}`);
            }
        }
        if (state.view !== currentView) return;
        showMessage("notice", results.join("；"));
        await documents(projectId, currentView);
        if (state.view !== currentView) return;
        state.relationView = null;
        if (!$("relation-panel").hidden) await searchRelations();
    });
});

async function start() {
    const [configuration, projects] = await Promise.all([api("/api/profiles"), api(apiPath)]);
    state.profiles = configuration.profiles;
    state.projects = projects;
    $("engine").textContent = configuration.model ? "已接入模型" : "本地摘录模式";
    for (const [key, profile] of Object.entries(state.profiles)) {
        const option = node("option", profile.name);
        option.value = key;
        $("profile").append(option);
        if (!profile.demo_available) continue;
        $("example-actions").append(button(profile.name, event => run(event.currentTarget, async () => {
            const project = await post(`/api/demo/${key}`, {});
            $("example-dialog").close();
            state.projects.unshift(project);
            await selectProject(project, true);
        }, "example-error"), "secondary"));
    }
    const last = projects.find(item => item.id === localStorage.getItem("labtrace-project")) || projects[0];
    if (last) await selectProject(last);
    else renderProjects();
}

start().catch(error => showMessage("notice", error.message));
