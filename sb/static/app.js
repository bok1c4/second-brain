"use strict";
// Panel. Sav tekst iz transkripta i odgovora ulazi u stranicu kao tekst
// (textContent / createTextNode), nikad kao HTML.

const $ = (id) => document.getElementById(id);
const IN_PROGRESS = ["waiting", "live"];
const SUBSCRIPTION_LOGINS = ["claude.ai", "oauth_token"];
const DELETE_QUESTION = "Obrisati ceo poziv? Ovo se ne može vratiti.";

const state = {
  calls: [],
  callId: null,
  meta: null,
  earlier: [],
  segments: new Map(), // id -> {seg, el}
  stream: null,
  streaming: false,
  sending: false,
  lastAsk: null,
  elapsed: null, // {base, at, running}
  confirmDelete: null,
};

// --- pomoćne -----------------------------------------------------------------

async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = "Greška " + res.status;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch (_) { /* odgovor nije JSON */ }
    throw new Error(detail);
  }
  return res;
}

function postJson(path, body) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const two = (n) => String(n).padStart(2, "0");

function clockTime(epoch) {
  const d = new Date(epoch * 1000);
  return two(d.getHours()) + ":" + two(d.getMinutes());
}

function shortDate(epoch) {
  const d = new Date(epoch * 1000);
  return d.getDate() + "." + (d.getMonth() + 1) + "." + d.getFullYear() + ".";
}

function duration(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return (h ? h + ":" + two(m) : String(m)) + ":" + two(s % 60);
}

