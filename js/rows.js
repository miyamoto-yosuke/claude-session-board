// 行とカードの HTML：3列のときの行の選択、時刻の書き方、タスクの操作アイコン、Fable の残り、セッションの行（rowHtml）とカード（cardHtml）
// ---- 3列（1800px 以上。1600px では一覧が狭く、名前と要約が読めなかった）：行を押すと、開く代わりに真ん中の列へ中身を出す。一覧の行は動かない ----
const paneMQ = matchMedia("(min-width: 1800px)");
const pick = { sessions: null, auto: null };  // 選んでいる行（セッションのID・自動タスクのID）。null＝まだ選んでいない（いちばん上を出す）
paneMQ.addEventListener("change", () => render());
// 画面に出ている行か。閉じた折りたたみ（3日より前 など）の中は、offsetParent では見分けられないので別に見る
const onScreen = (r) => r.offsetParent !== null && !r.closest("details:not([open])");
const paneRows = () => [...document.querySelectorAll("#board .row")].filter(onScreen);
const rowKey = (r) => r.dataset.sess || r.dataset.id;
function pickRow(key, focus) {
  pick[boardView] = key;
  if (boardView === "sessions") loadHint(key);
  render();
  $("detail").scrollTop = 0;
  const row = focus && paneRows().find((r) => rowKey(r) === key);
  if (row) { row.focus({ preventScroll: true }); row.scrollIntoView({ block: "nearest" }); }
}
// 上下の行へ。選んでいる行が一覧から消えたら、いちばん上から
function pickStep(d) {
  const rows = paneRows(), i = rows.findIndex((r) => r.classList.contains("sel"));
  const to = rows[i < 0 ? 0 : Math.max(0, Math.min(rows.length - 1, i + d))];
  if (to) pickRow(rowKey(to), true);
}
// 済みにする行を選んでいたら、次の行（無ければ前の行）へ移る
function pickAfter(sid) {
  if (!paneMQ.matches || pick.sessions !== sid) return;
  const row = paneRows().find((r) => rowKey(r) === sid);
  const list = row ? [...row.parentElement.children].filter((r) => r.classList.contains("row")) : [];
  const i = list.indexOf(row), to = list.slice(i + 1).find((r) => !r.classList.contains("done")) || list[i + 1] || list[i - 1];
  pick.sessions = to ? rowKey(to) : null;
  if (to) { loadHint(pick.sessions); to.scrollIntoView({ block: "nearest" }); }  // 見えているときは動かない
}
function renderDetail(now, tasksBy) {
  if (!paneMQ.matches || boardView === "tidy") return;
  const rows = paneRows(), auto = boardView === "auto";
  const find = (k) => auto ? (state.autotasks || []).find((a) => a.id === k) : state.sessions.find((s) => s.session_id === k && placed(s));
  let key = pick[boardView];
  // 選んだものは、区画が変わっても出し続ける（読んでいる途中で入れ替わらないように）。ボードから消えたら、いちばん上へ
  if (key && !find(key)) key = pick[boardView] = null;
  if (!key && rows.length) key = rowKey((!auto && rows.find((x) => x.closest("#g-recent, #g-time"))) || rows[0]);
  const x = key && find(key);
  patchList($("detail"), x ? [{ key, html: auto ? autoCardHtml(x, now) : cardHtml(x, placed(x), tasksBy[key] || [], now) }] : [],
    `<div class="empty">${tr`一覧の行を押すと、ここに中身が出ます。`}</div>`);
  document.querySelectorAll("#board .row").forEach((r) => {
    const on = rowKey(r) === key;
    r.classList.toggle("sel", on);
    if (on) r.setAttribute("aria-current", "true"); else r.removeAttribute("aria-current");
  });
}

const openRows = new Set();   // 1行の表示を開いて、カードにしているセッション
const openHints = new Set();  // 応答の全文を開いているカード（描き直しても閉じない）

