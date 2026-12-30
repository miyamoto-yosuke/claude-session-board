// 操作：削除と「元に戻す」、済み、キー操作、入力欄の高さ、通知、API の呼び出し、クリックの振り分け
// ---- 削除：ワンクリックで一覧から消し、8秒間「元に戻す」を出してから本当に削除する ----
const pendingDel = new Map();  // id → { timer, text }
let lastDel = null;
const liveTasks = () => (state ? state.tasks.filter((t) => !pendingDel.has(t.id)) : []);

function commitDelete(id, keepalive) {
  const p = pendingDel.get(id);
  if (!p) return;
  clearTimeout(p.timer);
  pendingDel.delete(id);
  fetch(`/api/tasks/${id}`, { method: "DELETE", keepalive: !!keepalive }).catch(() => toast(tr("削除できませんでした")));
}
function softDelete(id) {
  const t = state && state.tasks.find((x) => x.id === id);
  if (!t || pendingDel.has(id)) return;
  pendingDel.set(id, { text: t.text, timer: setTimeout(() => { commitDelete(id); if (lastDel === id) hideUndo(); }, UNDO_MS) });
  lastDel = id; lastAck = null; lastMove = null;
  render();
  const bar = $("undo");
  bar.querySelector("span").textContent = tr`削除しました：${t.text.length > 24 ? t.text.slice(0, 24) + "…" : t.text}`;
  bar.classList.add("show");
}
// 済みにしたあと8秒間、その場で戻せるようにする（続けて片付けるときの押し間違いのため）
let lastAck = null;  // 直前に済みにしたセッション（1件でも、まとめてでも）
// 済みにする・戻す。返事を待たずに画面を動かす。「未済だけ」のときは、元に戻せる間だけ薄くして残す
function setAcked(sids, on) {
  for (const sid of sids) {
    const s = state.sessions.find((x) => x.session_id === sid);
    if (s) { s.acked = on; s.kind = on ? "acked" : "idle"; s.label = on ? tr("済み") : tr("完了"); s.lane = on ? "done" : "you"; }
    clearTimeout(leaving.get(sid)); leaving.delete(sid);
    if (on) leaving.set(sid, setTimeout(() => { leaving.delete(sid); render(); }, UNDO_MS));
  }
  render();
  if (sids.length === 1) api("POST", `/api/sessions/${sids[0]}/ack`, { acked: on });
  else if (sids.length) api("POST", "/api/acks", { session_ids: sids, acked: on });
}
function showUndoAck(sids) {
  lastAck = sids; lastDel = null; lastMove = null;
  const s = state.sessions.find((x) => x.session_id === sids[0]);
  const bar = $("undo"), name = (s && (s.title || base(s.cwd))) || tr("セッション");
  bar.querySelector("span").textContent = sids.length > 1 ? tr`${sids.length} 件を済みにしました` : tr`済みにしました：${name.length > 24 ? name.slice(0, 24) + "…" : name}`;
  bar.classList.add("show");
  clearTimeout(showUndoAck.t);
  showUndoAck.t = setTimeout(() => { if (lastAck === sids) { lastAck = null; hideUndo(); } }, UNDO_MS);
}
function undoDelete() {
  if (lastMove) {
    const before = lastMove;
    lastMove = null; hideUndo();
    return (async () => {
      for (const b of before) {
        const restore = {};
        for (const k of RESTORE_KEYS) restore[k] = b[k] ?? null;
        await api("PATCH", `/api/tasks/${b.id}`, { restore }).catch(() => null);
      }
    })();
  }
  if (lastAck) {
    const sids = lastAck;
    lastAck = null; hideUndo();
    if (paneMQ.matches) pick.sessions = sids[0]; else cursor = sids[0];
    return setAcked(sids, false);
  }
  const p = lastDel !== null && pendingDel.get(lastDel);
  if (p) { clearTimeout(p.timer); pendingDel.delete(lastDel); }
  lastDel = null;
  hideUndo();
  render();
}
function hideUndo() { $("undo").classList.remove("show"); }
// 8秒たつ前にページを閉じても、削除はきちんと送る
addEventListener("pagehide", () => { for (const id of [...pendingDel.keys()]) commitDelete(id, true); });

