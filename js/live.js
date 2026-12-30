// 受信と起動：/api/stream につなぐ、時刻の表示を進める、折りたたみを覚える
// ---- 受信 ----
function connect() {
  const es = new EventSource("/api/stream");
  es.onopen = () => { $("conn").className = "conn ok"; $("conn").textContent = tr("ライブ"); };
  es.onmessage = (e) => { state = JSON.parse(e.data); render(); };
  // 細かい変化（動いているセッションが次のツールを呼んだ）は、「今の作業」と最終更新だけが届く（server.minor_delta）
  es.addEventListener("minor", (e) => {
    if (!state) return;
    const by = new Map(JSON.parse(e.data).sessions.map((x) => [x.session_id, x]));
    let changed = false;
    for (const s of state.sessions) {
      const x = by.get(s.session_id);
      if (!x || s.state !== "running" || (s.detail === x.detail && s.updated_at === x.updated_at)) continue;
      s.detail = x.detail; s.updated_at = x.updated_at; changed = true;
    }
    if (changed) render();
  });
  es.onerror = () => { $("conn").className = "conn ng"; $("conn").textContent = tr("再接続中…"); };
}
connect();

// 10秒ごとに経過時間を更新する。区画の変わり目（応答なし?・保留など）は、サーバーが配信してくる
setInterval(() => {
  if (!state) return;
  const now = Date.now();
  if (now / 1000 - 3600 > freshEdge) return render();  // 1時間を過ぎた応答を「これまでの応答」へ移す
  if (quietNow(now) !== quietKey) return render();       // 動きが止まった（また動いた）実行中の行の見た目を変える
  for (const s of state.sessions) {
    const c = placed(s);
    if (!c) continue;
    for (const el of document.querySelectorAll(`[data-time="${CSS.escape(s.session_id)}"]`)) {
      el.title = timeText(s, c, now);
      el.textContent = el.dataset.short ? timeShort(s, c, now) : el.title;
    }
  }
}, 10000);

// 「3日より前」などの折りたたみは、開け閉めを覚えておく（ふだんは閉じておく）
for (const id of ["older-wrap", "autoend-wrap"]) {
  const d = $(id);
  d.open = storedOpen(id);
  // 案件で絞っている間の開け閉めは覚えない（絞ると自動で開くため）
  d.addEventListener("toggle", () => { if (caseFilter || pastView === "star" || query.length) return; try { localStorage.setItem("open:" + id, d.open ? "1" : "0"); } catch (e) {} });
}
$("case-sel").addEventListener("change", (e) => setCase(e.target.value));
