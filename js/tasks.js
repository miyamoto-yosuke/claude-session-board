// タスク欄（今やる／あとで）：折りたたみ、出す件数、描画（renderTasks）、タスクの操作（taskAction）
// ---- タスク欄（今やる／あとで）：受信箱と各セッションのネクストタスクを1つのリストに。パネルのタスク欄と同じ決まり ----
// ふだん出す件数：狭い幅（上の帯）は5件、広い幅（右カラム）は12件。残りは「ほか n 件を表示」
const wideMQ = matchMedia("(min-width: 1000px)");
const taskLimit = () => (wideMQ.matches ? 12 : 5);
const UNDO_MS = 8000;   // 完了にしてから「元に戻す」を出しておく時間
const tw = { view: "now", showAll: false, open: null, edit: null, openCard: null, confirm: null, fold: false, showDone: false };
wideMQ.addEventListener("change", () => { tw.showAll = false; if (state) render(); });
try { const v = localStorage.getItem("taskView"); if (v === "later" || v === "session" || v === "spare" || v === "fable") tw.view = v; } catch (e) {}
// はじめは、どの幅でも開いておく（細い欄ではじめたたんでいたら、スマホで「タスクが出ていない」になった）。
// 開け閉めは、細い欄（640px 以下）とそれ以外で別に覚える
const narrowMQ = matchMedia("(max-width: 640px)");
const foldKey = () => (narrowMQ.matches ? "taskFoldNarrow" : "taskFold");
function readFold() { let v = null; try { v = localStorage.getItem(foldKey()); } catch (e) {} tw.fold = v === "1"; }
readFold();
narrowMQ.addEventListener("change", () => { readFold(); if (state) render(); });
let dragFromList = false;
// タスク欄が右の列にあるとき（1000px 以上）は、タブで切り替えずに4つのまとまりを全部出す。⚡ の一覧を見ているときだけは1つの一覧
const SECS = { now: tr("今やる"), later: tr("あとで"), fable: "Fable", session: tr("セッション") };
const stacked = () => wideMQ.matches && tw.view !== "spare";
tw.secAdd = null;  // 「＋ 追加」を押して、見出しの下に入力欄を開いているまとまり
tw.added = null;   // いま追加したタスクの番号（少しの間、色を付けて知らせる）
tw.secFold = new Set();
try { tw.secFold = new Set(JSON.parse(localStorage.getItem("taskSecFold") || "[]")); } catch (e) {}
const addView = () => (stacked() ? "now" : tw.view);
function showSec(v) {
  if (tw.secFold.delete(v)) saveSecFold();
  if (tw.fold) { tw.fold = false; try { localStorage.setItem(foldKey(), "0"); } catch (e) {} }
  render();
  const sec = document.querySelector(`.tw-sec[data-sec="${v}"]`), box = document.querySelector(".tw-body");
  box.scrollTop += sec.getBoundingClientRect().top - box.getBoundingClientRect().top;
  sec.classList.remove("flash"); void sec.offsetWidth; sec.classList.add("flash");
}
tw.secAll = new Set();  // 「ほか n 件」を開いているまとまり
// まとまりごとに、はじめに出す件数を決める。「今やる」は全部。残りは、欄の高さに入る分を1件ずつ順に配る（少なくとも1件）。
// こうすると、どのまとまりも見出しと頭の数件が見え、画面が高いほど多く出る
const TWO_COLS = matchMedia("(min-width: 2560px)");
tw.rowPx = new Map();
const secWidth = () => (document.querySelector('.tw-sec[data-sec="now"]').clientWidth || 290) - 30;
const rowSig = (t, width) => `${t.id}|${width}|${t.important || 0}|${t.spare ? 1 : 0}|${t.send_state || ""}|${t.text}`;
function measureRows(items) {  // 新しく測ったものがあれば true
  const width = secWidth(), byId = new Map(Object.values(items).flat().map((t) => [t.id, t]));
  let fresh = false;
  if (tw.rowPx.size > 600) tw.rowPx.clear();
  for (const li of document.querySelectorAll("#tw-stack li[data-task]:not(.open):not(.done)")) {
    const t = byId.get(Number(li.dataset.task));
    if (!t || !li.offsetHeight || li.querySelector(".tw-edit")) continue;
    const k = rowSig(t, width);
    if (tw.rowPx.get(k) !== li.offsetHeight) { tw.rowPx.set(k, li.offsetHeight); fresh = true; }
  }
  return fresh;
}
function secCaps(items) {
  const width = secWidth();
  const lineLen = (t) => [...t.text.split("\n")[0]].reduce((n, c) => n + (c.charCodeAt(0) < 256 ? 7 : 13), 0);
  // 一度描いた行は、測った高さを使う（measureRows）。まだ描いていない行だけ、文の長さから見積もる
  const rowH = (t) => tw.rowPx.get(rowSig(t, width)) ?? (lineLen(t) + ((t.important || 0) ? 50 : 0) + (t.spare ? 80 : 0) > width ? 48 : 27);
  const cost = (v, i) => rowH(items[v][i]) + (v === "session" && items[v][i].session_id !== items[v][i - 1]?.session_id ? 22 : 0);
  const caps = {}, MORE = 24;  // MORE＝「ほか n 件を表示」の行の高さ
  for (const col of TWO_COLS.matches ? [["now", "later"], ["session", "fable"]] : [["now", "session", "fable", "later"]]) {
    // 欄の高さ（CSS の max-height）から、追加欄・余白・下の「済みにしたもの」を除いた高さ
    let room = innerHeight - 80 - document.querySelector(".tw-top").offsetHeight - ($("tw-foot").offsetHeight + 10) - 30;
    const open = [];
    for (const v of col) {
      room -= 46 + (v === "fable" ? 24 : 0) + (tw.secAdd === v ? 56 : 0);
      caps[v] = 0;
      if (tw.secFold.has(v)) continue;
      if (v === "now" || tw.secAll.has(v)) { caps[v] = items[v].length; items[v].forEach((_, i) => { room -= cost(v, i); }); }
      else { open.push(v); room -= MORE; }
    }
    for (let k = 0, more = true; more; k++) {
      more = false;
      for (const v of open) {
        if (caps[v] !== k || k >= items[v].length) continue;
        const h = cost(v, k) - (k === items[v].length - 1 ? MORE : 0);  // 最後の1件まで出せたら「ほか n 件」の行は要らない
        if (k >= 1 && h > room) continue;
        room -= h; caps[v] = k + 1; more = true;
      }
    }
  }
  return caps;
}
function saveSecFold() { try { localStorage.setItem("taskSecFold", JSON.stringify([...tw.secFold])); } catch (e) {} }