// Claude ističe delove sa **...** i ume da napiše naslov sa #; oba postaju <strong>
// preko DOM čvorova (richLines je u rich.js).
function renderRich(node, text) {
  node.replaceChildren();
  richLines(text).forEach((line, i) => {
    if (i) node.append(document.createTextNode("\n"));
    for (const part of line.parts) {
      node.append(part.bold || line.heading ? el("strong", "", part.text) : document.createTextNode(part.text));
    }
  });
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function buttonLabel(id) {
  if (id === "svoje") return "Svoje pitanje";
  const button = document.querySelector('[data-button="' + id + '"]');
  return button ? button.textContent.trim() : id;
}

// --- stanje poziva -------------------------------------------------------------

function inProgressCall() {
  return state.calls.find((c) => IN_PROGRESS.includes(c.status));
}

function updateControls() {
  const status = state.meta ? state.meta.status : null;
  const open = Boolean(state.callId);
  document.querySelectorAll(".ask[data-button]").forEach((button) => {
    const post = button.classList.contains("post");
    button.disabled = !open || state.streaming || (post && status !== "done");
  });
  $("own-question").disabled = !open || state.streaming;
  $("own-send").disabled = !open || state.streaming;
  $("send").disabled = state.sending || Boolean(inProgressCall());
  $("stop").hidden = !IN_PROGRESS.includes(status);
  $("earlier-wrap").hidden = !(status === "done" && state.earlier.length > 0);
  if ($("earlier-wrap").hidden) $("include-earlier").checked = false;
  $("copy-row").hidden = !state.lastAsk;
  $("hint").hidden = !(IN_PROGRESS.includes(status) && state.segments.size === 0);
  $("empty").hidden = open;
}

function showStatus(statusState, text) {
  $("status").dataset.state = statusState;
  $("status-text").textContent = text;
}

function renderMeta() {
  const meta = state.meta;
  if (!meta) {
    $("call-name").textContent = "Nema otvorenog poziva";
    $("call-when").textContent = "";
    $("call-error").hidden = true;
    $("limit-warning").hidden = true;
    $("clock").textContent = "";
    showStatus("idle", "Beležnik nije u pozivu");
    document.title = "Second brain";
    return;
  }
  $("call-name").textContent = meta.client;
  $("call-when").textContent = shortDate(meta.started_at) + " u " + clockTime(meta.started_at);
  $("call-error").textContent = meta.error || "";
  $("call-error").hidden = !meta.error || meta.status === "error";
  document.title = meta.client + " – Second brain";
}

function tickClock() {
  const e = state.elapsed;
  if (!e) return;
  const now = e.running ? e.base + (performance.now() - e.at) / 1000 : e.base;
  $("clock").textContent = duration(now);
}

function applyStatus(event) {
  if (!state.meta) return;
  const before = state.meta.status;
  state.meta.status = event.status;
  if (event.error !== undefined) state.meta.error = event.error;
  showStatus(event.vexa_ok === false ? "down" : event.status, event.text);
  state.elapsed = { base: event.elapsed_s, at: performance.now(), running: IN_PROGRESS.includes(event.status) };
  $("limit-warning").hidden = !event.limit_warning;
  tickClock();
  renderMeta();
  updateControls();
  if (event.status === "done" || event.status === "error") {
    closeStream();
    if (before !== event.status) refreshAfterEnd(state.callId);
  } else if (before !== event.status) {
    loadCalls(); // lista i dugme "Pošalji beležnika" prate stanje poziva
  }
}

async function refreshAfterEnd(callId) {
  try {
    const data = await (await api("/api/calls/" + callId)).json();
    if (state.callId !== callId) return;
    state.meta = data.meta;
    state.earlier = data.earlier;
    renderMeta();
  } catch (_) { /* ostaje ono što je stiglo tokom poziva */ }
  await loadCalls();
}

// --- transkript ------------------------------------------------------------------

function segmentNode(seg) {
  const row = el("li");
  row.append(el("time"), el("p"));
  row.lastChild.append(el("span", "who"), document.createTextNode(""));
  fillSegment(row, seg);
  return row;
}

function fillSegment(row, seg) {
  row.className = (seg.completed ? "" : "draft ") + (seg.speaker === "Ja" ? "me" : "");
  row.firstChild.textContent = clockTime(seg.start);
  row.lastChild.firstChild.textContent = seg.speaker + ":";
  row.lastChild.lastChild.nodeValue = seg.text;
}

function applySegments(event) {
  const pane = $("transcript-scroll");
  const atBottom = pane.scrollHeight - pane.scrollTop - pane.clientHeight < 80;
  const list = $("segments");
  if (event.reset) {
    state.segments.clear();
    list.replaceChildren();
  }
  for (const id of event.removed || []) {
    const entry = state.segments.get(id);
    if (entry) {
      entry.el.remove();
      state.segments.delete(id);
    }
  }
  for (const seg of event.changed || []) {
    const entry = state.segments.get(seg.id);
    if (entry) {
      entry.seg = seg;
      fillSegment(entry.el, seg);
    } else {
      state.segments.set(seg.id, { seg, el: segmentNode(seg) });
    }
  }
  const ordered = [...state.segments.values()].sort((a, b) => a.seg.start - b.seg.start);
  ordered.forEach((entry, i) => {
    if (list.children[i] !== entry.el) list.insertBefore(entry.el, list.children[i] || null);
  });
  updateControls();
  // Lista prati kraj, osim kad korisnik čita nešto ranije.
  if (atBottom || event.reset) pane.scrollTop = pane.scrollHeight;
}

function closeStream() {
  if (state.stream) {
    state.stream.close();
    state.stream = null;
  }
}

function openStream(callId) {
  closeStream();
  const stream = new EventSource("/api/calls/" + callId + "/events");
  const guard = (handler) => (message) => {
    if (state.stream === stream && state.callId === callId) handler(JSON.parse(message.data));
  };
  stream.addEventListener("segments", guard(applySegments));
  stream.addEventListener("status", guard(applyStatus));
  // Prekid veze browser sam obnavlja. Posle odbijenog odgovora (npr. 502 dok se servis
  // diže) više ne pokušava, pa se tok otvara ponovo odavde.
  stream.addEventListener("error", () => {
    if (state.stream !== stream) return;
    showStatus("down", "Veza sa panelom je prekinuta. Pokušavam ponovo…");
    if (stream.readyState !== EventSource.CLOSED) return; // browser se sam javlja ponovo
    setTimeout(() => {
      if (state.stream === stream && state.callId === callId) openStream(callId);
    }, 3000);
  });
  state.stream = stream;
}

// --- odgovori --------------------------------------------------------------------

function answerNode(answer) {
  const node = el("article", "answer");
  const title = el("h3", "", buttonLabel(answer.button));
  title.append(el("time", "", "(" + clockTime(answer.asked_at) + ")"));
  node.append(title);
  if (answer.question) node.append(el("p", "asked", answer.question));
  const body = el("div", "body");
  renderRich(body, answer.text || "");
  node.append(body);
  return node;
}

function renderAnswers(answers) {
  const nodes = [...answers].sort((a, b) => b.asked_at - a.asked_at).map(answerNode);
  $("latest").replaceChildren(...nodes.slice(0, 1));
  $("older").replaceChildren(...nodes.slice(1));
}

function showAskError(text) {
  $("ask-error").textContent = text;
}

async function readEvents(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      let name = "message";
      const data = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) onEvent(name, JSON.parse(data.join("\n")));
    }
  }
}

// Veza je pukla usred odgovora. Odgovor se na serveru piše do kraja i upisuje u poziv,
// pa se ovde čeka da se pojavi. Vraća true ako je prikazan.
async function recoverAnswer(callId, shownBefore) {
  showAskError("Veza je prekinuta. Odgovor se i dalje piše; sačekajte.");
  for (let i = 0; i < 100; i += 1) {
    await wait(2000);
    if (state.callId !== callId) return true;
    try {
      const data = await (await api("/api/calls/" + callId)).json();
      if (state.callId !== callId) return true;
      if (data.answers.length > shownBefore) {
        renderAnswers(data.answers);
        showAskError("");
        return true;
      }
      if (!data.answering) return false;
    } catch (_) { /* veze još nema; sledeći pokušaj za 2 s */ }
  }
  return false;
}