// 文をダブルクリックしても編集できる
document.addEventListener("dblclick", (e) => {
  const s = e.target.closest && e.target.closest('[data-act="topen"]');
  if (s) { e.preventDefault(); taskAction("tedit", s); }
});

// 編集欄：Enter で保存、Esc でやめる
document.addEventListener("keydown", (e) => {
  const i = e.target.closest && e.target.closest(".tw-edit");
  if (i) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      const text = i.value.trim();
      tw.edit = null; tw.open = null;
      if (text) api("PATCH", `/api/tasks/${i.dataset.edit}`, { text }); else render();
    } else if (e.key === "Escape") { tw.edit = null; render(); }
    return;
  }
  const a = e.target.closest && e.target.closest("form.add textarea");
  if (a && e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    a.form.requestSubmit();
    return;
  }
  if (e.key === "Escape" && tw.open !== null) { tw.open = null; render(); }
  if (e.key === "Escape" && tw.secAdd !== null && e.target.closest?.("[data-secadd]")) {
    const v = tw.secAdd; e.target.value = ""; tw.secAdd = null; render();
    document.querySelector(`.secadd[data-v="${v}"]`)?.focus();
  }
  if (e.key === "Escape" && addOpen !== null) { addOpen = null; render(); }
});
// 入力欄の高さを、書いた行の数に合わせる
// 隠れている間（幅0）に測ると、placeholder が1文字ずつ折り返して何百pxにもなるので測らない。空なら CSS の高さに戻す
function fitHeight(t) {
  if (t.offsetWidth < 120) return;
  if (!t.value) { t.style.height = ""; return; }
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight + 2, 104) + "px";
}
const refitAll = () => document.querySelectorAll("textarea").forEach(fitHeight);
document.addEventListener("input", (e) => { if (e.target.tagName === "TEXTAREA") fitHeight(e.target); });
document.addEventListener("focusin", (e) => { if (e.target.id === "tw-add") fitHeight(e.target); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) refitAll(); });
try { new ResizeObserver(refitAll).observe($("tasks")); } catch (e) {}
// 検索欄：打つたびに少し待ってから絞る。Esc で消す。f で検索欄へ（文字を入力中は除く）
$("q").addEventListener("input", (e) => { clearTimeout(qTimer); qTimer = setTimeout(() => setQuery(e.target.value), 150); });
$("q").addEventListener("keydown", (e) => {
  if (e.key === "Escape") { e.target.value = ""; clearTimeout(qTimer); setQuery(""); e.target.blur(); }
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "f" || e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
  e.preventDefault();
  $("q").focus(); $("q").select();
});
// n か / で、タスクの追加欄へ（文字を入力中は除く）
document.addEventListener("keydown", (e) => {
  if ((e.key !== "n" && e.key !== "/") || e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
  e.preventDefault();
  $("tw-add").focus();
});

// キー操作（どの幅でも。文字を入力中は除く）：j・k で上下の行へ、Enter で開く、e で済み。
// 3列のときは、選んだ行の中身が真ん中の列に出る（行を選んだあとは ↑・↓ でも動く）。
// それ以外の幅では、選んでいる行に枠を出す（cursor）。Enter でカードに開く・たたむ
let cursor = null;
const curEls = () => [...document.querySelectorAll("#board [data-sess]")].filter((r) => onScreen(r) && !r.closest("#detail"));
function markCursor() {
  document.querySelectorAll("#board .cur").forEach((r) => r.classList.remove("cur"));
  if (paneMQ.matches || !cursor || boardView !== "sessions") return;
  const el = curEls().find((r) => r.dataset.sess === cursor);
  if (el) el.classList.add("cur");
}
function cursorStep(d) {
  const els = curEls();
  if (!els.length) return;
  const i = els.findIndex((r) => r.dataset.sess === cursor);
  const to = els[i < 0 ? 0 : Math.max(0, Math.min(els.length - 1, i + d))];
  cursor = to.dataset.sess;
  markCursor();
  to.scrollIntoView({ block: "nearest" });
}
// e：選んでいる行を済みにして、次の行へ（これまでの応答の、未済の行だけ）
function ackByKey() {
  const sid = paneMQ.matches ? (document.querySelector("#board .row.sel") || {}).dataset?.sess : cursor;
  const s = sid && state.sessions.find((x) => x.session_id === sid), c = s && placed(s);
  if (!c || !inTimeline(c) || s.acked) return;
  if (paneMQ.matches) pickAfter(sid);
  else { const els = curEls(), i = els.findIndex((r) => r.dataset.sess === sid), to = els[i + 1] || els[i - 1]; cursor = to ? to.dataset.sess : null; }
  setAcked([sid], true);
  showUndoAck([sid]);
}
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing || !state) return;
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
  if (e.key === "e" && boardView === "sessions") { e.preventDefault(); return ackByKey(); }
  if (paneMQ.matches) {
    const onRow = t && t.classList && t.classList.contains("row");
    const d = e.key === "j" || (onRow && e.key === "ArrowDown") ? 1 : e.key === "k" || (onRow && e.key === "ArrowUp") ? -1 : 0;
    if (d) { e.preventDefault(); pickStep(d); }
    else if (onRow && e.key === "Enter") { e.preventDefault(); pickRow(rowKey(t), true); }
    return;
  }
  if (boardView !== "sessions") return;
  if (e.key === "j" || e.key === "k") { e.preventDefault(); cursorStep(e.key === "j" ? 1 : -1); }
  else if (e.key === "Enter" && cursor && !(t && t.closest && t.closest("button, a, summary, [contenteditable]"))) {
    e.preventDefault();
    if (openRows.has(cursor)) openRows.delete(cursor); else { openRows.add(cursor); loadHint(cursor); }
    render();
  }
});

