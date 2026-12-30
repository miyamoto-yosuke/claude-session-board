// タブの切り替え（セッション・整理・自動タスク）、整理タブと「今日の整理」のカード、自動タスクの行
// ---- 自動タスク（アプリのスケジュール実行）。一覧と状態はサーバーが作る（autotasks.py）。ここは描くだけ ----
const AUTO_TONE = { attention: "attention", ask: "ask", running: "running", ok: "idle", waiting: "parked", paused: "ended", finished: "ended" };
const AUTO_WORD = { attention: tr("要確認"), ask: tr("返事が必要"), running: tr("実行中"), ok: tr("完了"), waiting: tr("待機中") };
const openAuto = new Set();  // 行を開いて、説明と最近の実行を出している自動タスク
// タブ：セッション（誰の番か）と、自動タスク（予定と結果の一覧）。見る目的が違うので画面を分ける。
// どちらを見ているかは URL の #auto に持つ（開き直しても同じタブ。別のウィンドウで自動タスクだけを出しておける）
const hashView = () => ({ "#auto": "auto", "#tidy": "tidy" })[location.hash] || "sessions";
let boardView = hashView();
document.body.dataset.view = boardView;
function setView(v) {
  if (v === boardView) return;
  boardView = v;
  document.body.dataset.view = v;
  tidy.decided.clear(); tidy.open = tidy.date = null;  // 片付けた行は、タブを離れるまで残しておく
  history.replaceState(null, "", v === "sessions" ? location.pathname + location.search : "#" + v);
  render();
  scrollTo({ top: 0 });
}
addEventListener("hashchange", () => setView(hashView()));

