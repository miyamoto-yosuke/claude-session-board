// 全体の描画（render）：届いた状態から、区画・一覧・件数・タブを作り直す
function render() {
  if (!state) return;
  const now = Date.now();
  quietKey = quietNow(now);
  // 開いているカード・選んでいる行の応答の文は、全文を取りに行く（配信は頭だけ。新しい応答が来たときも、ここで取り直す）
  for (const sid of openRows) loadHint(sid);
  if (paneMQ.matches && pick.sessions) loadHint(pick.sessions);
  const tasksBy = {};
  for (const t of liveTasks()) (tasksBy[t.session_id || ""] ||= []).push(t);
  for (const k in tasksBy) tasksBy[k].sort((a, b) => a.done - b.done || byOrder(a, b));  // カードの中も 星 → 手で決めた順

  const groups = { attention: [], idle: [], running: [], acked: [], leftover: [], parked: [], ended: [] };
  const kinds = {};
  const cases = new Map();  // 案件 → { n, run }
  for (const s of state.sessions) {
    const ts = tasksBy[s.session_id] || [];
    const c = placed(s);
    if (!c || !groups[c.kind]) continue;
    kinds[s.session_id] = { kind: c.kind, label: c.label, title: s.title || base(s.cwd) };
    groups[c.kind].push({ s, c, ts });
    const e = cases.get(caseOf(s)) || { n: 0, run: 0 };
    e.n += 1; if (c.lane === "claude") e.run += 1;
    cases.set(caseOf(s), e);
  }
  caseN = new Map([...cases].map(([k, e]) => [k, e.n]));
  if (caseFilter && !cases.has(caseFilter)) caseFilter = null;  // 絞っていた案件が、ボードから無くなった
  // 入力中の欄を描き直しても消えないように控えておく
  const ae = document.activeElement;
  const keep = ae && ae.dataset && ae.dataset.key ? { key: ae.dataset.key, value: ae.value, pos: ae.selectionStart } : null;
  const drafts = {};
  document.querySelectorAll("[data-key]").forEach((i) => { if (i.value) drafts[i.dataset.key] = i.value; });

  const cards = (list) => list.map((g) => ({ key: g.s.session_id, html: cardHtml(g.s, g.c, g.ts, now) }));
  const rows = (list) => list.map((g) => ({ key: g.s.session_id, html: (openRows.has(g.s.session_id) && !paneMQ.matches ? cardHtml : rowHtml)(g.s, g.c, g.ts, now) }));
  // 1. いま動いている：いちばん注目しているものなので、いちばん上に置く。許可待ち・停止したもの（要対応）は、その先頭。
  // 2. これまでの応答：日付ごとに新しい順。「誰の番か」で区画を分けるのはやめた（2026-12-17）。
  //    自動の見分けは外れることがあり、外れると探す場所まで変わってしまうため。時刻は外れない
  const pass = (g) => (!caseFilter || caseOf(g.s) === caseFilter) && sessHit(g.s, g.ts);
  qSessN = query.length ? Object.values(groups).flat().filter(pass).length : 0;
  const byStars = (a, b) => (b.s.stars || 0) - (a.s.stars || 0);
  const stopped = groups.attention.filter(pass).sort((a, b) => byStars(a, b) || a.s.updated_at - b.s.updated_at);
  const moving = groups.running.filter(pass).sort((a, b) => byStars(a, b) || (a.s.prompt_at || a.s.updated_at) - (b.s.prompt_at || b.s.updated_at));
  patchList($("g-claude"), [...(paneMQ.matches ? rows : cards)(stopped), ...rows(moving)], `<div class="empty">${tr`動いているものはありません。`}</div>`);
  $("n-claude").textContent = (stopped.length + moving.length) || "";
  const allPast = [...groups.idle, ...groups.acked, ...groups.leftover, ...groups.parked, ...groups.ended]
    .filter(pass).sort((a, b) => lastAt(b.s) - lastAt(a.s));
  // 「未済だけ」（既定）：済みにしたものは出さない。済みにした直後のものだけ、元に戻せる間は残す
  const shownPast = (g) => (pastView === "star" ? g.s.stars : pastView === "open" ? !g.s.acked || leaving.has(g.s.session_id) : true);
  const past = allPast.filter(shownPast);
  const nHidden = pastView === "open" ? allPast.length - past.length : 0;
  const midnight = new Date(now); midnight.setHours(0, 0, 0, 0);
  const foldAt = midnight.getTime() / 1000 - 2 * 86400;  // 今日・昨日・おとといは出す。それより前は「3日より前」にたたむ
  bulk = {};
  const open = (list) => list.filter((g) => !g.s.acked).map((g) => g.s.session_id);
  const bulkBtn = (k, sids, text) => { bulk[k] = sids; return sids.length >= 2 ? `<button class="link bulk" data-act="ackmany" data-k="${esc(k)}" title="${tr`未済の ${sids.length} 件を「済み」にします（8秒間、元に戻せます）`}">${text}</button>` : ""; };
  const byDay = (list) => {
    const out = []; let day = "";
    const perDay = {};
    for (const g of list) { const d = dayName(lastAt(g.s), now); (perDay[d] ||= []).push(g); }
    for (const g of list) {
      const d = dayName(lastAt(g.s), now);
      if (d !== day) { day = d; out.push({ key: "day-" + d, html: `<div class="dayhead">${d}<span>${perDay[d].length}</span>${bulkBtn("day-" + d, open(perDay[d]), tr("この日をまとめて済み"))}</div>` }); }
      out.push(...rows([g]));
    }
    return out;
  };
  // 1時間以内の応答は、別の区画に分けて上に出す（時刻だけで分ける。「済み」を押しても動かさない）
  const hourAgo = now / 1000 - 3600;
  const fresh = past.filter((g) => lastAt(g.s) >= hourAgo);
  patchList($("g-recent"), rows(fresh), "");
  $("n-recent").textContent = fresh.length || "";
  $("recent-lane").hidden = !fresh.length;
  freshEdge = fresh.length ? Math.min(...fresh.map((g) => lastAt(g.s))) : Infinity;
  const recent = past.filter((g) => lastAt(g.s) >= foldAt && lastAt(g.s) < hourAgo), older = past.filter((g) => lastAt(g.s) < foldAt);
  const hiddenNote = nHidden ? [{ key: "acked-note", html: `<div class="ackednote">${tr`済みにした ${nHidden} 件は出していません。`}<button class="link" data-act="pastview" data-v="">${tr`すべて表示`}</button></div>` }] : [];
  const emptyPast = query.length ? tr`検索に合う応答は、ここにはありません${older.length ? tr`（3日より前に ${older.length} 件）` : ""}。`
    : pastView === "open" && allPast.length ? tr`未済の応答は、この3日間にはありません${older.length ? tr`（3日より前に ${older.length} 件）` : ""}。`
    : fresh.length ? tr("1時間より前の応答は、この3日間にはありません。") : tr("応答はまだありません。");
  patchList($("g-time"), [...byDay(recent), ...(recent.length ? hiddenNote : [])], `<div class="empty">${emptyPast}</div>${recent.length ? "" : hiddenNote.map((x) => x.html).join("")}`);
  const olderOpen = open(older);
  patchList($("g-older"), [...(olderOpen.length >= 2 ? [{ key: "older-bulk", html: `<div class="bulkbar">${bulkBtn("older", olderOpen, tr`3日より前の未済 ${olderOpen.length} 件をまとめて済み`)}</div>` }] : []), ...byDay(older)], "");
  $("n-time").textContent = recent.length || "";
  const nOpen = older.filter((g) => !g.s.acked).length;
  $("n-older").textContent = older.length ? `${older.length}${nOpen && pastView !== "open" ? tr`・未済 ${nOpen}` : ""}` : "";
  $("older-wrap").style.display = older.length ? "" : "none";
  $("star-seg").stableHTML = [["open", tr("未済だけ"), tr("「済み」を押していないもの（ふだんの表示）")], ["", tr("すべて"), tr("済みにしたものも出す")], ["star", tr("★ だけ"), tr("星を付けたもの")]].map(([v, t, tip]) =>
    `<button class="${pastView === v ? "on" : ""}" data-act="pastview" data-v="${v}" title="${tip}">${t}</button>`).join("");
  // 自動タスク：動かしているもの（要確認 → 返事が必要 → 実行中 → 完了 → 待機中。サーバーが並べる）と、止めてある・終わったもの
  const autos = state.autotasks || [];  // 自動タスクのタブは、案件で絞っていても全部出す
  const isLive = (a) => a.status !== "paused" && a.status !== "finished";
  const autoItems = (list) => list.map((a) => ({ key: "a-" + a.id, html: (openAuto.has(a.id) && !paneMQ.matches ? autoCardHtml : autoRowHtml)(a, now) }));
  const live = autos.filter(isLive), ended = autos.filter((a) => !isLive(a));
  patchList($("g-auto"), autoItems(live), `<div class="empty">${tr`動かしている自動タスクはありません。`}</div>`);
  patchList($("g-autoend"), autoItems(ended), "");
  $("n-auto").textContent = live.length || "";
  $("auto-sum").textContent = Object.keys(AUTO_WORD).map((k) => [AUTO_WORD[k], live.filter((a) => a.status === k).length])
    .filter((x) => x[1]).map((x) => `${x[0]} ${x[1]}`).join(tr("・"));
  $("n-autoend").textContent = ended.length ? ` ${ended.length}` : "";
  $("autoend-wrap").style.display = ended.length ? "" : "none";
  const nAuto = autos.filter((a) => a.status === "attention").length;
  const tabBtn = (v, html) => `<button class="${boardView === v ? "on" : ""}" data-act="view" data-v="${v}">${html}</button>`;
  const toTidy = tidyOpen(), nDue = toTidy.filter((t) => ["over", "soon"].includes(t.triage.reasons[0].kind)).length;
  $("view-tabs").stableHTML = tabBtn("sessions", tr("セッション"))
    + tabBtn("tidy", `${tr`整理`}<span class="n">${toTidy.length}</span>${nDue ? `<span class="alert">${tr`期限 ${nDue}`}</span>` : ""}`)
    + tabBtn("auto", `${tr`自動タスク`}<span class="n">${live.length}</span>${nAuto ? `<span class="alert">${tr`要確認 ${nAuto}`}</span>` : ""}`);
  // 案件の選択欄：動いている案件 → セッションの多い順
  const short = (k) => (k.length > 26 ? k.slice(0, 25) + "…" : k);
  const sel = $("case-sel");
  sel.stableHTML = `<option value="">${tr`案件：すべて（${cases.size}）`}</option>` + [...cases]
    .sort((a, b) => (b[1].run > 0) - (a[1].run > 0) || b[1].n - a[1].n || a[0].localeCompare(b[0], "ja"))
    .map(([k, e]) => `<option value="${esc(k)}">${tr`${esc(short(k))}（${e.run ? tr`実行中 ${e.run}・` : ""}全 ${e.n}）`}</option>`).join("");
  if (sel.value !== (caseFilter || "")) sel.value = caseFilter || "";
  sel.classList.toggle("on", !!caseFilter);
  $("casebar").hidden = !caseFilter;
  $("casebar").stableHTML = caseFilter
    ? `<span>${tr`案件「`}<span class="cname">${esc(caseFilter)}</span>${tr`」のセッションだけを表示しています（${cases.get(caseFilter).n} 件）`}</span><button data-act="caseclear">${tr`すべて表示に戻す`}</button>${bulkBtn("case", open(allPast), tr("この案件をまとめて済み"))}`
    : "";
  renderTidy();
  renderTidyCard();
  renderTasks(now);
  renderDetail(now, tasksBy);
  markCursor();
  $("q-n").textContent = query.length ? tr`セッション ${qSessN}・タスク ${qTaskN}` : "";

  document.querySelectorAll("[data-key]").forEach((i) => {
    if (drafts[i.dataset.key]) i.value = drafts[i.dataset.key];
    if (keep && i.dataset.key === keep.key) { i.value = keep.value; i.focus(); i.setSelectionRange(keep.pos, keep.pos); }
    if (i.tagName === "TEXTAREA") fitHeight(i);
  });

  const nA = groups.attention.length, nR = groups.running.length;
  $("chips").stableHTML = [
    nA && `<button class="chip k-attention" style="background:var(--cb);color:var(--c)" data-act="jump" data-v="claude" title="${tr`許可待ち・停止したものへ移動`}">${tr`要対応 ${nA}`}</button>`,
    `<button class="chip k-running" style="background:var(--cb);color:var(--c)" data-act="jump" data-v="claude" title="${tr`動いているものの一覧へ移動`}">${tr`動いている ${nR}`}</button>`,
    nAuto && `<button class="chip k-attention" style="background:var(--cb);color:var(--c)" data-act="autojump" title="${tr`予定の時刻に動いていない、または止まっている自動タスクがあります（押すと自動タスクのタブへ）`}">${tr`自動タスク 要確認 ${nAuto}`}</button>`,
    (() => {
      const n = state.tasks.filter((t) => isFable(t) && !t.done).length;
      return n && fableReady() ? `<button class="chip chip-bolt good" data-act="tview" data-v="fable" title="${tr`Fable 待ちのタスクを見る`}">${tr`Fable 使えます ${n}`}</button>` : "";
    })(),
    (() => {
      const u = state.usage;
      if (!u) return "";
      const n = state.tasks.filter((t) => t.spare && !t.done && t.send_state !== "sent").length;
      return u.good_time && n
        ? `<button class="chip chip-bolt good" data-act="tview" data-v="spare">${tr`⚡ 投げどき ${n}`}</button>`
        : `<span class="chip" style="color:var(--muted)">${tr`${u.label} 残り${u.remaining}%`}</span>`;
    })(),
  ].filter(Boolean).join("");
  document.title = (state.demo ? tr("【見本】") : state.dev ? tr("【試し用】") : "") + (nA ? `(${nA}) ` : "") + tr("セッションボード");
  document.body.classList.toggle("dev", !!state.dev);
  document.body.classList.toggle("demo", !!state.demo);
  notifyChanges(kinds);
}