// 出す件数は窓の高さで決まるので、大きさが変わったら描き直す
addEventListener("resize", () => { clearTimeout(tw.rz); tw.rz = setTimeout(() => { if (stacked()) render(); }, 150); });

// カードの入力欄は、何も書かずに外を押したら閉じる
document.addEventListener("focusout", (e) => {
  const i = e.target.closest && e.target.closest("[data-addfor]");
  if (i && !i.value.trim()) setTimeout(() => { if (addOpen === i.dataset.addfor && !document.activeElement?.closest?.("[data-addfor]")) { addOpen = null; render(); } }, 150);
});

// 見出しの下の入力欄も同じ
document.addEventListener("focusout", (e) => {
  const i = e.target.closest && e.target.closest("[data-secadd]");
  if (i && !i.value.trim()) setTimeout(() => {
    const now = document.querySelector("[data-secadd]");
    if (tw.secAdd === i.dataset.secadd && now && !now.value.trim() && document.activeElement !== now && document.hasFocus()) { tw.secAdd = null; render(); }
  }, 150);
});

// ---- 通知 ----
let notifyOn = false;
try { notifyOn = localStorage.getItem("notify") === "1" && Notification.permission === "granted"; } catch (e) {}
function updateNotifyBtn() { $("notify").textContent = tr("通知: ") + (notifyOn ? tr("オン") : tr("オフ")); }
updateNotifyBtn();
$("notify").onclick = async () => {
  if (!notifyOn && Notification.permission !== "granted") {
    if ((await Notification.requestPermission()) !== "granted") return toast(tr("ブラウザで通知が許可されませんでした"));
  }
  notifyOn = !notifyOn;
  try { localStorage.setItem("notify", notifyOn ? "1" : "0"); } catch (e) {}
  updateNotifyBtn();
};
function notifyChanges(kinds) {
  if (prevKind && notifyOn) {
    for (const [sid, k] of Object.entries(kinds)) {
      const before = prevKind[sid];
      if (!before || before.label === k.label) continue;
      if (k.kind === "attention" || (k.kind === "idle" && before.kind === "running")) {
        new Notification(`${k.label}: ${k.title || sid.slice(0, 8)}`, { body: tr("セッションボード"), tag: sid });
      }
    }
  }
  prevKind = kinds;
}

// ---- 操作 ----
async function api(method, url, body) {
  const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) toast(tr("保存できませんでした"));
  return r;
}
function toast(msg) {
  const t = $("toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 1800);
}

document.addEventListener("submit", (e) => {
  const f = e.target.closest("form.add");
  if (!f) return;
  e.preventDefault();
  const input = f.querySelector("textarea");
  const text = input.value.trim();
  if (!text) return;
  input.value = ""; fitHeight(input);
  if (!f.dataset.quick && !f.dataset.sec) { addOpen = null; render(); }  // カードの入力欄は、追加したら閉じる
  const body = { text, session_id: f.dataset.sid || null };
  if (f.dataset.quick || f.dataset.sec) {
    const to = f.dataset.sec || addView();
    if (to === "fable") body.model = "fable";
    body.later = to === "later";  // タスク欄は、見ている一覧（今やる／あとで）に入れる
    if (to === "session" || to === "spare") toast(tr("「今やる」に追加しました"));
  }
  api("POST", "/api/tasks", body).then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (!d || !d.id) return;
    tw.added = d.id; render();
    clearTimeout(tw.addedT); tw.addedT = setTimeout(() => { tw.added = null; render(); }, 4000);
  }).catch(() => {});
});