// ---- 整理タブ：サーバー（triage.py）が理由を付けたタスクを、理由ごとにまとめる ----
// 片付けた行は消さずにその場へ残す（下の行が上がってきて、続けて押したときに別のタスクを押してしまうのを防ぐ。その場で元に戻せる）
const tidy = { decided: new Map(), open: null, date: null };  // decided: 番号 → { t: 押す前のタスク, label }
const TIDY = [
  ["over", tr("期限が過ぎた"), tr("先頭の日付が過ぎています")],
  ["soon", tr("期限が近い"), tr("「今やる」に出ていないもの")],
  ["nodate", tr("日付があるのに通知が出ない"), tr("先頭に日付を付けると、その日の9時に通知が出ます")],
  ["ended", tr("終わったセッションに残っている"), tr("続けるなら「今やる」か「あとで」へ移します")],
  ["dup", tr("同じ文がある"), ""],
  ["stale", tr("2週間、動いていない"), ""],
];
const tidyOpen = () => liveTasks().filter((t) => t.triage && !t.done && !tidy.decided.has(t.id));
const tidyPlace = (t) => (isFable(t) ? "fable" : t.session_id ? "session" : t.later ? "later" : "now");
function tidyRow(t, label) {
  const [first, ...more] = t.triage.reasons, at = tidyPlace(t);
  const s = t.session_id && state.sessions.find((x) => x.session_id === t.session_id);
  const place = t.session_id
    ? `<button class="where pc"${pcAttr(s)} data-act="goto" data-sid="${esc(t.session_id)}" title="${tr`押すとカードへ移動`}">${hl((s &&(s.title || base(s.cwd))) || tr("（終了したセッション）"))}${s && s.topic ? tr("：") + hl(s.topic) : ""}</button>`
    : tr`いまは「${SECS[at]}」`;
  const btn = (v, text, tip, off) => `<button data-act="tidy" data-v="${v}" data-id="${t.id}" title="${tip}"${off ? " disabled" : ""}>${text}</button>`;
  const from = t.session_id ? tr("セッションから外して、") : "";
  const acts = label
    ? `<span>${label}</span><button class="link" data-act="tidyundo" data-id="${t.id}">${tr`元に戻す`}</button>`
    : btn("done", tr("済み"), tr("終わっている"))
      + btn("now", tr("今やる"), tr`${from}「今やる」へ移す`, at === "now") + btn("later", tr("あとで"), tr`${from}「あとで」へ移す`, at === "later")
      + btn("date", tr("日付"), tr("文の先頭に日付を付ける（その日の9時に通知）")) + btn("keep", tr("このまま"), tr("場所を変えずに残す。2週間は出ません"))
      + btn("drop", tr("やめる"), tr("やらないことにして閉じる（24時間は「済みにしたもの」から戻せます）"));
  return `
  <div class="tri${label ? " decided" : ""}" data-tri="${t.id}">
    <div>
      <div class="tri-text${tidy.open === t.id ? " open" : ""}" data-act="tidyopen" data-id="${t.id}" title="${tr`押すと全文`}">${esc(tidy.open === t.id ? t.text : t.text.replace(/\s*\n\s*/g, " / "))}</div>
      ${`<div class="tri-why"><b class="${first.kind === "over" || first.kind === "soon" ? "hot" : ""}">${esc(first.text)}</b>${tr`${more.map((r) => tr("・") + esc(r.text)).join("")}・${place}`}</div>`}
    </div>
    <div class="tri-acts">${acts}</div>
    ${tidy.date === t.id && !label ? `<div class="tri-day"><input type="date" data-tidyday="${t.id}" value="${t.triage.suggest || ""}" aria-label="${tr`付ける日付`}"><button data-act="tidyday" data-id="${t.id}">${tr`この日付を付ける`}</button><span>${tr`文の先頭に書きます。先の日付なら、その日に「今やる」へ上がって通知が出ます`}</span></div>` : ""}
  </div>`;
}
function renderTidy() {
  if (boardView !== "tidy") return;
  const n = tidyOpen().length, items = [];
  const all = [...tidyOpen().map((t) => ({ t })), ...[...tidy.decided.values()]];
  const when = ({ t }) => t.triage.suggest || t.day || "9999";
  for (const [kind, name, tip] of TIDY) {
    const list = all.filter((x) => x.t.triage.reasons[0].kind === kind)
      .sort((a, b) => when(a).localeCompare(when(b)) || a.t.created_at - b.t.created_at || a.t.id - b.t.id);
    if (!list.length) continue;
    const left = list.filter((x) => !x.label).length;
    items.push({ key: "h-" + kind, html: `<div class="tri-head">${name}<span class="n">${left}</span><span class="tip">${tip}</span>${kind === "stale" && left > 1 ? `<button class="link" data-act="tidyall" title="${tr`場所を変えずに残す。2週間は出ません（1件ずつ元に戻せます）`}">${tr`残り ${left} 件は「このまま」`}</button>` : ""}</div>` });
    for (const x of list) items.push({ key: "t" + x.t.id, html: tidyRow(x.t, x.label) });
  }
  $("n-tidy").textContent = n || "";
  patchList($("g-tidy"), items, `<div class="empty">${tr`判断が要るタスクはありません。`}</div>`);
}
// 今日の整理（タスク欄の上のカード）：急ぐ順に TIDY_TOP 件。理由ごとに、その場に出す操作を決めておく（全部の操作は整理タブに）
const TIDY_TOP = 3;
let tidyFold = false;
let tidyShown = new Set();  // いま「今日の整理」に出ているタスク（一覧の側では、同じ操作を重ねて出さない）
try { tidyFold = localStorage.getItem("tidyfold") === "1"; } catch (e) {}
const TIDY_ACTS = { over: ["done", "date", "drop"], soon: ["now", "keep"], nodate: ["date", "keep"], ended: ["now", "later", "done"], dup: ["done", "keep"], stale: ["done", "later", "keep", "drop"] };
const TIDY_BTN = {
  done: [tr("済み"), tr("終わっている")], now: [tr("今やる"), tr("「今やる」へ移す")], later: [tr("あとで"), tr("「あとで」へ移す")],
  date: [tr("日付を変える"), tr("文の先頭の日付を付け直す（その日の9時に通知）")], keep: [tr("このまま"), tr("場所を変えずに残す。2週間は出ません")],
  drop: [tr("やめる"), tr("やらないことにして閉じる（24時間は「済みにしたもの」から戻せます）")],
};
const tidyBtn = (t, v) => `<button data-act="tidy" data-v="${v}" data-id="${t.id}" title="${TIDY_BTN[v][1]}">${v === "date" && !t.day ? tr("日付を付ける") : TIDY_BTN[v][0]}</button>`;
const tidyDayRow = (t) => `<div class="tri-day"><input type="date" data-tidyday="${t.id}" value="${(t.triage && t.triage.suggest) || ""}" aria-label="${tr`付ける日付`}"><button data-act="tidyday" data-id="${t.id}" title="${tr`文の先頭に書きます。先の日付なら、その日に「今やる」へ上がって通知が出ます`}">${tr`この日付にする`}</button></div>`;
const tidyRank = (t) => TIDY.findIndex((x) => x[0] === t.triage.reasons[0].kind);
const hasEnded = (t) => t.triage.reasons.some((r) => r.kind === "ended");
// 未決のものと、いま決めたもの（その場に残す）を、急ぐ順に
function tidySorted() {
  const when = (t) => t.triage.suggest || t.day || "9999";
  return [...tidyOpen().map((t) => ({ t })), ...tidy.decided.values()]
    .sort((a, b) => tidyRank(a.t) - tidyRank(b.t) || when(a.t).localeCompare(when(b.t)) || a.t.created_at - b.t.created_at || a.t.id - b.t.id);
}
function tidyCardRow(t, label) {
  const first = t.triage.reasons[0], at = tidyPlace(t);
  const acts = label ? `<span>${label}</span><button class="link" data-act="tidyundo" data-id="${t.id}">${tr`元に戻す`}</button>`
    : TIDY_ACTS[first.kind].filter((v) => v !== at).map((v) => tidyBtn(t, v)).join("");
  return `<div class="tc${label ? " decided" : ""}" data-tc="${t.id}">
    <div class="tc-text${tidy.open === t.id ? " open" : ""}" data-act="tidyopen" data-id="${t.id}" title="${tr`押すと全文`}">${tidy.open === t.id ? esc(t.text) : leadHtml(t.text.split("\n")[0])}</div>
    <div class="tc-why"><b class="${first.kind === "over" || first.kind === "soon" ? "hot" : ""}">${esc(first.text)}</b><span class="tc-acts">${acts}</span></div>
    ${tidy.date === t.id && !label ? tidyDayRow(t) : ""}
  </div>`;
}
function renderTidyCard() {
  const box = $("tw-tidy"), open = tidyOpen(), all = tidySorted();
  tidyShown = new Set();
  if (!all.length || query.length) { box.hidden = true; box.stableHTML = ""; return; }
  box.hidden = false;
  const top = tidyFold ? [] : all.slice(0, TIDY_TOP);
  for (const x of top) tidyShown.add(x.t.id);
  const nDue = open.filter((t) => ["over", "soon"].includes(t.triage.reasons[0].kind)).length;
  const ended = open.filter(hasEnded), askEnded = ended.some((t) => !tidyShown.has(t.id));  // 上の3件に出ていない分があれば聞く
  box.stableHTML = `<div class="tc-head"><button class="fold" data-act="tidyfold" title="${tidyFold ? tr("ひらく") : tr("たたむ（件数だけにする）")}">${tidyFold ? "▸" : "▾"}</button><b>${tr`今日の整理`}</b><span class="n">${open.length}</span>${nDue ? `<span class="alert">${tr`期限 ${nDue}`}</span>` : ""}<span class="spacer"></span>${open.length > TIDY_TOP || tidyFold ? `<button class="link" data-act="view" data-v="tidy" title="${tr`判断が要るタスクを、理由ごとにぜんぶ見る`}">${tr`すべて見る`}</button>` : ""}</div>`
    + (tidyFold ? "" : top.map((x) => tidyCardRow(x.t, x.label)).join("")
      + (askEnded ? `<div class="tc-bulk"><span>${tr`終わったセッションに残っているタスク ${ended.length} 件`}</span><button data-act="tidyended" data-v="now" title="${tr`セッションから外して「今やる」へ移す`}">${tr`今やるへ移す`}</button><button data-act="tidyended" data-v="later" title="${tr`セッションから外して「あとで」へ移す`}">${tr`あとでへ`}</button><button data-act="tidyended" data-v="keep" title="${tr`セッションに付けたまま残す。2週間は聞きません`}">${tr`このまま`}</button></div>` : ""));
}
// 終わったセッションに残っているタスクを、まとめて移す（8秒間、まとめて元に戻せる）
const RESTORE_KEYS = ["session_id", "text", "done", "done_at", "dropped", "later", "model", "touched_at", "kept_at", "kept_kind"];
let lastMove = null;  // 直前にまとめて移したタスクの、移す前の姿
async function tidyEnded(v) {
  const list = tidyOpen().filter(hasEnded), before = list.map((t) => ({ ...t }));
  if (!list.length) return;
  for (const t of list) await api("PATCH", `/api/tasks/${t.id}`, v === "keep" ? { keep: "ended" } : { later: v === "later", session_id: null, keep: "ended" }).catch(() => null);
  lastMove = before; lastAck = null; lastDel = null;
  const bar = $("undo");
  bar.querySelector("span").textContent = v === "keep" ? tr`${list.length} 件を、このまま残しました` : tr`${list.length} 件を「${SECS[v]}」へ移しました`;
  bar.classList.add("show");
  clearTimeout(tidyEnded.t);
  tidyEnded.t = setTimeout(() => { if (lastMove === before) { lastMove = null; hideUndo(); } }, UNDO_MS);
}
async function tidyDo(t, body, label) {
  const before = { ...t };
  // 整理タブの中では、片付けた行をタブを離れるまで残す。それ以外（今日の整理・タスクの一覧）では、元に戻せる間だけ残す
  if (t.triage) {
    tidy.decided.set(t.id, { t: before, label });
    if (boardView !== "tidy") setTimeout(() => { if (boardView !== "tidy" && tidy.decided.delete(t.id)) render(); }, UNDO_MS);
  } else toast(label);
  tidy.date = null; render();
  const r = await api("PATCH", `/api/tasks/${t.id}`, body).catch(() => null);
  if (!r || !r.ok) { tidy.decided.delete(t.id); render(); if (!r) toast(tr("保存できませんでした")); }
}
const tidyKeep = (t) => tidyDo(t, { keep: t.triage.reasons[0].kind }, tr("このまま残しました"));
async function tidyAction(act, el) {
  if (act === "tidyfold") { tidyFold = !tidyFold; try { localStorage.setItem("tidyfold", tidyFold ? "1" : "0"); } catch (e) {} return render(); }
  if (act === "tidyended") return tidyEnded(el.dataset.v);
  // 整理タブ・今日の整理・タスクの一覧（日付を過ぎたもの）のどこから押しても同じ
  const id = Number(el.dataset.id || el.dataset.tidyday), t = liveTasks().find((x) => x.id === id && !x.done && !tidy.decided.has(x.id));
  if (act === "tidyopen") { tidy.open = tidy.open === id ? null : id; return render(); }
  if (act === "tidyundo") {
    const d = tidy.decided.get(id);
    if (!d) return;
    const b = d.t, restore = {};
    for (const k of RESTORE_KEYS) restore[k] = b[k] ?? null;
    const r = await api("PATCH", `/api/tasks/${id}`, { restore }).catch(() => null);
    if (!r || !r.ok) return;
    const now = state.tasks.find((x) => x.id === id);
    if (now) Object.assign(now, b); else state.tasks.push(b);
    tidy.decided.delete(id);
    return render();
  }
  if (act === "tidyall") {
    for (const x of tidyOpen().filter((x) => x.triage.reasons[0].kind === "stale")) await tidyKeep(x);
    return;
  }
  if (!t) return;
  const keep = t.triage ? t.triage.reasons[0].kind : "over", v = el.dataset.v;
  if (act === "tidyday") {
    // 押したボタン（Enter を押した欄）のそばの日付を読む。同じタスクの欄が、今日の整理と一覧の両方に出ていることがある
    const near = el.closest && el.closest(".tri-day");
    const day = ((near && near.querySelector("[data-tidyday]")) || document.querySelector(`[data-tidyday="${id}"]`)).value;
    if (!day) return toast(tr("日付を選んでください"));
    const d = new Date(), today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    if (day < today) return toast(tr("今日より前の日付は付けられません"));
    const [, m, dd] = day.split("-").map(Number);
    return tidyDo(t, { day, keep: "soon" }, tr`${m}/${dd} を付けました`);  // 付けたばかりの日付で「期限が近い」と聞き直さない（過ぎたら出す）
  }
  if (v === "done") return tidyDo(t, { done: true }, tr("済みにしました"));
  if (v === "drop") return tidyDo(t, { done: true, dropped: true }, tr("やめにしました"));
  if (v === "keep") return tidyKeep(t);
  if (v === "now" || v === "later") {
    const body = { later: v === "later", keep };
    if (t.session_id) body.session_id = null;
    if (t.model) body.model = null;
    return tidyDo(t, body, tr`「${SECS[v]}」へ移しました`);
  }
  if (v === "date") {
    const host = el.closest && (el.closest("[data-tc]") ? `[data-tc="${id}"] ` : el.closest("#tasks [data-task]") ? `#tasks [data-task="${id}"] ` : "");
    tidy.date = tidy.date === id ? null : id; render();
    const i = document.querySelector(`${host || ""}[data-tidyday="${id}"]`); if (i) i.focus();
  }
}
document.addEventListener("keydown", (e) => {
  const i = e.target.closest && e.target.closest("[data-tidyday]");
  if (!i) return;
  if (e.key === "Enter") { e.preventDefault(); tidyAction("tidyday", i); }
  else if (e.key === "Escape") { tidy.date = null; render(); }
});
// 「今日 08:39」「明日 08:30」「12/7(月) 09:00」
function fmtDay(t, now) {
  const d = new Date(t * 1000), n = new Date(now);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const diff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - new Date(n.getFullYear(), n.getMonth(), n.getDate())) / 86400000);
  const day = diff === 0 ? tr("今日") : diff === -1 ? tr("昨日") : diff === 1 ? tr("明日") : `${d.getMonth() + 1}/${d.getDate()}(${wday(d)})`;
  return `${day} ${hm}`;
}
const autoTimes = (a, now) => [a.last_at ? tr`前回 ${fmtDay(a.last_at, now)}` : "", a.next_at ? tr`次回 ${fmtDay(a.next_at, now)}` : ""].filter(Boolean).join(tr("・"));
function autoRowHtml(a, now) {
  return `
  <div class="row k-${AUTO_TONE[a.status] || "ended"}"${paneMQ.matches ? ' tabindex="0"' : ""} data-act="autoopen" data-id="${esc(a.id)}">
    ${a.status === "running" ? '<span class="dot"></span>' : ""}
    <span class="badge">${esc(a.label)}</span>
    <span class="rname" title="${esc(a.title)}\n${esc(a.description || "")}">${esc(a.title)}</span>
    <span class="asched">${esc(a.schedule)}</span>
    <span class="rsum" title="${esc(a.note || "")}">${esc(a.note || "")}</span>
    <span class="atimes">${autoTimes(a, now)}</span>
  </div>`;
}
function autoCardHtml(a, now) {
  const n = caseN.get(a.case) || 0;
  const runs = (a.runs || []).map((r) => `
      <li class="k-${AUTO_TONE[r.status] || "ended"}"${r.session_id ? ` data-act="goto" data-sid="${esc(r.session_id)}" title="${tr`この実行のセッションのカードへ移動`}"` : ""}>
        <span class="rwhen">${fmtDay(r.at, now)}</span><span class="rlabel">${esc(r.label)}</span><span class="rtext" title="${esc(r.text || "")}">${esc(r.text || "")}</span></li>`).join("");
  return `
  <article class="card k-${AUTO_TONE[a.status] || "ended"}">
    <div class="row1"><span class="lead"><span class="badge">${esc(a.label)}</span><span class="asched">${esc(a.schedule)}</span></span><span class="atimes">${autoTimes(a, now)}</span></div>
    <h3 title="${esc(a.title)}">${esc(a.title)}</h3>
    <div class="proj"><span class="pname" title="${esc(a.cwd || "")}">${esc(a.project || tr("フォルダ不明"))}</span></div>
    ${a.note ? `<p class="anote">${esc(a.note)}</p>` : ""}
    ${a.description ? `<div class="ameta">${esc(a.description)}</div>` : ""}
    ${runs ? `<div class="subhead">${tr`最近の実行（これまでに ${a.run_count} 回）`}</div><ul class="aruns">${runs}</ul>` : ""}
    <div class="actions">
      ${n ? `<button class="link" data-act="case" data-case="${esc(a.case)}" title="${tr`このタスクが始めたセッションだけを、区画をまたいで表示します`}">${tr`実行したセッション ${n} 件を表示`}</button>` : ""}
      <span class="ameta" title="${esc(a.path || "")}">${tr`定義：${esc(a.id)}`}</span>
      <span class="spacer"></span>
      <button class="link" data-act="autoclose" data-id="${esc(a.id)}">${tr`たたむ`}</button>
    </div>
  </article>`;
}

