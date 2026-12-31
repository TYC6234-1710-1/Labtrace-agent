"use strict";

const $ = id => document.getElementById(id);
const state = { profiles: {}, projects: [], project: null, session: null, view: 0 };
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
    for (const key of ["ask", "brief"]) {
        const active = name === key;
        $(`${key}-tab`).classList.toggle("active", active);
        $(`${key}-tab`).setAttribute("aria-pressed", String(active));
        $(`${key}-panel`).hidden = !active;
    }
}

function renderProjects() {
    const buttons = state.projects.map(project => {
        const link = button(project.name, () => selectProject(project).catch(error => showMessage("notice", error.message)), "project-link");
        link.setAttribute("aria-current", String(project.id === state.project?.id));
        return link;
    });
    $("projects").replaceChildren(...buttons);
}

function sourceButtons(projectId, sources) {
    const group = node("div", undefined, "citations");
    for (const source of sources) {
        const label = `[${source.id}] ${source.filename} · 位置 ${source.location}`;
        group.append(button(label, async event => {
            await run(event.currentTarget, async () => {
                const original = await api(`${apiPath}/${projectId}/evidence/${source.id}`);
                $("evidence-title").textContent = original.filename;
                $("evidence-meta").textContent = [original.source_date, `位置 ${original.location}`].filter(Boolean).join(" · ");
                $("evidence-text").textContent = original.text;
                if (!$("evidence-dialog").open) $("evidence-dialog").showModal();
            });
        }));
    }
    return group;
}

function renderTurn(question, response) {
    const projectId = state.project.id;
    const turn = node("article", undefined, "turn");
    turn.append(node("strong", question),
        node("p", response.status === "conflicting" ? `资料存在冲突。\n${response.answer}` : response.answer));
    if (response.citations.length) turn.append(sourceButtons(projectId, response.citations));
    const details = node("details");
    const toolNames = {search: "检索", graph: "图谱", read_evidence: "原文读取", plan: "规划", answer: "回答"};
    details.append(node("summary", response.mode === "extractive" ? "原文摘录 · 查看检索过程" : "查看检索过程"));
    for (const step of response.trace) {
        const outcome = step.status === "fallback" ? "已回退" : `${step.passages?.length ?? 0} 处原文`;
        details.append(node("div", `${toolNames[step.tool] || step.tool} · ${outcome}`));
    }
    turn.append(details);
    $("history").append(turn);
}

async function documents(projectId, currentView) {
    const list = await api(`${apiPath}/${projectId}/documents`);
    if (state.view !== currentView) return;
    $("file-count").textContent = list.length;
    $("documents").replaceChildren(...list.map(file => {
        const item = node("li", file.filename);
        item.append(node("small", `${file.passages} 个文本片段`));
        return item;
    }));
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
    $("project-name").textContent = project.name;
    $("brief-title").textContent = profile.report_title;
    $("welcome").hidden = true;
    $("workspace").hidden = false;
    $("history").replaceChildren();
    $("report").replaceChildren();
    $("documents").replaceChildren();
    $("file-count").textContent = "0";
    $("question").value = "";
    $("start-date").value = demo || project.name === `${profile.name}示例` ? "2026-07-01" : "";
    $("end-date").value = $("start-date").value ? "2026-07-31" : "";
    $("suggestions").replaceChildren(...profile.questions.map(question => button(question, () => {
        $("question").value = question;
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
$("brief-tab").addEventListener("click", () => tab("brief"));
$("reset").addEventListener("click", () => {
    ++state.view;
    localStorage.removeItem(`session:${state.project.id}`);
    state.session = null;
    $("history").replaceChildren();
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
        if ($("question").value.trim() === question) $("question").value = "";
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
}

start().catch(error => showMessage("notice", error.message));
