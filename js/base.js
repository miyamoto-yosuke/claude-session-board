// 状態と小道具：検索に合った語の印、Markdown の表示、一覧の差し替え（patchList）、案件、検索
let state = null;
let prevKind = null;
let addOpen = null;  // 「＋ 次にやること」を押して入力欄を開いているカード

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const base = (p) => (p || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop();
// 検索に合った語の印：元の文の位置ごとに「合った」を付ける（全角・半角などは1字ずつ正規化して比べる）
function qMarks(s) {
  if (!query.length || !s) return null;
  let n = "";
  const map = [];  // 正規化した文の位置 → 元の文の位置
  for (let i = 0; i < s.length; ) {
    const w = s.codePointAt(i) > 0xffff ? 2 : 1;
    const c = s.slice(i, i + w).normalize("NFKC").toLowerCase();
    n += c;
    for (let k = 0; k < c.length; k++) map.push(i);
    i += w;
  }
  const mark = new Uint8Array(s.length);
  let any = false;
  for (const q of query) {
    for (let p = n.indexOf(q); p >= 0; p = n.indexOf(q, p + 1)) {
      for (let j = p; j < p + q.length; j++) { const o = map[j]; mark[o] = 1; if (s.codePointAt(o) > 0xffff) mark[o + 1] = 1; }
      any = true;
    }
  }
  return any ? mark : null;
}
function hlSlice(s, mark, a = 0, b = s.length) {
  if (!mark) return esc(s.slice(a, b));
  let out = "";
  for (let i = a; i < b; ) {
    const m = mark[i];
    let j = i;
    while (j < b && mark[j] === m) j++;
    const t = esc(s.slice(i, j));
    out += m ? `<mark class="qm">${t}</mark>` : t;
    i = j;
  }
  return out;
}
// esc の代わりに使う：検索中は、合った語を印で囲む（属性の中には使わない）
const hl = (x) => { const s = String(x ?? ""); return hlSlice(s, qMarks(s)); };

// 応答の文の Markdown を、読みやすい形にする（見出し・太字・箇条書き・コード・リンク・区切り線だけ。表などはそのまま）。
// 文字はすべて hl（esc ＋ 検索の印）を通す。記号をまたぐ検索の語には印が付かない
function mdInline(line) {
  const re = /\*\*([^*\n]+)\*\*|`([^`\n]+)`|\[([^\]\n]+)\]\(([^)\s]+)\)/g;
  let out = "", i = 0;
  for (let m; (m = re.exec(line)); ) {
    out += hl(line.slice(i, m.index));
    out += m[1] != null ? `<b>${hl(m[1])}</b>` : m[2] != null ? `<code>${hl(m[2])}</code>` : `<span class="mlink" title="${esc(m[4])}">${hl(m[3])}</span>`;
    i = re.lastIndex;
  }
  return out + hl(line.slice(i));
}
function mdHtml(text) {
  let code = false;
  const out = [];
  for (const line of String(text || "").split("\n")) {
    let m;
    if (/^\s*```/.test(line)) code = !code;                         // 囲みの行そのものは出さない
    else if (code) out.push(`<span class="mcode">${hl(line)}</span>`);
    else if ((m = line.match(/^\s{0,3}#{1,6}\s+(.*)$/))) out.push(`<b class="mh">${mdInline(m[1])}</b>`);
    else if (/^\s*([-*_])\1{2,}\s*$/.test(line)) out.push('<span class="mhr"></span>');
    else if (/^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(line) && line.includes("|")) continue;  // 表の区切りの行
    else if ((m = line.match(/^(\s*)[-*]\s+(.*)$/))) out.push(`${m[1]}${BULLET}${mdInline(m[2])}`);
    else out.push(mdInline(line));
  }
  return out.join("\n");
}
// 1行に出すとき用：記号だけを外す
const mdPlain = (line) => String(line || "").replace(/^\s{0,3}#{1,6}\s+/, "").replace(/^\s*[-*]\s+/, "").replace(/\*\*([^*]+)\*\*/g, "$1")
  .replace(/`([^`]+)`/g, "$1").replace(/\[([^\]]+)\]\([^)\s]+\)/g, "$1");

function fmtDur(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return tr`${s}秒`;
  const m = Math.floor(s / 60);
  if (m < 60) return tr`${m}分`;
  const h = Math.floor(m / 60);
  // 10時間を超えたら分は省く（カードの上の行に収めるため）
  if (h < 24) return tr`${h}時間${h < 10 && m % 60 ? (m % 60) + tr("分") : ""}`;
  return tr`${Math.floor(h / 24)}日`;
}

// どの区画に出すかは、サーバーが決めて付けてくる（placing.py。ボード・パネル・通知で同じ判定）
function placed(s) {
  return s.kind ? { kind: s.kind, label: s.label, lane: s.lane, stalled: !!s.stalled } : null;
}
// 見出しの件数やタブなど小さな部分：中身が同じなら書き換えない（押している最中のボタンが作り直されて、クリックが落ちないように）
Object.defineProperty(Element.prototype, "stableHTML", { set(v) { if (this._html !== v) { this.innerHTML = v; this._html = v; } } });

// 一覧（カード・行・タスク）を、変わったものだけ差し替えて描く。
// 以前は変化のたびに全部を作り直していたので、マウスを乗せて出した操作や選んだ文字、欄の中のスクロール位置が消えていた。
// items = [{ key, html }]（html は要素1つ）。同じ key で中身が同じ要素はそのまま残し、並びだけ合わせる。
// 経過時間の文字（「待ち 5分」）は10秒ごとに別に書き換えるので、中身の比較からは外す
const sigOf = (html) => html.replace(/<span class="time[^>]*>[^<]*/g, '<span class="time">').replace(/\s+/g, " ");
function patchList(el, items, emptyHtml) {
  if (!items.length) {
    if (el.dataset.empty !== "1" || el._emptyHtml !== emptyHtml) { el.innerHTML = emptyHtml; el.dataset.empty = "1"; el._emptyHtml = emptyHtml; }
    return;
  }
  if (el.dataset.empty === "1") { el.innerHTML = ""; el.dataset.empty = ""; }
  const old = new Map();
  for (const ch of [...el.children]) { if (ch.dataset.pk) old.set(ch.dataset.pk, ch); else ch.remove(); }
  let prev = null;
  for (const it of items) {
    const sig = sigOf(it.html);
    let node = old.get(it.key);
    if (!node || node._sig !== sig) {
      const t = document.createElement("template");
      t.innerHTML = it.html.trim();
      const fresh = t.content.firstElementChild;
      fresh.dataset.pk = it.key;
      fresh._sig = sig;
      if (node) node.replaceWith(fresh);
      node = fresh;
    }
    old.delete(it.key);
    const want = prev ? prev.nextSibling : el.firstChild;
    if (node !== want) el.insertBefore(node, want);
    prev = node;
  }
  for (const n of old.values()) n.remove();
}

// 応答の文は、頭だけが配信される（配信の約半分がこの全文だったため。2026-12-24 から、どのセッションも）。
// 行を開いたときに全文を取りに行き、覚えておく（配信が来ても、頭が同じ間は全文を出す）
const fullHints = new Map();  // session_id → { head, full }
const hintLoading = new Map();  // session_id → 取りに行っている文の頭
function hintText(s) {
  const f = fullHints.get(s.session_id);
  return s.hint_more && f && f.head === s.hint ? f.full : s.hint;
}
function loadHint(sid) {
  const s = state && state.sessions.find((x) => x.session_id === sid);
  if (!s || !s.hint_more) return;
  const f = fullHints.get(sid), head = s.hint;
  if ((f && f.head === head) || hintLoading.get(sid) === head) return;
  hintLoading.set(sid, head);  // 取りに行っている間・取れなかったあとは、同じ文を重ねて取りに行かない
  fetch(`/api/sessions/${encodeURIComponent(sid)}/hint`).then((r) => r.json()).then((j) => {
    if (j.hint) { fullHints.set(sid, { head, full: j.hint }); hintLoading.delete(sid); render(); }
  }).catch(() => { hintLoading.delete(sid); });
}
function openRow(sid) { if (paneMQ.matches) return pickRow(sid); openRows.add(sid); loadHint(sid); render(); }

// ---- 案件（同じ仕事のセッション）。名前はサーバーが決める（placing.case_of：セッション名から記号と「(fork」以降を除いたもの） ----
let caseFilter = null;        // この案件だけを表示している（null＝すべて）
let caseN = new Map();        // 案件 → ボードに出ているセッションの数（区画をまたいで数える）
const caseOf = (s) => s.case || s.project || "";
// セッション名の色：案件（なければ名前）から 8 色のどれかを決まって選ぶ。同じ案件のセッションは同じ色になる
function pcAttr(s) {
  if (!s) return "";
  const k = caseOf(s) || s.title || base(s.cwd) || s.session_id || "";
  let h = 0;
  for (const ch of k) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  return ` style="--pc:var(--p${h % 8})"`;
}
function caseChip(s) {
  const k = caseOf(s), n = caseN.get(k) || 0;
  if (caseFilter || n < 2) return "";
  return `<button class="casechip" data-act="case" data-case="${esc(k)}" title="${tr`同じ案件「${esc(k)}」のセッションが ${n} 件あります。押すと、この案件だけを表示します`}">${tr`案件 ${n}`}</button>`;
}
const storedOpen = (id) => { try { return localStorage.getItem("open:" + id) === "1"; } catch (e) { return false; } };
// 「3日より前」：案件・★・検索で絞り込んでいる間は開く（隠れたままだと、探しているものがあることに気づけない）。戻したら、もとの開け閉めに
function openOlder() { $("older-wrap").open = caseFilter || pastView === "star" || query.length ? true : storedOpen("older-wrap"); }
// ---- 検索：空白で区切った語を、すべて含むものだけを出す。全角・半角と大文字・小文字は区別しない ----
let query = [];               // 検索の語（正規化済み）。空＝検索していない
let qSessN = 0, qTaskN = 0;   // 検索に合ったセッション・タスクの数（検索欄の横に出す）
const norm = (x) => String(x || "").normalize("NFKC").toLowerCase();
const hits = (text) => query.every((w) => text.includes(w));
function sessHit(s, ts) {
  if (!query.length) return true;
  return hits(norm([s.title, s.topic, s.cwd, s.project, s.case, s.ask, (s.asks || []).join(" "), s.hint, s.detail, s.prompt,
    ...(ts || []).map((t) => t.text)].join("\n")));
}
const taskHit = (t, sessText) => !query.length || hits(norm(t.text + "\n" + (sessText || "")));
let qTimer = 0;
function setQuery(v) {
  query = norm(v).split(/\s+/).filter(Boolean);
  $("q").classList.toggle("on", query.length > 0);
  if (query.length && boardView !== "sessions") setView("sessions");  // 探した結果は、セッションのタブに出る
  openOlder();
  render();
}
function setCase(k) {
  caseFilter = k || null;
  if (caseFilter && boardView !== "sessions") setView("sessions");  // 絞った結果は、セッションのタブに出る
  // 絞っている間は、3日より前も開いて案件の全体を見せる。戻したら、もとの開け閉めに戻す
  openOlder();
  render();
  if (caseFilter) scrollTo({ top: 0, behavior: "smooth" });
}