async function ask(button, question) {
  if (!state.callId || state.streaming) return;
  const callId = state.callId;
  const request = {
    button,
    scope: document.querySelector('input[name="scope"]:checked').value,
    question: question || null,
    include_earlier: $("include-earlier").checked,
  };
  state.lastAsk = { callId, request };
  state.streaming = true;
  showAskError("");
  $("copy-text").hidden = true;
  $("copy").textContent = "Kopiraj za Claude";
  updateControls();

  const pending = answerNode({ button, question: request.question, text: "", asked_at: Date.now() / 1000 });
  pending.classList.add("pending");
  const body = pending.querySelector(".body");
  const previous = [...$("latest").children];
  const shownBefore = previous.length + $("older").children.length;
  $("older").prepend(...previous);
  $("latest").replaceChildren(pending);
  pending.scrollIntoView({ block: "nearest" });

  let text = "";
  let finished = false;
  const fail = (message) => {
    finished = true;
    if (state.callId === callId) {
      pending.remove();
      $("latest").replaceChildren(...previous.slice(0, 1));
      showAskError(message);
    }
  };
  try {
    const response = await postJson("/api/calls/" + callId + "/ask", request);
    await readEvents(response, (name, data) => {
      if (name === "delta") {
        text += data.text;
        renderRich(body, text);
      } else if (name === "replace") {
        text = data.text; // ceo odgovor; zamenjuje ono što je stiglo pre pretrage weba
        renderRich(body, text);
      } else if (name === "done") {
        finished = true;
        pending.classList.remove("pending");
        renderRich(body, data.text);
      } else if (name === "error") {
        fail(data.text);
      }
    });
    if (!finished && !(await recoverAnswer(callId, shownBefore))) {
      fail("Veza je prekinuta pre kraja odgovora.");
    }
  } catch (error) {
    // TypeError je prekid mreže; odgovor servisa sa greškom (npr. "Odgovor je u toku") nije.
    const dropped = error instanceof TypeError && !finished;
    if (!dropped || !(await recoverAnswer(callId, shownBefore))) {
      fail(dropped ? "Veza sa panelom je prekinuta." : (error.message || "Veza sa panelom je prekinuta."));
    }
  } finally {
    state.streaming = false;
    updateControls();
  }
}

async function copyPrompt() {
  if (!state.lastAsk) return;
  const { callId, request } = state.lastAsk;
  const query = new URLSearchParams({
    button: request.button,
    scope: request.scope,
    include_earlier: String(request.include_earlier),
  });
  if (request.question) query.set("question", request.question);
  const text = api("/api/calls/" + callId + "/prompt?" + query).then((res) => res.text());
  const box = $("copy-text");
  try {
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      const blob = text.then((value) => new Blob([value], { type: "text/plain" }));
      await navigator.clipboard.write([new ClipboardItem({ "text/plain": blob })]);
    } else {
      await navigator.clipboard.writeText(await text);
    }
    box.hidden = true;
    $("copy").textContent = "Kopirano";
    setTimeout(() => { $("copy").textContent = "Kopiraj za Claude"; }, 2500);
  } catch (_) {
    // Clipboard nije dostupan: tekst se prikazuje označen, za ručno kopiranje.
    try {
      box.value = await text;
      box.hidden = false;
      box.focus();
      box.select();
    } catch (error) {
      showAskError(error.message);
    }
  }
}

// --- arhiva ------------------------------------------------------------------------

function renderCalls() {
  const list = $("calls");
  $("no-calls").hidden = state.calls.length > 0;
  list.replaceChildren(...state.calls.map((call) => {
    const row = el("li", call.id === state.callId ? "current" : "");
    if (state.confirmDelete === call.id) {
      const yes = el("button", "danger", "Obriši");
      yes.type = "button";
      yes.addEventListener("click", () => deleteCall(call.id));
      const no = el("button", "link", "Odustani");
      no.type = "button";
      no.addEventListener("click", () => { state.confirmDelete = null; renderCalls(); });
      row.append(el("span", "confirm", DELETE_QUESTION), yes, no);
      return row;
    }
    const open = el("button", "link open", call.client);
    open.type = "button";
    const note = IN_PROGRESS.includes(call.status) ? "u toku"
      : call.status === "finalizing" ? "sprema se transkript"
      : shortDate(call.started_at) + " " + clockTime(call.started_at);
    open.append(el("span", "", note));
    open.addEventListener("click", () => openCall(call.id));
    row.append(open);
    if (!IN_PROGRESS.includes(call.status) && call.status !== "finalizing") {
      const remove = el("button", "danger", "Obriši");
      remove.type = "button";
      remove.setAttribute("aria-label", "Obriši poziv: " + call.client);
      remove.addEventListener("click", () => { state.confirmDelete = call.id; renderCalls(); });
      row.append(remove);
    }
    return row;
  }));
  const clients = [...new Set(state.calls.map((c) => c.client))].sort((a, b) => a.localeCompare(b, "sr"));
  $("clients").replaceChildren(...clients.map((name) => {
    const option = el("option");
    option.value = name;
    return option;
  }));
}

