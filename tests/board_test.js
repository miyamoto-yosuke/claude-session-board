// 画面（board.html が読み込む js/*.js）のテスト。node で動かす（check.py が呼ぶ。手で動かすなら: node tests/board_test.js）。
// 画面の部品は無いので、要るものだけ空の代わりを置いて、ブラウザと同じ順に読み込む。
// 確かめること：(1) 読み込む順で、どのファイルも止まらずに動く（あとのファイルの関数を、読み込みの途中で呼んでいない）
//               (2) 入力と答えだけで決まる関数（文の表示・検索・時刻・タスクの並び）
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const HERE = path.join(__dirname, "..");
const el = () => ({
  addEventListener() {}, classList: { toggle() {}, add() {}, remove() {}, contains: () => false }, dataset: {}, style: {},
  querySelector: () => null, querySelectorAll: () => [], closest: () => null, value: "", open: false, textContent: "",
});
const box = {
  document: { getElementById: () => el(), querySelector: () => null, querySelectorAll: () => [], addEventListener() {}, body: el(),
    hidden: false, hasFocus: () => true, title: "" },
  Element: class {}, matchMedia: () => ({ matches: false, addEventListener() {} }),
  location: { hash: "", pathname: "/", search: "" }, history: { replaceState() {} },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  addEventListener() {}, scrollTo() {}, setInterval: () => 0, setTimeout: () => 0, clearTimeout() {}, clearInterval() {},
  EventSource: class { addEventListener() {} close() {} },
  Notification: { permission: "default" }, fetch: async () => ({ ok: true, json: async () => ({}) }), navigator: {}, console,
};
const ctx = vm.createContext(box);
const run = (code) => vm.runInContext(code, ctx);

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("読み込む順で、どのファイルも止まらずに動く", () => {
  const html = fs.readFileSync(path.join(HERE, "board.html"), "utf8");
  const names = [...html.matchAll(/<script\b[^>]*\bsrc="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(names.length >= 2, "board.html が js を読み込んでいない");
  for (const n of names) vm.runInContext(fs.readFileSync(path.join(HERE, n), "utf8"), ctx, { filename: n });
  for (const f of ["render", "renderTasks", "taskAction", "connect", "reorder", "tidyAction", "cardHtml", "rowHtml"]) {
    assert.strictEqual(run(`typeof ${f}`), "function", f);
  }
});

test("esc：HTML の記号を無害にする", () => {
  assert.strictEqual(run(`esc('<a href="x">&\\'')`), "&lt;a href=&quot;x&quot;&gt;&amp;&#39;");
  assert.strictEqual(run("esc(null)"), "");
});

test("mdHtml：応答の文に入った HTML は、そのまま文字として出す", () => {
  const out = run("mdHtml('<img src=x onerror=alert(1)> と **<b>太字</b>** と `<i>`')");
  assert.ok(!/<img|<i>|<b>太字/.test(out), out);
  assert.ok(out.includes("&lt;img src=x onerror=alert(1)&gt;"), out);
  assert.ok(out.includes("<b>&lt;b&gt;太字&lt;/b&gt;</b>"), out);
  assert.ok(out.includes("<code>&lt;i&gt;</code>"), out);
});

test("mdHtml：リンクは押せない印にして、行き先は属性の中で無害にする", () => {
  const out = run(`mdHtml('[名前](https://example.com/?a="b"&c=<d>)')`);
  assert.strictEqual(out, '<span class="mlink" title="https://example.com/?a=&quot;b&quot;&amp;c=&lt;d&gt;">名前</span>');
});

test("mdHtml：見出し・箇条書き・コードの囲み・区切り線・表の区切り", () => {
  const out = run("mdHtml('## 結果\\n- 一つ目\\n  * 二つ目\\n```\\nx = **1**\\n```\\n---\\n| a | b |\\n|---|---|\\n| 1 | 2 |')").split("\n");
  assert.deepStrictEqual(out, [
    '<b class="mh">結果</b>', "・一つ目", "  ・二つ目", '<span class="mcode">x = **1**</span>', '<span class="mhr"></span>', "| a | b |", "| 1 | 2 |",
  ]);
});

test("mdPlain：1行に出すときは、記号だけ外す", () => {
  assert.strictEqual(run("mdPlain('## **結果**：`a.py` を [直した](http://x)')"), "結果：a.py を 直した");
});

test("検索：全角・半角と大文字・小文字を区別しない。語はすべて含むものだけ", () => {
  run("query = norm('ＡＢＣ　ぼーど').split(/\\s+/).filter(Boolean)");
  assert.deepStrictEqual([...run("query")], ["abc", "ぼーど"]);
  assert.strictEqual(run("sessHit({ title: 'Abc の件', hint: 'ぼーどを直した' })"), true);
  assert.strictEqual(run("sessHit({ title: 'Abc の件', hint: '直した' })"), false, "片方の語だけ");
  assert.strictEqual(run("sessHit({ title: 'x' }, [{ text: 'ａｂｃ ぼーど' }])"), true, "タスクの文も探す");
  assert.strictEqual(run("taskHit({ text: 'abc' }, 'ぼーど')"), true, "タスクは、付いているセッションの文も合わせて探す");
  assert.strictEqual(run("taskHit({ text: 'abc' }, '')"), false);
  run("query = []");
  assert.strictEqual(run("sessHit({ title: 'なんでも' })"), true, "検索していないときは、ぜんぶ合う");
});

test("検索の印：合った語だけを囲む。全角の文にも、絵文字の隣にも付く", () => {
  run("query = ['abc']");
  assert.strictEqual(run("hl('xAbCx')"), 'x<mark class="qm">AbC</mark>x');
  assert.strictEqual(run("hl('＜ＡＢＣ＞')"), '＜<mark class="qm">ＡＢＣ</mark>＞');
  assert.strictEqual(run("hl('😀abc<')"), '😀<mark class="qm">abc</mark>&lt;');
  assert.strictEqual(run("hl('合わない')"), "合わない");
  run("query = []");
  assert.strictEqual(run("hl('abc')"), "abc");
});

test("fmtDur：経った時間の書き方", () => {
  const f = (ms) => run(`fmtDur(${ms})`);
  assert.strictEqual(f(59000), "59秒");
  assert.strictEqual(f(60000), "1分");
  assert.strictEqual(f(59 * 60000), "59分");
  assert.strictEqual(f(61 * 60000), "1時間1分");
  assert.strictEqual(f(120 * 60000), "2時間");
  assert.strictEqual(f(630 * 60000), "10時間", "10時間からは分を省く");
  assert.strictEqual(f(25 * 3600000), "1日");
  assert.strictEqual(f(-5000), "0秒");
});

// 2026-12-28（月）10:00 を「今」にする。時刻はこの PC の時計で作るので、どの時間帯でも同じ答えになる
const at = (mo, d, h = 0, mi = 0, y = 2026) => new Date(y, mo - 1, d, h, mi).getTime();
const NOW = at(12, 28, 10, 0);
const sec = (ms) => ms / 1000;

test("fmtAt・dayName・fmtDay：今日・昨日・明日と、それより離れた日", () => {
  const f = (name, ms) => run(`${name}(${sec(ms)}, ${NOW})`);
  assert.strictEqual(f("fmtAt", at(12, 28, 0, 5)), "今日 00:05");
  assert.strictEqual(f("fmtAt", at(12, 27, 23, 59)), "昨日 23:59");
  assert.strictEqual(f("fmtAt", at(12, 20, 9, 0)), "12/20 09:00");
  assert.strictEqual(f("dayName", at(12, 28, 9, 0)), "今日 12/28（月）");
  assert.strictEqual(f("dayName", at(12, 27, 9, 0)), "昨日 12/27（日）");
  assert.strictEqual(f("dayName", at(12, 24, 9, 0)), "12/24（木）");
  assert.strictEqual(f("fmtDay", at(12, 29, 8, 30)), "明日 08:30");
  assert.strictEqual(f("fmtDay", at(1, 4, 9, 0, 2027)), "1/4(月) 09:00");
});

test("dayHtml：タスクの日付の印。済んだもの・先の日には出さない。年をまたぐ明日も読む", () => {
  const f = (t, now = NOW) => run(`dayHtml(${JSON.stringify(t)}, ${now})`);
  assert.ok(f({ day: "2026-12-28" }).includes(">今日<"));
  assert.ok(f({ day: "2026-12-29" }).includes(">明日<"));
  assert.ok(f({ day: "2026-12-27" }).includes(">過ぎた<"));
  assert.strictEqual(f({ day: "2026-12-30" }), "");
  assert.strictEqual(f({ day: "2026-12-27", done: true }), "");
  assert.strictEqual(f({}), "");
  assert.ok(f({ day: "2027-01-01" }, at(12, 31, 23, 0)).includes(">明日<"));
  assert.strictEqual(run(`weightCls({ important: 3, day: "2026-12-28" }, ${NOW})`), " w3 due");
  assert.strictEqual(run(`weightCls({ important: 1, day: "2026-12-30" }, ${NOW})`), " w2");
  assert.strictEqual(run(`weightCls({ important: 3, day: "2026-12-28", done: true }, ${NOW})`), "");
});

test("leadHtml：先頭の日付と、短い見出し（：まで）を太くする", () => {
  const f = (s) => run(`leadHtml(${JSON.stringify(s)})`);
  assert.strictEqual(f("12/10 見積：送る"), '<b class="tlead">12/10 </b><b class="tlead">見積：</b>送る');
  assert.strictEqual(f("12/10（木）送る"), '<b class="tlead">12/10（木）</b>送る');
  assert.strictEqual(f("ただの文"), "ただの文");
  assert.strictEqual(f("<b>x</b>: y"), '<b class="tlead">&lt;b&gt;x&lt;/b&gt;:</b> y');
  const long = "あ".repeat(33) + "：あと";
  assert.strictEqual(f(long), long, "33字より先の「：」は、見出しにしない");
});

test("timeText：区画ごとの時刻の書き方", () => {
  const f = (s, c) => run(`timeText(${JSON.stringify(s)}, ${JSON.stringify(c)}, ${NOW})`);
  const t = (h, mi) => sec(at(12, 28, h, mi));
  assert.strictEqual(f({ state: "running", prompt_at: t(9, 0), updated_at: t(9, 59) }, { kind: "running" }), "今日 09:00 開始・実行 1時間");
  assert.strictEqual(f({ state: "running", prompt_at: t(9, 0), updated_at: t(9, 50) }, { kind: "running" }), "今日 09:00 開始・実行 1時間・動きなし 10分");
  assert.strictEqual(f({ state: "background", updated_at: t(9, 30) }, { kind: "running" }), "今日 09:30 応答・裏で 30分");
  assert.strictEqual(f({ state: "waiting", updated_at: t(9, 45) }, { kind: "attention" }), "今日 09:45 から待機（15分）");
  assert.strictEqual(f({ state: "waiting", updated_at: t(9, 45) }, { kind: "attention", stalled: true }), "今日 09:45 から更新なし（15分）");
  assert.strictEqual(f({ state: "idle", asked_at: t(8, 0), updated_at: t(9, 0) }, { kind: "done" }), "今日 08:00（2時間前）");
  assert.strictEqual(f({ state: "ended", prompt_at: t(7, 0), updated_at: t(9, 0) }, { kind: "done" }), "今日 07:00（3時間前）", "終了で進んだ時刻は使わない");
});

test("タスクの並び：星の多い順、同じ星なら手で並べた順、並べていないものは新しい順", () => {
  const ids = run(`[
    { id: 1, important: 0, created_at: 100 }, { id: 2, important: 0, created_at: 200 },
    { id: 3, important: 2, created_at: 50 }, { id: 4, important: 0, created_at: 150, position: -500 },
  ].sort(byOrder).map((t) => t.id)`);
  assert.deepStrictEqual([...ids], [3, 4, 2, 1]);
});

test("並べ替えられる仲間：同じ一覧にいて、星の数が同じ、未完了のもの", () => {
  const f = (a, b, where) => run(`sameGroup(${JSON.stringify(a)}, ${JSON.stringify(b)}, ${JSON.stringify(where)})`);
  assert.strictEqual(f({ id: 1 }, { id: 2 }, "now"), true);
  assert.strictEqual(f({ id: 1, important: 1 }, { id: 2 }, "now"), false, "星の数が違う");
  assert.strictEqual(f({ id: 1, later: true }, { id: 2 }, "now"), false, "今やる と あとで");
  assert.strictEqual(f({ id: 1, done: true }, { id: 2 }, "now"), false);
  assert.strictEqual(f({ id: 1, session_id: "a" }, { id: 2, session_id: "a" }, "card"), true);
  assert.strictEqual(f({ id: 1, session_id: "a" }, { id: 2, session_id: "b" }, "card"), false);
  assert.strictEqual(f({ id: 1, session_id: "a" }, { id: 2 }, "now"), false, "セッションのタスクと受信箱");
});

test("今日の整理の順：理由の重い順（期限が過ぎた → 近い → …）、同じ理由なら日付の早い順", () => {
  run(`state = { sessions: [], tasks: [
    { id: 1, text: "a", created_at: 1, triage: { reasons: [{ kind: "stale" }] } },
    { id: 2, text: "b", created_at: 2, day: "2026-12-20", triage: { reasons: [{ kind: "over" }] } },
    { id: 3, text: "c", created_at: 3, day: "2026-12-10", triage: { reasons: [{ kind: "over" }, { kind: "ended" }] } },
    { id: 4, text: "d", created_at: 4, triage: { reasons: [{ kind: "soon" }], suggest: "2026-12-29" } },
    { id: 5, text: "e", created_at: 5, done: true, triage: { reasons: [{ kind: "over" }] } },
    { id: 6, text: "f", created_at: 6 },
  ] }`);
  assert.deepStrictEqual([...run("tidySorted().map((x) => x.t.id)")], [3, 2, 4, 1]);
  assert.strictEqual(run("hasEnded(state.tasks[2])"), true);
  run("state = null");
});

test("openLink：claude.ai のセッションのページだけをリンクにする。止まっているものは「読む」", () => {
  const url = "https://claude.ai/code/session_01AAAAAAAAAAAA";
  const on = run(`openLink({ web_link: "${url}", phone: "on" })`);
  assert.ok(on.includes(`href="${url}"`) && on.includes('target="_blank"') && on.includes('rel="noopener"') && on.includes(">開く</a>"), on);
  assert.ok(!on.includes("asleep"), on);
  for (const phone of ["sleep", "off"]) {
    const off = run(`openLink({ web_link: "${url}", phone: "${phone}" })`);
    assert.ok(off.includes('class="snap-open asleep"') && off.includes(">読む</a>"), off);
  }
  for (const bad of ["", "javascript:alert(1)", "https://example.com/code/session_01AAAAAAAAAAAA", url + "/../x", url + '"><b>']) {
    assert.strictEqual(run(`openLink({ web_link: ${JSON.stringify(bad)} })`), "", bad);
  }
  assert.strictEqual(run("openLink({})"), "");
});

test("openLink：アプリのリンク（claude://…）があれば、それを使う。同じタブで開く（アプリに渡すだけなので）", () => {
  const app = "claude://claude.ai/epitaxy/local_01234567-89ab-cdef-0123-456789abcdef";
  const url = "https://claude.ai/code/session_01AAAAAAAAAAAA";
  for (const phone of ["on", "sleep", "off"]) {
    const a = run(`openLink({ session_id: "s1", app_link: "${app}", web_link: "${url}", phone: "${phone}" })`);
    assert.ok(a.includes(`href="${app}"`) && a.includes('data-appsid="s1"') && a.includes(">開く</a>") && !a.includes("target=") && !a.includes("asleep"), a);
  }
  for (const bad of ["claude://evil.example/epitaxy/local_01234567-89ab-cdef-0123-456789abcdef", "javascript:alert(1)", app + "/x", "claude://claude.ai/epitaxy/../local_x"]) {
    const a = run(`openLink({ app_link: ${JSON.stringify(bad)}, web_link: "${url}", phone: "on" })`);
    assert.ok(a.includes(`href="${url}"`) && !a.includes("data-appsid"), bad);   // 形の違うものは使わず、claude.ai のページにする
    assert.strictEqual(run(`openLink({ app_link: ${JSON.stringify(bad)} })`), "", bad);
  }
});

test("タスクのタブ：たたんでいるときに押すと、開いて切り替える", () => {
  run(`var keepRender = render; render = () => {}; tw.fold = true; tw.view = "now"; taskAction("tview", { dataset: { v: "later" } });`);
  assert.strictEqual(run(`JSON.stringify([tw.fold, tw.view])`), '[false,"later"]');
  run(`tw.view = "now"; render = keepRender;`);
});

let failed = 0;
for (const [name, fn] of tests) {
  try {
    fn();
  } catch (e) {
    failed++;
    console.log(`× ${name}\n   ${String(e && e.message || e).split("\n").slice(0, 12).join("\n   ")}`);
  }
}
console.log(failed ? `${failed} / ${tests.length} 件が通りません` : `${tests.length} 件が通りました`);
process.exit(failed ? 1 : 0);
