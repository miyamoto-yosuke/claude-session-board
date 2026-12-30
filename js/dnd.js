// 並び替え：タスクをドラッグで入れ替える・別の区分やセッションへ移す
// ---- 並び替え：同じ星の数のタスクの間でだけ、ドラッグで入れ替える ----
const posOf = (t) => (t.position ?? -t.created_at);
function byOrder(a, b) { return (b.important || 0) - (a.important || 0) || posOf(a) - posOf(b); }

// 一緒に並べ替えられる仲間：同じ一覧にいて、星の数が同じ、未完了のもの
function sameGroup(a, b, where) {
  if (!a || !b || a.done || b.done || (a.important || 0) !== (b.important || 0)) return false;
  if (where === "card" || where === "session") return a.session_id === b.session_id && !!a.session_id;
  if (where === "fable") return isFable(a) && isFable(b);
  return !a.session_id && !b.session_id && !!a.later === !!b.later;
}

// id を target の前（after=false）か後ろに置く。前後のタスクの間の値を送る
function reorder(id, targetId, after, where) {
  const byId = new Map(liveTasks().map((t) => [t.id, t]));
  const me = byId.get(id), tg = byId.get(targetId);
  if (!sameGroup(me, tg, where)) return toast(tr("並べ替えは、星の数が同じタスクの間でできます"));
  const rows = liveTasks().filter((t) => t.id !== id && sameGroup(me, t, where)).sort(byOrder);
  const i = rows.findIndex((t) => t.id === targetId);
  const prev = after ? rows[i] : rows[i - 1];
  const next = after ? rows[i + 1] : rows[i];
  const pos = prev && next ? (posOf(prev) + posOf(next)) / 2 : prev ? posOf(prev) + 1 : posOf(next) - 1;
  me.position = pos;  // 返事を待たずに並びを変える
  render();
  api("PATCH", `/api/tasks/${id}`, { position: pos });
}

let dragTask = null;  // { id, where: 'card' か、タスク欄のどの一覧か（now・later・session・fable・spare）, box }
function clearMarks() { document.querySelectorAll(".drop-before, .drop-after").forEach((l) => l.classList.remove("drop-before", "drop-after")); }

// タスクのドラッグ（カード間・受信箱へ）
document.addEventListener("dragstart", (e) => {
  const li = e.target.closest && e.target.closest("li[data-task]");
  if (li) e.dataTransfer.setData("text/task", li.dataset.task);
  dragFromList = !!(li && li.closest("#tasks"));  // タスク欄の中で動かしただけでは、セッションから外さない
  dragTask = li ? { id: Number(li.dataset.task), where: dragFromList ? (li.closest(".tw-sec")?.dataset.sec || tw.view) : "card", box: li.parentElement } : null;
});
document.addEventListener("dragend", () => { dragTask = null; clearMarks(); });
// 同じ一覧の中の行の上：並べ替えの位置に線を出す（星の数が違う行の上では出さない）
function rowTarget(e) {
  const li = e.target.closest && e.target.closest("li[data-task]");
  if (!li || !dragTask || li.parentElement !== dragTask.box || Number(li.dataset.task) === dragTask.id) return null;
  const byId = new Map(liveTasks().map((t) => [t.id, t]));
  const ok = sameGroup(byId.get(dragTask.id), byId.get(Number(li.dataset.task)), dragTask.where);
  const r = li.getBoundingClientRect();
  return { li, ok, after: e.clientY > r.top + r.height / 2 };
}
// 別のまとまりの上：今やる・あとで・Fable の間を、ドラッグで移せる（セッションに付いたものは、Fable へだけ）
function secTarget(e) {
  const sec = dragFromList && dragTask && e.target.closest && e.target.closest(".tw-sec");
  if (!sec || sec.dataset.sec === dragTask.where || sec.dataset.sec === "session") return null;
  const t = liveTasks().find((x) => x.id === dragTask.id);
  return t && !t.done && (!t.session_id || sec.dataset.sec === "fable") ? sec : null;
}
document.addEventListener("dragover", (e) => {
  const sec = secTarget(e);
  if (sec) {
    e.preventDefault(); clearMarks();
    document.querySelectorAll(".drop").forEach((d) => d !== sec && d.classList.remove("drop"));
    sec.classList.add("drop");
    return;
  }
  const row = rowTarget(e);
  if (row) {
    clearMarks();
    document.querySelectorAll(".drop").forEach((d) => d.classList.remove("drop"));
    if (row.ok) { e.preventDefault(); row.li.classList.add(row.after ? "drop-after" : "drop-before"); }
    return;
  }
  clearMarks();
  const z = e.target.closest && e.target.closest("[data-drop]");
  if (z && e.dataTransfer.types.includes("text/task")) {
    e.preventDefault();
    document.querySelectorAll(".drop").forEach((d) => d !== z && d.classList.remove("drop"));
    z.classList.add("drop");
  }
});
document.addEventListener("dragleave", (e) => {
  const z = e.target.closest && e.target.closest("[data-drop]");
  if (z && !z.contains(e.relatedTarget)) z.classList.remove("drop");
});
document.addEventListener("drop", (e) => {
  const sec = secTarget(e);
  if (sec) {
    e.preventDefault(); clearMarks();
    document.querySelectorAll(".drop").forEach((d) => d.classList.remove("drop"));
    const v = sec.dataset.sec;
    api("PATCH", `/api/tasks/${dragTask.id}`, v === "fable" ? { model: "fable" } : { model: null, later: v === "later" });
    return toast(tr`「${SECS[v]}」に移しました`);
  }
  const row = rowTarget(e);
  clearMarks();
  if (row) {
    e.preventDefault();
    document.querySelectorAll(".drop").forEach((d) => d.classList.remove("drop"));
    if (row.ok) reorder(dragTask.id, Number(row.li.dataset.task), row.after, dragTask.where);
    return;
  }
  const z = e.target.closest && e.target.closest("[data-drop]");
  document.querySelectorAll(".drop").forEach((d) => d.classList.remove("drop"));
  const id = e.dataTransfer.getData("text/task");
  if (z && id) {
    e.preventDefault();
    if (!z.dataset.drop && dragFromList) return;
    api("PATCH", `/api/tasks/${id}`, { session_id: z.dataset.drop || null });
  }
});