// 「今日 14:35」「昨日 22:10」「11/26 09:12」
function fmtAt(t, now) {
  const d = new Date(t * 1000), n = new Date(now);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const dayDiff = Math.round((new Date(n.getFullYear(), n.getMonth(), n.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400000);
  if (dayDiff === 0) return tr`今日 ${hm}`;
  if (dayDiff === 1) return tr`昨日 ${hm}`;
  return `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
}

// 一覧の並びに使う時刻：最後の応答が終わったとき。要約がまだ無いものは、終了で進んだ時刻ではなく、最後の指示の時刻
const lastAt = (s) => s.asked_at || (s.state === "ended" && s.prompt_at) || s.updated_at || 0;
const clock = (t) => { const d = new Date(t * 1000); return `${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`; };
// 行の端に出す目印（参考）。応答の中身から自動で付けたもので、置き場所や並びには使わない（当てにしすぎないため）
const MARK = { question: tr("質問"), request: tr("お願い"), review: tr("確認"), report: tr("報告") };
const markOf = (s) => (s.acked ? tr("済み") : MARK[s.ask_kind] || "");
let freshEdge = Infinity;  // 「1時間以内」にいるもののうち、いちばん古い応答の時刻（1時間を過ぎたら下へ移す）
// これまでの応答の絞り込み："open"＝未済だけ（既定）、""＝すべて、"star"＝★だけ。選んだものは覚えておく
let pastView = "open";
try { const v = localStorage.getItem("pastview"); if (v === "" || v === "star") pastView = v; } catch (e) {}
// 「未済だけ」のとき：済みにした直後の行は、元に戻せる間（UNDO_MS）だけ薄くして残し、そのあと一覧から消す
// （すぐ消すと下の行が上がってきて、続けて押したときに別の行を押してしまう）。session_id → タイマー
const leaving = new Map();
let bulk = {};  // まとめて済みのボタン → 対象のセッション（描くたびに作り直す）
function dayName(t, now) {
  const d = new Date(t * 1000), n = new Date(now);
  const diff = Math.round((new Date(n.getFullYear(), n.getMonth(), n.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400000);
  return (diff === 0 ? tr("今日 ") : diff === 1 ? tr("昨日 ") : "") + tr`${d.getMonth() + 1}/${d.getDate()}（${wday(d)}）`;
}
const inTimeline = (c) => c.kind !== "running" && c.kind !== "attention";

// 実行中のうち、しばらく動きのないもの（長いコマンドの途中・長い文を書いている途中など）。10分たつと、サーバーが「応答なし?」にする
const QUIET = 120;
const isQuiet = (s, c, now) => c.kind === "running" && s.state === "running" && !s.inferred && now / 1000 - (s.updated_at || 0) > QUIET;
let quietKey = "";  // 描いたときに「動きなし」だったセッション（変わったら描き直す）
const quietNow = (now) => state.sessions.filter((s) => { const c = placed(s); return c && isQuiet(s, c, now); }).map((s) => s.session_id).join(" ");
function timeText(s, c, now) {
  const at = (t) => fmtAt(t, now);
  const since = (t) => fmtDur(now - t * 1000);
  const u = inTimeline(c) ? lastAt(s) : s.updated_at;
  if (c.kind === "running" && s.state === "background") return tr`${at(u)} 応答・裏で ${since(u)}`;
  if (c.kind === "running" && s.prompt_at) return tr`${at(s.prompt_at)} 開始・実行 ${since(s.prompt_at)}${isQuiet(s, c, now) ? tr`・動きなし ${since(s.updated_at)}` : ""}`;
  if (c.kind === "running") return tr`${at(u)} 更新`;
  if (c.kind === "attention" && s.state !== "stopped") return c.stalled ? tr`${at(u)} から更新なし（${since(u)}）` : tr`${at(u)} から待機（${since(u)}）`;
  return tr`${at(u)}（${since(u)}前）`;
}

// 3列のときの「いま動いている」：時刻は短く「実行 5分」だけ（日時は真ん中の列と、マウスを乗せたときに出る）
function timeShort(s, c, now) {
  const since = fmtDur(now - (c.kind === "running" && s.prompt_at ? s.prompt_at : s.updated_at) * 1000);
  return c.kind === "running" ? tr`実行 ${since}` : tr`待ち ${since}`;
}

// ---- タスクの操作アイコン（マウスを乗せると出る。どれもワンクリック） ----
const ICON = {
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  later: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',   // → あとでに回す（タブの並び 今やる｜あとで と同じ向き）
  now: '<path d="M19 12H5"/><path d="m11 6-6 6 6 6"/>',     // ← 今やるに戻す
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4V4h11v1"/>',
  del: '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v5M14 11v5"/>',
};
const icon = (name) => `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[name]}</svg>`;

// 編集中の行：scope は 'w'（タスク欄）か 'c'（カード）。同じタスクが両方に出るため分ける
const editKey = (scope, t) => `${scope}:${t.id}`;

function toolButtons(t, scope) {
  return `
      <button class="ti" data-act="tedit" data-scope="${scope}" data-id="${t.id}" title="${tr`編集`}">${icon("edit")}</button>
      ${isFable(t) ? `<button class="ti" data-act="tcopy" data-id="${t.id}" title="${tr`文をコピー（Fable のセッションに貼る）`}">${icon("copy")}</button>
      <button class="ti" data-act="tmodel" data-id="${t.id}" data-v="" title="${tr`Fable 待ちから外す（元のタブに戻す）`}">${icon("now")}</button>` : `<button class="ti word" data-act="tmodel" data-id="${t.id}" data-v="fable" title="${tr`Fable 待ちに回す（使えるようになったら知らせます）`}">Fable</button>`}
      ${t.session_id || isFable(t) ? "" : `<button class="ti" data-act="tlater" data-id="${t.id}" data-v="${t.later ? 0 : 1}" title="${t.later ? tr("今やるに戻す") : tr("あとでに回す")}">${icon(t.later ? "now" : "later")}</button>`}
      ${t.spare || isFable(t) ? "" : `<button class="ti" data-act="tspare" data-id="${t.id}" data-v="1" title="${tr`⚡ 余力でやる（使い残しそうなときに送る）`}">⚡</button>`}
      <button class="ti danger" data-act="del" data-id="${t.id}" title="${tr`削除（8秒間は元に戻せます）`}">${icon("del")}</button>`;
}
// Fable 待ち：Fable が使えるようになったら取り掛かるタスク（model = "fable"）。専用のタブにまとめ、ほかのタブには出さない
const isFable = (t) => t.model === "fable";
const fableReady = () => !!(state && state.fable && state.fable.state === "ready");
function fableMark(t) {
  if (!isFable(t) || t.done) return "";
  return `<span class="fable-mark${fableReady() ? " ready" : ""}" title="${fableReady() ? tr("Fable が使えます") : tr("Fable が使えるようになるのを待っています")}">Fable</span>`;
}
// 残量の行：「使えるか」を先に、使えないときは戻る日時を出す
function fableMeter(now) {
  const f = state.fable;
  if (!f) return `<span>${tr`Fable の残量をまだ読めていません（パネルが開いていると1分ごとに読みます）`}</span>`;
  const what = f.limited_by === "all" ? tr("全モデル共通の枠") : "Fable";
  const head = f.state === "ready" ? tr`Fable を使えます・残り${f.remaining}%` : f.state === "low" ? tr`${f.limited_by === "all" ? tr("全モデル") : "Fable"} 残り${f.remaining}%` : tr`${what}は使い切りました`;
  let back = "";
  if (f.state !== "ready" && f.resets_at) {
    const d = new Date(f.resets_at * 1000);
    back = `<span>${tr`${d.getMonth() + 1}/${d.getDate()}（${wday(d)}）${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")} に戻る`}</span>`;
  }
  return `<span>${head}</span><span class="bar"><i style="width:${f.remaining}%"></i></span>${back}`;
}

// ⚡ の付いたタスク：⚡（押すと外す）と、セッションへ送る ▶（確認してから）・送った結果
function spareHtml(t) {
  if (!t.spare || t.done) return "";
  const s = (state.sessions || []).find((x) => x.session_id === t.session_id);
  const canSend = !!(s && s.can_send);
  const st = t.send_state;
  let tail = "";
  if (st === "requested" || st === "sending") tail = `<span class="state">${tr`送信中…`}</span>`;
  else if (st === "sent") tail = `<span class="state ok">${tr`送信済み`}</span>`;
  else if (canSend && tw.confirm === t.id)
    tail = `<button class="confirm go" data-act="tsendyes" data-id="${t.id}">${tr`送る`}</button><button class="confirm" data-act="tsendno">${tr`やめる`}</button>`;
  else if (canSend)
    tail = `<button class="send${st === "error" ? " retry" : ""}" data-act="tsend" data-id="${t.id}" title="${st === "error" ? esc(tr("送れませんでした：") + (t.send_error || "")) : tr("このセッションに指示として送る")}">${st === "error" ? tr("▶ 再送") : tr("▶ 送る")}</button>`;
  else if (t.session_id)
    tail = `<span class="state" title="${tr`そのセッションを一度開くと送れるようになります`}">${tr`送り先未確認`}</span>`;
  return `<span class="spare"><button class="bolt" data-act="tspare" data-id="${t.id}" data-v="0" title="${tr`⚡ を外す`}">⚡</button>${tail}</span>`;
}

function starButtons(t) {
  const lv = t.important || 0;
  return `<span class="tstars${lv ? " set" : ""}">${[1, 2, 3].map((n) =>
    `<button class="tstar${n <= lv ? " on" : ""}" data-act="tstar" data-id="${t.id}" data-n="${n}" data-cur="${lv}" title="${tr`重要度 ${n}`}">${n <= lv ? "★" : "☆"}</button>`).join("")}</span>`;
}
// カードの中のタスク：行にマウスを乗せると、操作アイコンと星が出る
function taskTools(t, scope) {
  if (t.done) return `<button class="link" data-act="tundo" data-id="${t.id}">${tr`元に戻す`}</button>`;
  return `<span class="ttools">${toolButtons(t, scope)}</span>${starButtons(t)}`;
}

function taskText(t, scope, cls) {
  return tw.edit === editKey(scope, t)
    ? `<textarea class="tw-edit" rows="1" data-key="edit:${scope}:${t.id}" data-edit="${t.id}">${esc(t.text)}</textarea>`
    : cls === "ctext" && tw.openCard === t.id
      ? `<span class="${cls} open" data-act="topen" data-scope="${scope}" data-id="${t.id}">${esc(t.text)}</span>`
      : `<span class="${cls}" data-act="topen" data-scope="${scope}" data-id="${t.id}" title="${esc(t.text)}">${leadHtml(t.text.split("\n")[0])}${t.text.includes("\n") ? `<span class="more">${tr`…（${t.text.split("\n").length}行）`}</span>` : ""}</span>`;
}

// タスクの1行目：先頭の日付と、「：」までの見出し（短いときだけ）を太くして、拾い読みしやすくする
function leadHtml(line) {
  const m = line.match(/^(\d{1,2}\/\d{1,2}(?:[（(][^）)]{1,3}[）)])?\s*)?(.*)$/s);
  const date = m[1] || "", rest = m[2];
  const c = rest.search(/[：:]/);
  const head = c > 0 && c <= 32 ? rest.slice(0, c + 1) : "";
  const mk = qMarks(line), d = date.length, h = d + head.length;
  return (date ? `<b class="tlead">${hlSlice(line, mk, 0, d)}</b>` : "") + (head ? `<b class="tlead">${hlSlice(line, mk, d, h)}</b>` : "") + hlSlice(line, mk, h);
}
// 重要度と期日で、行全体の太さを決める（★ と 今日・過ぎた は太く、ほかは普通）
function weightCls(t, now) {
  if (t.done) return "";
  const lv = t.important || 0, day = dayHtml(t, now);
  return (lv >= 3 ? " w3" : lv ? " w2" : "") + (/day (today|over)/.test(day) ? " due" : "");
}
// 日付つきタスクの印。日付はサーバーが文の先頭から読む（db.task_day）
function dayHtml(t, now) {
  if (!t.day || t.done) return "";
  const d = new Date(now), iso = (x) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  const today = iso(d), tomorrow = iso(new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1));
  if (t.day === today) return `<span class="day today" title="${tr`今日のタスク（文の先頭の日付）`}">${tr`今日`}</span>`;
  if (t.day === tomorrow) return `<span class="day" title="${tr`明日のタスク（文の先頭の日付）`}">${tr`明日`}</span>`;
  if (t.day < today) return `<span class="day over" title="${tr`日付を過ぎています（${esc(t.day)}）`}">${tr`過ぎた`}</span>`;
  return "";
}

// カードの中のタスク
function taskItems(tasks) {
  return tasks.map((t) => `
    <li draggable="${tw.edit === editKey("c", t) ? "false" : "true"}" data-task="${t.id}" class="${t.done ? "done" : ""}${weightCls(t, Date.now())}">
      <input type="checkbox" data-act="toggle" data-id="${t.id}" ${t.done ? "checked" : ""}>
      ${taskText(t, "c", "ctext")}
      ${dayHtml(t, Date.now())}${fableMark(t)}
      ${spareHtml(t)}
      ${taskTools(t, "c")}
    </li>`).join("");
}

// 星（重要度 1〜3）。n 番目を押すと星 n、今と同じ星を押すと外す
function starsHtml(s) {
  const cur = s.stars || 0;
  return `<span class="stars">${[1, 2, 3].map((n) =>
    `<button class="star${n <= cur ? " on" : ""}" data-act="star" data-sid="${esc(s.session_id)}" data-n="${n}" data-cur="${cur}" title="${tr`重要度 ${n}${n === cur ? tr("（もう一度押すと外す）") : ""}`}">${n <= cur ? "★" : "☆"}</button>`).join("")}</span>`;
}

// スマホ（Remote Control）から使えるかの印（placing.phone が決める。s.phone が無いものには出さない）
// カードには 3 つとも出す。行には、使えないものだけ出す（ほとんどが「使える」なので、行に全部出すと景色になる）
const PHONE = {
  on: [tr("スマホ可"), tr("スマホから開けます（動いていて、Remote Control が入っています）")],
  sleep: [tr("停止中"), tr("PC で止まっています。指示を送ると起きて、スマホからも開けるようになります")],
  off: [tr("スマホ未接続"), tr("Remote Control が入っていません。スマホからは開けません。メモリが足りないとき、アプリに止められやすいセッションです")],
};
function phoneChip(s, row) {
  const p = PHONE[s.phone];
  // 自動タスクが始めたセッションは、終わると止まるのがふつうなので「停止中」を出さない（写しの「読む」で分かる）
  if (!p || (row && s.phone === "on") || (s.task_run && s.phone === "sleep")) return "";
  return `<span class="ph ph-${s.phone}" title="${esc(p[1])}">${row && s.phone === "off" ? tr("未接続") : p[0]}</span>`;
}

// 「開く」：そのセッションの Remote Control のページ（claude.ai）を、ブラウザーの別のタブで開く。
// アプリの画面をそのセッションに切り替えるものではない（アプリに、その入口が無い）。スマホでは、Claude のアプリで開く。
// 番地は、アプリが Remote Control につないだことのあるセッションだけにある（無いものには出さない）。
// PC で止まっている・Remote Control が入っていないセッションは、開いても読むだけになる（入力欄が出ない）ので「読む」と出す
// 手元のボードでは、アプリのリンク（claude://…。サーバーの app_open）があればそれを使う：押すと、Claude のアプリがそのセッションに切り替わる。
// 押したときは、リンクへ進まずにサーバーへ頼む（js/actions.js の appOpen。アプリの中のブラウザー欄では、claude:// のリンクが無視されるため）。
// 写しには配らない（その PC のアプリの中だけで通じる番号なので）。写しと、アプリが知らないセッションは、claude.ai のページ
const WEB_LINK = /^https:\/\/claude\.ai\/code\/session_[A-Za-z0-9]+$/;
const APP_LINK = /^claude:\/\/claude\.ai\/[a-z]+\/local_[0-9a-f-]{36}$/;
function openLink(s) {
  if (APP_LINK.test(s.app_link || "")) return `<a class="snap-open" data-appsid="${esc(s.session_id)}" href="${esc(s.app_link)}" title="${tr("このセッションを Claude のアプリで開く")}">${tr("開く")}</a>`;
  if (!WEB_LINK.test(s.web_link || "")) return "";
  const asleep = s.phone === "sleep" || s.phone === "off";
  const tip = asleep ? tr("claude.ai で読めます（PC で止まっているので、指示は送れません）") : tr("このセッションを claude.ai（Remote Control）で開く");
  return `<a class="snap-open${asleep ? " asleep" : ""}" href="${esc(s.web_link)}" target="_blank" rel="noopener" title="${tip}">${asleep ? tr("読む") : tr("開く")}</a>`;
}
function cardHtml(s, c, tasks, now) {
  const open = tasks.some((t) => !t.done);
  const sid = esc(s.session_id);
  const title = s.title || base(s.cwd) || s.session_id.slice(0, 8);
  // 応答の文（ヒント）：完了したものに出す。頭の3行だけ出し、押すと全文
  const showHint = !!s.hint && c.lane !== "claude" && c.kind !== "attention";
  // 1行要約（summarize.py）があるときは、それを主役にして、応答の文は「全文」を押したときだけ出す
  const hasAsk = !!s.ask && showHint;
  const hintOpen = openHints.has(s.session_id);
  const hint = showHint ? `<div class="hint${hasAsk ? " full" : ""}${hintOpen ? " open" : ""}" data-act="hint" data-sid="${sid}" title="${hintOpen ? tr("クリックで閉じる") : tr("クリックで全文")}">${mdHtml(hintText(s))}</div>` : "";
  const ask = hasAsk ? `<p class="askline">${hl(s.ask)}</p>${(s.asks || []).length ? `<ul class="asks">${s.asks.map((a) => `<li>${hl(a)}</li>`).join("")}</ul>` : ""}` : "";
  const past = inTimeline(c), mark = past ? markOf(s) : c.label;
  const detail = s.detail && !showHint ? `<div class="detail" title="${esc(s.detail)}">${esc(s.detail)}</div>` : "";
  return `
  <article class="card k-${past ? "past" : c.kind}" data-drop="${sid}" data-sess="${sid}">
    <div class="row1"><span class="lead">${starsHtml(s)}${mark ? `<span class="badge"${past ? ` title="${tr("応答の中身から自動で付けた目印です（参考）")}"` : ""}>${esc(mark)}</span>` : ""}${phoneChip(s)}</span><span class="time" data-time="${sid}" title="${esc(timeText(s, c, now))}">${timeText(s, c, now)}</span></div>
    ${s.topic ? `<div class="proj"><span class="pname pc"${pcAttr(s)} title="${esc(title)}\n${esc(s.cwd || "")}\n${sid}">${hl(title)}</span>${caseChip(s)}</div>
    <h3 title="${esc(s.topic)}">${hl(s.topic)}</h3>` : `<h3 class="pc"${pcAttr(s)} title="${esc(title)}\n${sid}">${hl(title)}</h3>
    <div class="proj"><span class="pname" title="${esc(s.cwd || "")}">${hl(s.project || tr("フォルダ不明"))}</span>${caseChip(s)}</div>`}
    ${c.kind === "running" && s.prompt ? `<p class="askline now">${tr`指示：${hl(s.prompt)}`}</p>` : ""}${detail}${ask}${hint}
    ${tasks.length ? `<ul class="tasks">${taskItems(tasks)}</ul>` : ""}
    ${addOpen === s.session_id ? `<form class="add" data-sid="${sid}"><textarea rows="1" data-key="add:${sid}" data-addfor="${sid}" placeholder="${tr`次にやることを入力して Enter（Shift+Enter で改行・Esc でやめる）`}"></textarea></form>` : ""}
    <div class="actions">
      ${openLink(s)}${past ? (s.acked ? `<button class="link" data-act="unack" data-sid="${sid}">${tr`済みを取り消す`}</button>`
        : `<button class="primary" data-act="ack" data-sid="${sid}" title="${tr`対応した・見た印を付けて、一覧から片付ける（8秒間は元に戻せます。「すべて」で見られ、次の応答が来ると戻ります）`}">${tr`済み`}</button>`) : ""}
      ${hasAsk ? `<button class="link" data-act="hint" data-sid="${sid}">${hintOpen ? tr("全文を閉じる") : tr("全文")}</button>` : ""}
      ${c.kind !== "ended" && addOpen !== s.session_id ? `<button class="link plus" data-act="addopen" data-sid="${sid}">${tr`＋ 次にやること`}</button>` : ""}
      <span class="spacer"></span>
      ${openRows.has(s.session_id) ? `<button class="link" data-act="rowclose" data-sid="${sid}">${tr`たたむ`}</button>` : ""}
      ${open ? "" : `<button class="link" data-act="hide" data-sid="${sid}" title="${tr`このカードを一覧から外す（次の指示で再表示）`}">${tr`非表示`}</button>`}
    </div>
  </article>`;
}

// 一覧は1行ずつ。行を押すとカードに開く。
// 動いているもの：状態 → 名前 → 作業名 → 指示 → 経過。これまでの応答：時刻 → 名前 → 作業名 → 要約 → 目印（参考）
function rowHtml(s, c, tasks, now) {
  const sid = esc(s.session_id);
  const title = s.title || base(s.cwd) || s.session_id.slice(0, 8);
  const openN = tasks.filter((t) => !t.done).length;
  const running = c.kind === "running", past = inTimeline(c);
  const sum = running ? (s.prompt ? tr("指示：") + s.prompt : s.detail || "") : c.kind === "attention" ? (s.detail || "") : (s.ask || mdPlain((s.hint || s.detail || "").split("\n").find((l) => l.trim() && !/^\s*```/.test(l)) || ""));
  const when = paneMQ.matches ? timeShort(s, c, now) : timeText(s, c, now);
  return `
  <div class="row k-${past ? "past" : c.kind}${past && s.acked ? " done" : ""}${isQuiet(s, c, now) ? " quiet" : ""}"${paneMQ.matches ? ' tabindex="0"' : ""} data-drop="${sid}" data-sess="${sid}" data-act="rowopen" data-sid="${sid}">
    ${running ? '<span class="dot"></span>' : ""}
    ${past ? `<span class="rclock" title="${esc(timeText(s, c, now))}">${clock(lastAt(s))}</span>` : `<span class="badge">${esc(c.label)}</span>`}
    ${starsHtml(s)}
    <span class="rname pc${s.topic ? "" : " only"}"${pcAttr(s)} title="${esc(title)}\n${esc(s.cwd || "")}">${phoneChip(s, true)}${hl(title)}</span>
    ${s.topic ? `<span class="rtopic" title="${esc(s.topic)}">${hl(s.topic)}</span>` : ""}
    ${caseChip(s)}
    <span class="rsum" title="${esc(sum)}${running && s.detail ? "\n" + esc(s.detail) : ""}">${hl(sum)}</span>
    ${openN ? `<span class="rtasks" title="${tr`次にやること ${openN} 件`}">☐ ${openN}</span>` : ""}
    ${past ? `<span class="rmark" title="${tr`応答の中身から自動で付けた目印です（参考）`}">${markOf(s)}</span>`
      : `<span class="time" data-time="${sid}"${paneMQ.matches ? ' data-short="1"' : ""} title="${esc(timeText(s, c, now))}">${when}</span>`}
    <span class="rbtns">${!past ? "" : s.acked ? `<button class="link" data-act="unack" data-sid="${sid}" title="${tr`済みを取り消す`}">${tr`戻す`}</button>`
      : `<button data-act="ack" data-sid="${sid}" title="${tr`対応した・見た印を付けて、一覧から片付ける（8秒間は元に戻せます。「すべて」で見られ、次の応答が来ると戻ります）`}">${tr`済み`}</button>`}${openLink(s)}</span>
  </div>`;
}