function renderTasks(now) {
  const all = liveTasks();
  const view = tw.view;  // now 今やる / later あとで / session セッションの次にやること
  const names = {}, recent = {}, topics = {}, pcs = {};
  for (const s of state.sessions) {
    names[s.session_id] = s.title || base(s.cwd) || s.session_id.slice(0, 8);
    pcs[s.session_id] = pcAttr(s);
    topics[s.session_id] = s.topic || "";
    recent[s.session_id] = s.updated_at;
  }
  // 完了直後のものは「元に戻す」のため少しだけ残す
  const live = (t) => !t.done || (t.done_at && now - t.done_at * 1000 < UNDO_MS);
  // 検索中は、文（と付いているセッションの名前・作業名）に合うものだけ
  const visible = (t) => live(t) && taskHit(t, t.session_id ? names[t.session_id] + "\n" + topics[t.session_id] : "");
  qTaskN = query.length ? all.filter((t) => !t.done && visible(t)).length : 0;
  // Fable 待ちは Fable のタブだけに出す。ただし日付の来たものは、見落とさないように「今やる」にも出す
  const d0 = new Date(now), today = `${d0.getFullYear()}-${String(d0.getMonth() + 1).padStart(2, "0")}-${String(d0.getDate()).padStart(2, "0")}`;
  const parked = (t) => isFable(t) && !(!t.session_id && t.day && t.day <= today);
  const own = all.filter((t) => !t.session_id && !parked(t));  // 今やる・あとで は、セッションに付いていないタスク
  const nNow = own.filter((t) => !t.done && !t.later).length;
  const nLater = own.filter((t) => !t.done && t.later).length;
  const nSess = all.filter((t) => !t.done && t.session_id && !isFable(t)).length;
  const nFable = all.filter((t) => !t.done && isFable(t)).length;
  const nSpare = all.filter((t) => !t.done && t.spare && t.send_state !== "sent").length;
  const u = state.usage;
  const lists = {
    // 今やる・あとで：星 → 手で決めた順
    now: own.filter((t) => visible(t) && !t.later).sort(byOrder),
    later: own.filter((t) => visible(t) && t.later).sort(byOrder),
    // Fable 待ち：セッションに付いたものも一緒に。星 → 手で決めた順
    fable: all.filter((t) => visible(t) && isFable(t)).sort(byOrder),
    // ⚡：どのタブのものも一緒に。送れるもの（セッション付き）を先に
    spare: all.filter((t) => visible(t) && t.spare).sort((a, b) => Number(!a.session_id) - Number(!b.session_id) || byOrder(a, b)),
    // セッションごとにまとめる：最近動いたセッションから。中は 星 → 手で決めた順
    session: all.filter((t) => visible(t) && t.session_id && !isFable(t)).sort((a, b) =>
      (a.session_id === b.session_id ? 0 : (recent[b.session_id] || 0) - (recent[a.session_id] || 0) || a.session_id.localeCompare(b.session_id))
      || byOrder(a, b)),
  };
  const stack = stacked();
  const list = lists[view];
  const LIMIT = taskLimit();
  if (list.length <= LIMIT) tw.showAll = false;
  const shown = tw.showAll ? list : list.slice(0, LIMIT);
  const hidden = list.length - shown.length;
  // 済みにしたもの：この24時間にチェックしたタスク（サーバーが送ってくる範囲）。どのタブのものも一緒に、新しい順
  const doneList = all.filter((t) => t.done).sort((a, b) => (b.done_at || 0) - (a.done_at || 0));
  if (!doneList.length) tw.showDone = false;

  const tab = (v, label, n, cls = "", tip = "") => `<button class="${view === v ? "on" : ""}${cls}" title="${tip}" data-act="tview" data-v="${v}">${label}<span class="n">${n}</span></button>`;
  $("tw-tabs").stableHTML = `${tab("now", tr("今やる"), nNow)}${tab("later", tr("あとで"), nLater)}${tab("session", tr("セッション"), nSess)}${tab("fable", "Fable", nFable, fableReady() && nFable ? " ready" : "", tr("Fable が使えるようになったら取り掛かるタスク"))}`;
  // ⚡：残量とリセットまでの時間は、マウスを乗せると出る（ふだんの残量はページ上部に出ている）
  const usageText = u ? tr`${u.label} 残り${u.remaining}%・リセットまで${fmtDur(u.seconds_left * 1000)}` : "";
  const good = u && u.good_time && nSpare;
  $("tw-tools").stableHTML = `
    ${nSpare || view === "spare" ? `<button class="chip-bolt${view === "spare" ? " on" : ""}${good ? " good" : ""}" data-act="tview" data-v="${view === "spare" ? "now" : "spare"}" title="${tr`⚡ の付いたタスクだけを見る${usageText ? tr`（${usageText}）` : ""}`}">${good ? tr`⚡ 投げどき ${nSpare}` : `⚡ ${nSpare}`}</button>` : ""}
    <button class="fold" data-act="tfold" title="${tw.fold ? tr("タスク欄をひらく") : tr("タスク欄をたたむ（タブと追加欄だけにする）")}">${tw.fold ? "▸" : "▾"}${narrowMQ.matches ? (tw.fold ? tr(" 開く") : tr(" たたむ")) : ""}</button>`;
  $("tasks").classList.toggle("folded", tw.fold);
  $("tasks").classList.toggle("stacked", stack);
  $("tw-stack").hidden = !stack;
  // 残量メーターは ⚡ の一覧を見ているときだけ
  $("tw-meter").className = "meter" + (view === "fable" ? (fableReady() ? " good" : "") : u && u.good_time ? " good" : "");
  $("tw-meter").stableHTML = view === "fable" ? fableMeter(now) : u && view === "spare"
    ? `<span>${usageText}</span><span class="bar"><i style="width:${u.remaining}%"></i></span>${u.good_time ? `<span>${tr("今のペースだと使い残しそうです")}</span>` : ""}`
    : "";
  // 追加欄はどのタブでも出す（高さが跳ねないように）。セッション・⚡ のタブで足したものは「今やる」に入る
  const to = addView();
  $("tw-add").placeholder = stack ? tr("＋ 今やる に追加") : to === "fable" ? tr("＋ Fable でやることを追加") : to === "later" ? tr("＋ あとでやることを追加") : tr("＋ タスクを追加");

  const where = (sid) => names[sid] || tr("（終了したセッション）");
  const goto = (sid, full) => `<button class="where${pcs[sid] ? " pc" : ""}"${pcs[sid] || ""} data-act="goto" data-sid="${esc(sid)}" title="${tr`${esc(where(sid))}${topics[sid] ? "\n" + esc(topics[sid]) : ""}（押すとカードへ移動）`}">${hl(where(sid))}${full && topics[sid] ? `<b>${hl(topics[sid])}</b>` : ""}</button>`;
  // 行：☐ 文 [セッション名] [操作アイコン（マウスを乗せると出る）][☆☆☆]。文を押すと全文を開く
  const row = (t, view = tw.view) => {
    const editing = tw.edit === editKey("w", t);
    const isOpen = tw.open === t.id && !t.done && !editing;
    const meta = dayHtml(t, now) + (view === "fable" ? "" : fableMark(t)) + (t.done || !t.session_id || (stack && view === "session") ? "" : goto(t.session_id));
    const lv = t.important || 0;
    const late = !t.done && !editing && !!t.day && t.day < today && !tidy.decided.has(t.id) && !tidyShown.has(t.id);  // 文の先頭の日付を過ぎた（今日の整理に出ているものは、そちらで）
    const over = t.done || editing ? "" : `<span class="ttools over">${toolButtons(t, "w")}${lv ? "" : starButtons(t)}</span>`;
    const tail = t.done ? `<button class="link" data-act="tundo" data-id="${t.id}">${tr`元に戻す`}</button>` : spareHtml(t) + (view === "fable" && fableReady() && !editing ? `<button class="tcopy" data-act="tcopy" data-id="${t.id}" title="${tr`文をコピーして、Fable のセッションに貼る`}">${tr`コピー`}</button>` : "") + (lv ? starButtons(t) : "");
    return `<li data-task="${t.id}" draggable="${editing ? "false" : "true"}" class="${t.done ? "done" : ""}${weightCls(t, now)}${isOpen ? " open" : ""}${t.id === tw.added ? " added" : ""}">
      <div class="tw-row"><input type="checkbox" data-act="tdone" data-id="${t.id}" ${t.done ? "checked" : ""}><span class="twrap">${taskText(t, "w", "tw-text")}${over}</span>${meta}${tail}</div>
      ${isOpen ? `<div class="tw-full">${esc(t.text)}</div>` : ""}
      ${late ? `<div class="tw-overacts">${["done", "date", "drop"].map((v) => tidyBtn(t, v)).join("")}</div>${tidy.date === t.id ? tidyDayRow(t) : ""}` : ""}
      ${t.spare && t.send_state === "error" && t.send_error ? `<div class="tw-err">${tr`送れませんでした：${esc(t.send_error)}`}</div>` : ""}
    </li>`;
  };
  const empties = { now: tr("今やることはありません。"), later: tr("あとでやることはありません。"), session: tr("セッションの次にやることはありません。"), spare: tr("⚡ の付いたタスクはありません。"), fable: tr("Fable でやりたいことを、ここにためておけます。使えるようになったら通知します。") };
  patchList($("tw-list"), stack ? [] : shown.map((t) => ({ key: "t" + t.id, html: row(t) })), stack ? "" : `<li class="tw-empty">${empties[view]}</li>`);
  // 日付の来た Fable のタスクは「今やる」に出るので、Fable には重ねて出さない
  const items4 = { now: lists.now, later: lists.later, session: lists.session, fable: lists.fable.filter(parked) };
  const drawSecs = (caps) => { for (const sec of document.querySelectorAll(".tw-sec")) {
    const v = sec.dataset.sec;
    if (!sec._made) { sec.innerHTML = `<div class="tw-sechead"></div><div class="secform"></div><div class="meter"></div><ul class="tw"></ul><div class="secfoot"></div>`; sec._made = true; }
    const [head, form, meter, ul, foot] = sec.children;
    if (!stack) { patchList(ul, [], ""); form.stableHTML = ""; continue; }
    // いま追加したものが「ほか n 件」の中に入るときも、その間は出す（どこへ行ったか分からなくならないように）
    const items = items4[v], cap = Math.max(caps[v], tw.added === null || tw.secFold.has(v) ? 0 : items4[v].findIndex((t) => t.id === tw.added) + 1);
    const n = items.filter((t) => !t.done).length, shut = tw.secFold.has(v);
    head.stableHTML = `<button class="secname" data-act="tsecfold" data-v="${v}" aria-expanded="${!shut}" title="${shut ? tr("ひらく") : tr("たたむ")}">${shut ? "▸" : "▾"} ${SECS[v]}<span class="n">${n}</span></button>`
      + (v === "session" ? "" : `<button class="secadd" data-act="tsecadd" data-v="${v}" title="${tr`「${SECS[v]}」に追加`}">${tr`＋ 追加`}</button>`);
    form.stableHTML = tw.secAdd === v ? `<form class="add" data-sid="" data-sec="${v}"><textarea rows="1" data-key="sec:${v}" data-secadd="${v}" placeholder="${tr`「${SECS[v]}」に追加するタスク`}" aria-label="${tr`「${SECS[v]}」に追加するタスク`}"></textarea><div class="tw-hint">${tr`Enter で追加（続けて書けます）・Esc で閉じる`}</div></form>` : "";
    meter.className = "meter" + (fableReady() ? " good" : "");
    meter.hidden = v !== "fable" || shut;
    meter.stableHTML = v === "fable" ? fableMeter(now) : "";
    const lines = [];
    items.slice(0, cap).forEach((t, i, a) => {
      // セッションの名前は、行ごとに出さずに見出しとして1回だけ（本文の幅を削らないように）
      if (v === "session" && t.session_id !== a[i - 1]?.session_id) lines.push({ key: "w" + t.session_id, html: `<li class="tw-who">${goto(t.session_id, true)}</li>` });
      lines.push({ key: "t" + t.id, html: row(t, v) });
    });
    const rest = items.length - cap;
    foot.stableHTML = shut ? "" : rest > 0 ? `<button class="link more" data-act="tsecall" data-v="${v}">${tr`ほか ${rest} 件を表示`}</button>`
      : tw.secAll.has(v) ? `<button class="link more" data-act="tsecall" data-v="${v}">${tr`少なく表示`}</button>` : "";
    patchList(ul, lines, shut ? "" : `<li class="tw-empty">${empties[v]}</li>`);
  } };
  drawSecs(stack ? secCaps(items4) : {});
  $("tw-list").className = "tw" + (tw.showAll ? " all" : "");

  $("tw-foot").stableHTML = [
    hidden > 0 && !stack ? `<button class="link" data-act="tall">${tr`ほか ${hidden} 件を表示`}</button>` : "",
    tw.showAll && list.length > LIMIT && !stack ? `<button class="link" data-act="tall">${tr`${LIMIT}件に戻す`}</button>` : "",
    doneList.length ? `<button class="link" data-act="tdonelist" title="${tr`この24時間に済みにしたタスク（▶ でセッションへ送ったものを含む。押すと一覧。元に戻せます）`}">${tr`済みにしたもの ${doneList.length} ${tw.showDone ? "▾" : "▸"}`}</button>` : "",
  ].join("") + (tw.showDone ? `<ul class="tw donelist">${doneList.map((t) => `
      <li class="done"><div class="tw-row"><span class="tw-text" title="${esc(t.text)}">${esc(t.text.split("\n")[0])}</span>
        <span class="when">${t.done_at ? fmtAt(t.done_at, now) + (t.dropped ? tr(" にやめた") : t.send_state === "sent" ? tr(" に送信") : tr(" に済み")) : ""}</span>
        <button class="link" data-act="tundo" data-id="${t.id}">${tr`元に戻す`}</button></div></li>`).join("")}</ul>` : "");
  // 描いた行の高さを測り、見積もりと違ったら件数を決め直す（入るのに「ほか n 件」に隠れるのを防ぐ）
  if (stack && !tw.fold) for (let i = 0; i < 4 && measureRows(items4); i++) drawSecs(secCaps(items4));
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) {}
  // クリップボードの許可が無いブラウザ（アプリの内蔵ブラウザなど）では、選択してコピーする
  const a = document.createElement("textarea");
  a.value = text; a.style.cssText = "position:fixed;opacity:0"; document.body.append(a); a.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) {}
  a.remove();
  return ok;
}