async function loadCalls() {
  try {
    state.calls = await (await api("/api/calls")).json();
  } catch (_) {
    return;
  }
  renderCalls();
  updateControls();
}

function closeCall() {
  closeStream();
  state.callId = null;
  state.meta = null;
  state.earlier = [];
  state.lastAsk = null;
  state.elapsed = null;
  state.segments.clear();
  $("segments").replaceChildren();
  renderAnswers([]);
  showAskError("");
  $("copy-text").hidden = true;
  renderMeta();
  renderCalls();
  updateControls();
}

async function openCall(callId) {
  let data;
  try {
    data = await (await api("/api/calls/" + callId)).json();
  } catch (error) {
    $("form-error").textContent = error.message;
    return;
  }
  closeCall();
  state.callId = callId;
  state.meta = data.meta;
  state.earlier = data.earlier;
  renderMeta();
  applySegments({ reset: true, changed: data.segments, removed: [] });
  renderAnswers(data.answers);
  const meta = data.meta;
  const ended = meta.ended_at || Date.now() / 1000;
  applyStatus({
    status: meta.status,
    text: { waiting: "Beležnik čeka da ga pustite u poziv", live: "Beležnik u pozivu",
            finalizing: "Beležnik više nije u pozivu. Sprema se konačan transkript.", done: "Poziv je završen." }[meta.status]
      || meta.error || "Beležnik nije pušten u poziv",
    elapsed_s: Math.max(0, ended - meta.started_at),
    limit_warning: false,
    error: meta.error,
  });
  renderCalls();
  if (meta.status !== "done" && meta.status !== "error") openStream(callId);
}

async function deleteCall(callId) {
  state.confirmDelete = null;
  try {
    await api("/api/calls/" + callId, { method: "DELETE" });
  } catch (error) {
    $("form-error").textContent = error.message;
  }
  if (state.callId === callId) closeCall();
  await loadCalls();
}

// --- događaji -------------------------------------------------------------------

$("call-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("form-error").textContent = "";
  state.sending = true;
  updateControls();
  try {
    const response = await postJson("/api/calls", {
      meet_link: $("meet-link").value,
      client: $("client").value,
      language: $("language").value,
    });
    const created = await response.json();
    $("meet-link").value = "";
    await loadCalls();
    await openCall(created.call_id);
  } catch (error) {
    $("form-error").textContent = error.message;
  } finally {
    state.sending = false;
    updateControls();
  }
});

$("stop").addEventListener("click", async () => {
  if (!state.callId) return;
  const callId = state.callId;
  $("stop").disabled = true;
  try {
    await api("/api/calls/" + callId + "/stop", { method: "POST" });
  } catch (error) {
    $("form-error").textContent = error.message;
  } finally {
    $("stop").disabled = false;
  }
});

document.querySelectorAll(".ask[data-button]").forEach((button) => {
  button.addEventListener("click", () => ask(button.dataset.button, null));
});

$("own-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const question = $("own-question").value.trim();
  if (!question) {
    showAskError("Upišite pitanje");
    return;
  }
  $("own-question").value = "";
  ask("svoje", question);
});

$("copy").addEventListener("click", copyPrompt);

async function checkHealth() {
  let problems;
  try {
    const health = await (await api("/api/health")).json();
    $("claude-warning").hidden = SUBSCRIPTION_LOGINS.includes(health.claude);
    problems = healthProblems(health);
  } catch (_) {
    problems = ["Panel ne dobija odgovor od servisa na računaru."];
  }
  $("system-warning").textContent = problems.join(" ");
  $("system-warning").hidden = problems.length === 0;
}

async function start() {
  setInterval(tickClock, 1000);
  setInterval(checkHealth, 30000);
  setInterval(() => { if (!state.confirmDelete) loadCalls(); }, 30000);
  checkHealth();
  renderMeta();
  await loadCalls();
  const current = inProgressCall() || state.calls.find((c) => c.status === "finalizing");
  if (current) await openCall(current.id);
  updateControls();
}

start();
