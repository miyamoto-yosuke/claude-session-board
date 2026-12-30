// 写し：読むだけにする。変える操作は止めて、ひとこと出す（ボードのスクリプトの後に読み込む）
// ボードに data-act を足したら、下のどちらかに入れる（tests/test_snapshot.py が、入れ忘れを止める）
const RO_MSG = tr("この写しでは変更できません");
const WRITE_ACTS = new Set(["ack", "ackmany", "unack", "hide", "star", "toggle", "tdone", "tundo", "tstar", "tspare", "tmodel", "tlater",
  "tedit", "del", "tsend", "tsendyes", "tsendno", "tidy", "tidyday", "tidyended", "tidyall", "tidyundo", "undodel", "addopen", "tsecadd"]);
const READ_ACTS = new Set(["rowopen", "rowclose", "autoopen", "autoclose", "hint", "view", "pastview", "case", "caseclear", "goto", "jump", "autojump",
  "topen", "tview", "tall", "tsecall", "tsecfold", "tfold", "tdonelist", "tcopy", "tidyopen", "tidyfold"]);
const roTyping = (t) => t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);

document.addEventListener("click", (e) => {
  if (e.target.closest && e.target.closest("a.snap-open")) return e.stopPropagation();  // 「開く」は、行を開かずにリンクへ進む
  const el = e.target.closest && e.target.closest("[data-act]");
  if (!el || READ_ACTS.has(el.dataset.act)) return;
  e.preventDefault(); e.stopImmediatePropagation(); toast(RO_MSG);  // 変える操作と、知らない操作は止める
}, true);
for (const ev of ["dragstart", "submit", "dblclick"]) {
  document.addEventListener(ev, (e) => { e.preventDefault(); e.stopImmediatePropagation(); }, true);
}
document.addEventListener("keydown", (e) => {  // e（済み）・n・/（タスクの追加）は使わない
  if (e.ctrlKey || e.metaKey || e.altKey || roTyping(e.target)) return;
  if (e.key === "e" || e.key === "n" || e.key === "/") e.stopImmediatePropagation();
}, true);

// それでも書き込みに進んだときは、断って、写しの状態に戻す
window.snapshotRefuse = () => {
  toast(RO_MSG);
  setTimeout(() => { const t = window.snapshotText(); if (t) { state = JSON.parse(t); render(); } }, 0);
};

// 「開く」（そのセッションの claude.ai のページへのリンク）は、ボードが自分で描く（js/rows.js の openLink。2026-12-30 から、手元のボードにも出す）

// 「写し」と、いつの時点かを出す（日本時間）
// 更新の予定を帯に出す：ふだんは間隔、夜中の休みの間は「休み・次はいつ」、休みでもないのに古いときは「止まっているかもしれない」
// （休みを忘れて、不具合と勘違いしないように）
const roSched = (st, nowMs = Date.now()) => {
  const el = $("snap-sched"), every = st.snapshot_every, [q0, q1] = st.snapshot_quiet || [];
  const live = st.snapshot_live;  // Cloudflare に置いた形：PC が、変わったときに送る
  if (!el || !every) return;
  const local = new Date(nowMs + (st.tz_offset || 0) * 1000), h = local.getUTCHours();
  const age = Math.floor((nowMs / 1000 - st.now) / 60);
  const quiet = q0 != null && h >= q0 && h <= q1;
  const waking = q0 != null && h === (q1 + 1) % 24 && local.getUTCMinutes() < 30;  // 休み明けの最初の回を待っている
  const stale = !quiet && !waking && age > every + Math.max(20, every * 0.75);
  const span = (m) => (m >= 120 ? tr`${Math.floor(m / 60)} 時間` : tr`${m} 分`);
  el.textContent = quiet ? tr` 夜中の ${q0}〜${q1} 時は、更新を休んでいます（次は ${(q1 + 1) % 24} 時すぎ）。`
    : stale ? tr` 最後の更新から ${span(age)}たっています。${live ? tr("PC かボードが止まっているかもしれません。") : tr("PC かアプリが止まっているかもしれません。")}`
    : live ? tr(" PC のボードが変わると、数分でここに届きます。")
    : tr` ${every === 60 ? tr("1 時間") : tr`${every} 分`}ごとに更新します${q0 != null ? tr`（夜中の ${q0}〜${q1} 時は休み）` : ""}。`;
  el.classList.toggle("stale", stale);
  el.classList.toggle("quiet", quiet);
};
let roState = null;
window.snapshotReady = (st) => {  // 新しい状態が届くたびに呼ばれる（Cloudflare に置いた形では、何度も）
  roState = st;
  const d = new Date((st.now + (st.tz_offset || 0)) * 1000);
  const at = tr`${d.getUTCMonth() + 1}月${d.getUTCDate()}日 ${d.getUTCHours()}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
  $("conn").className = "conn";
  $("conn").textContent = tr("写し");
  $("snap-at").textContent = at;
  if (!$("snap-sched")) {
    for (const id of ["snap-extra", "snap-sched"]) {
      const sp = document.createElement("span");
      sp.id = id;
      $("snap-note").append(sp);
    }
    setInterval(() => roSched(roState), 60000);  // 開いたままでも、休みや古さが分かるように
  }
  $("snap-extra").textContent = (st.snapshot_no_hints ? tr(" 応答の文は載せていません。") : "")
    + (st.snapshot_masked ? tr` 内容に配慮して、${st.snapshot_masked} 件のセッションは、文を伏せています。` : "");
  roSched(st);
};