// タスク欄の操作。描き直すだけのものはその場で render する
function taskAction(act, el) {
  const id = el.dataset.id;
  if (act === "tview" && wideMQ.matches && el.dataset.v !== "spare") {  // 全部出しているときは、そのまとまりへ移動する
    if (tw.view === "spare") { tw.view = "now"; try { localStorage.setItem("taskView", "now"); } catch (e) {} }
    showSec(el.dataset.v);
  }
  else if (act === "tsecfold") {
    if (!tw.secFold.delete(el.dataset.v)) tw.secFold.add(el.dataset.v);
    saveSecFold(); render();
  }
  else if (act === "tsecall") { if (!tw.secAll.delete(el.dataset.v)) tw.secAll.add(el.dataset.v); render(); }
  else if (act === "tsecadd") {  // 押した見出しのすぐ下に、入力欄を開く（上の追加欄へ飛ばすと、何が起きたか分からないため）
    tw.secAdd = el.dataset.v;
    if (tw.secFold.delete(tw.secAdd)) saveSecFold();
    render();
    document.querySelector("[data-secadd]").focus();
  }
  else if (act === "tview") {
    tw.view = el.dataset.v; tw.open = null; tw.edit = null; tw.showAll = false;
    try { localStorage.setItem("taskView", tw.view); } catch (e) {}
    // たたんでいるときにタブを押したら、開く（開かないと、押しても何も変わらないように見える）
    if (tw.fold) { tw.fold = false; try { localStorage.setItem(foldKey(), "0"); } catch (e) {} }
    render();
    // 欄の外（上の「Fable 使えます」など）から押したときは、タスク欄まで移動する（1列のときは、欄が下のほうにあって見えない）
    // 上に貼り付いている見出しの帯に隠れないよう、帯のすぐ下に欄の頭を合わせる
    if (el.closest && !el.closest("#tasks")) {
      scrollBy({ top: $("tasks").getBoundingClientRect().top - document.querySelector("header").getBoundingClientRect().bottom - 8 });
    }
  }
  else if (act === "tdonelist") { tw.showDone = !tw.showDone; render(); }
  else if (act === "tfold") { tw.fold = !tw.fold; try { localStorage.setItem(foldKey(), tw.fold ? "1" : "0"); } catch (e) {} render(); }
  else if (act === "tall") { tw.showAll = !tw.showAll; render(); }
  else if (act === "topen") {
    if (el.dataset.scope === "c") { tw.openCard = tw.openCard === Number(id) ? null : Number(id); return render(); }  // カードの中：押すと全文
    tw.open = tw.open === Number(id) ? null : Number(id); render();
  }
  else if (act === "tclose") { tw.open = null; render(); }
  else if (act === "tedit") {
    tw.edit = `${el.dataset.scope || "w"}:${id}`; tw.open = null; render();
    const i = document.querySelector(`[data-key="edit:${tw.edit}"]`); if (i) { fitHeight(i); i.focus(); i.select(); }
  }
  else if (act === "tstar") {
    const n = Number(el.dataset.n), cur = Number(el.dataset.cur);
    api("PATCH", `/api/tasks/${id}`, { important: cur === n ? 0 : n });
  }
  else if (act === "tdone") {
    api("PATCH", `/api/tasks/${id}`, { done: el.checked });
    if (el.checked) setTimeout(render, UNDO_MS + 500);  // 「元に戻す」を消すための描き直し
  }
  else if (act === "tundo") api("PATCH", `/api/tasks/${id}`, { done: false });
  else if (act === "timp") api("PATCH", `/api/tasks/${id}`, { important: el.dataset.v === "1" });
  else if (act === "tlater") { tw.open = null; api("PATCH", `/api/tasks/${id}`, { later: el.dataset.v === "1" }); }
  else if (act === "tspare") api("PATCH", `/api/tasks/${id}`, { spare: el.dataset.v === "1" });
  else if (act === "tmodel") {
    tw.open = null; api("PATCH", `/api/tasks/${id}`, { model: el.dataset.v || null });
    toast(el.dataset.v ? tr("Fable 待ちに回しました") : tr("Fable 待ちから外しました"));
  }
  else if (act === "tcopy") {
    const t = state.tasks.find((x) => x.id === Number(id));
    if (t) copyText(t.text).then((ok) => toast(ok ? tr("コピーしました。Fable のセッションに貼ってください") : tr("コピーできませんでした")));
  }
  else if (act === "tsend") { tw.confirm = Number(id); render(); }
  else if (act === "tsendno") { tw.confirm = null; render(); }
  else if (act === "tsendyes") { tw.confirm = null; api("PATCH", `/api/tasks/${id}`, { send: true }); }
  else if (act === "tdel") { tw.open = null; softDelete(Number(id)); }
  else if (act === "goto") {
    if (boardView !== "sessions") setView("sessions");  // カードはセッションのタブにある
    let card = document.querySelector(`[data-sess="${CSS.escape(el.dataset.sid)}"]`);
    if (!card) return toast(tr("このセッションはボードに出ていません"));
    if (card.classList.contains("row")) {
      openRow(el.dataset.sid);
      card = document.querySelector(`[data-sess="${CSS.escape(el.dataset.sid)}"]`);
    }
    const d = card.closest("details"); if (d) d.open = true;
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.classList.remove("flash"); void card.offsetWidth; card.classList.add("flash");
  }
}