// 「開く」（アプリのリンク）：サーバー（この PC）に頼んで、Claude のアプリをそのセッションに切り替える
async function appOpen(sid) {
  const r = await fetch(`/api/sessions/${encodeURIComponent(sid)}/open`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => null);
  if (!r || !r.ok) toast(tr("アプリで開けませんでした"));
}

document.addEventListener("click", async (e) => {
  const open = e.target.closest("a.snap-open");
  if (open) {  // 「開く」は、行を開かない。アプリのリンクはサーバーに頼み、claude.ai のページはリンクへ進む
    if (open.dataset.appsid) { e.preventDefault(); appOpen(open.dataset.appsid); }
    return;
  }
  const el = e.target.closest("[data-act]");
  if (!el) return;
  const act = el.dataset.act;
  if (act.startsWith("tidy")) return tidyAction(act, el);
  if (act[0] === "t" && act !== "toggle" || act === "goto") return taskAction(act, el);
  if (act === "addopen") {
    addOpen = el.dataset.sid; render();
    const i = document.querySelector(`[data-addfor="${CSS.escape(addOpen)}"]`); if (i) i.focus();
    return;
  }
  if (act === "toggle") api("PATCH", `/api/tasks/${el.dataset.id}`, { done: el.checked });
  else if (act === "del") softDelete(Number(el.dataset.id));
  else if (act === "undodel") undoDelete();
  else if (act === "hint") {
    // 全文を開いたかどうかを覚えておく（ほかのセッションが動いて描き直しても閉じない）
    if (openHints.has(el.dataset.sid)) openHints.delete(el.dataset.sid); else openHints.add(el.dataset.sid);
    loadHint(el.dataset.sid);
    render();
  }
  else if (act === "ack" || act === "unack") {
    const on = act === "ack";
    if (on) pickAfter(el.dataset.sid);
    setAcked([el.dataset.sid], on);
    if (on) showUndoAck([el.dataset.sid]);
  }
  else if (act === "pastview") {
    pastView = el.dataset.v;
    try { localStorage.setItem("pastview", pastView); } catch (e) {}
    openOlder(); render();
  }
  else if (act === "ackmany") {
    const sids = (bulk[el.dataset.k] || []).filter((sid) => { const x = state.sessions.find((y) => y.session_id === sid); return x && !x.acked; });
    if (sids.length) { setAcked(sids, true); showUndoAck(sids); }
  }
  else if (act === "autoopen") { if (paneMQ.matches) return pickRow(el.dataset.id); openAuto.add(el.dataset.id); render(); }
  else if (act === "autoclose") { openAuto.delete(el.dataset.id); render(); }
  else if (act === "autojump") setView("auto");
  else if (act === "jump") {
    if (boardView !== "sessions") setView("sessions");
    // すぐ移動する（リモートデスクトップでは、滑らかに動かすとかくつくため）
    scrollTo({ top: 0 });
  }
  else if (act === "view") setView(el.dataset.v);
  else if (act === "case") setCase(el.dataset.case);
  else if (act === "caseclear") setCase(null);
  else if (act === "rowopen") openRow(el.dataset.sid);
  else if (act === "rowclose") { openRows.delete(el.dataset.sid); render(); }
  else if (act === "star") {
    const n = Number(el.dataset.n), level = Number(el.dataset.cur) === n ? 0 : n;
    const s = state.sessions.find((x) => x.session_id === el.dataset.sid);
    if (s) { s.stars = level; render(); }  // 返事を待たずに動かす
    api("POST", `/api/sessions/${el.dataset.sid}/star`, { level });
  }
  else if (act === "hide") api("POST", `/api/sessions/${el.dataset.sid}/hide`, { hidden: true });
});

