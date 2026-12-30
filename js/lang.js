// 画面の言葉（日本語・英語）。どちらで出すかは、サーバーが <html lang="…"> に書いてくる（lang.py が決める。1台の PC では、
// サーバーが作る文と画面の文が同じ言葉になる）。
// 使い方：コードには日本語をそのまま書き、画面に出る文を tr で囲む（日本語が正本）。英語は js/en.js に足す。
//   tr("済み")                          そのままの文
//   tr`ほか ${n} 件を表示`              式の入る文。辞書の見出しは、式のところを {} にした「ほか {} 件を表示」。英語は {0} {1} … で並べ替えられる
// 足し忘れ（囲んでいない日本語・辞書に無い見出し）は、tests/test_lang.py が見つける。
// tr という名前を、ほかの変数に使わない（t は、あちこちでタスクの変数に使っている）
const LANG = typeof document !== "undefined" && document.documentElement && document.documentElement.lang === "en" ? "en" : "ja";
const DICT = LANG === "en" && typeof EN !== "undefined" ? EN : null;
function tr(s, ...v) {
  if (typeof s === "string") { const hit = DICT && DICT[s]; return hit == null ? s : hit; }
  const hit = DICT && DICT[s.join("{}")];
  if (hit == null) return s.reduce((a, p, i) => a + p + (i < v.length ? v[i] : ""), "");
  return hit.replace(/\{(\d+)\}/g, (m, i) => (i < v.length ? v[i] : m));
}
// 曜日の1字（日〜土）。英語は Sun〜Sat
const wday = (d) => tr("日,月,火,水,木,金,土").split(",")[d.getDay()];
// 箇条書きの頭
const BULLET = LANG === "en" ? "• " : "・";
// board.html にじかに書いてある文（見出し・説明・ボタン・入力欄の薄い字・マウスを乗せたときの説明）を、英語に替える
function trPage(root) {
  if (!DICT || !root) return;
  const swap = (s) => { const k = s.trim(), hit = k && DICT[k]; return hit == null ? null : s.replace(k, hit); };
  const walk = (n) => {
    for (const c of n.childNodes) {
      if (c.nodeType === 3) { const x = swap(c.nodeValue); if (x != null) c.nodeValue = x; }
      else if (c.nodeType === 1 && c.tagName !== "SCRIPT" && c.tagName !== "STYLE") {
        for (const a of ["title", "placeholder", "aria-label"]) { const x = c.hasAttribute(a) && swap(c.getAttribute(a)); if (x) c.setAttribute(a, x); }
        walk(c);
      }
    }
  };
  walk(root);
}
if (typeof document !== "undefined") { trPage(document.head); trPage(document.body); }
