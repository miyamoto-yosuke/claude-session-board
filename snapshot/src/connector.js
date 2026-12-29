// コネクターから読む写し（アーティファクトのページ用）：snapshot.js の代わりに、サーバーの代わりをする。
// 状態は、claude.ai のコネクター（Worker の /mcp。道具 board_read）から読む。ページは作り直さなくてよく、Claude も読まない。
// コネクターの名前（SERVER）は、claude.ai に登録する名前・ページの宣言（declare_capabilities）と同じにする（build.py の CONNECTOR_NAME）
(() => {
  const SERVER = "Session Board", TOOL = "board_read", POLL = 60000;
  const realFetch = window.fetch.bind(window);
  let mcp = null, pristine = null, etag = null, hints = null, sink = null, busy = false, stop = null;
  const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json" } });
  window.snapshotText = () => pristine;

  // 見てはいけなくなったとき（ログイン切れ・許可なし）は、出している内容を引っこめる。届かないだけのときは、前の内容を残す
  const DENIED = new Set(["needs_reauth", "server_not_connected", "selection_required", "blocked_by_policy", "approval_required",
    "not_in_manifest", "consent_required", "not_granted", "held_export", "user_changed"]);
  const TEXT = {
    needs_reauth: `コネクター「${SERVER}」のログインが切れました。claude.ai の 設定 → コネクター で、つなぎ直してください。`,
    server_not_connected: `コネクター「${SERVER}」が、つながっていません。claude.ai の 設定 → コネクター で確かめてください。`,
    selection_required: `「${SERVER}」という名前のコネクターが 2 つ以上あります。どれを使うかを選んでください。`,
    approval_required: "このページがコネクターを使うには、許可が要ります。",
    consent_required: "このページがコネクターを使うには、許可が要ります。",
    not_in_manifest: "このページには、コネクターを使う許可がありません。",
    blocked_by_policy: "このページからは、コネクターを使えません。",
    not_granted: "この見え方では、コネクターを使えません。claude.ai か Claude のアプリで、このページを開いてください。",
    response_too_large: "写しが大きすぎて、受け取れませんでした。",
    rate_limited: "呼ぶ回数が多すぎました。しばらく待つと、また取りに行きます。前の内容を出しています。",
    server_unavailable: "いま、コネクターに届きません。前の内容を出しています。",
  };

  function note(text, retry) {
    let el = document.getElementById("snap-conn");
    if (!el) {
      const after = document.getElementById("snap-note");
      if (!after) return;
      el = document.createElement("div");
      el.id = "snap-conn";
      after.after(el);
    }
    el.textContent = text || "";
    if (text && retry) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "もう一度試す";
      b.addEventListener("click", () => start());
      el.append(b);
    }
  }
  function problem(e) {
    const code = e && typeof e.code === "string" ? e.code : "upstream_error";
    if (DENIED.has(code)) document.body.dataset.denied = "1";
    const own = code === "tool_error" && e.message ? String(e.message).slice(0, 200) : null;  // 道具が返した文（「まだ、写しが届いていません」など）
    note(own || TEXT[code] || `いま、新しい内容を取れません（${code}）。${pristine && !DENIED.has(code) ? "前の内容を出しています。" : ""}`, true);
  }
  function fine() {
    delete document.body.dataset.denied;
    note("");
  }

  const payload = (r) => {
    const p = r && r.payload;
    if (typeof p !== "string") return p;
    try { return JSON.parse(p); } catch { return null; }
  };
  /** 写しのファイルを 1 つ読む。分けて届くので、つなぐ。known と同じ版なら null（読まない） */
  async function readFile(file, known) {
    for (let attempt = 0; attempt < 3; attempt++) {
      const head = payload(await mcp.callTool(SERVER, TOOL, { file }, { cache: false }));
      if (!head || typeof head.etag !== "string" || !Number.isInteger(head.parts) || head.parts < 1 || head.parts > 40) throw { code: "upstream_error" };
      if (known && head.etag === known) return null;
      const parts = await Promise.all(Array.from({ length: head.parts }, (_, i) =>
        mcp.callTool(SERVER, TOOL, { file, part: i, etag: head.etag }, { cache: false }).then(payload)));
      if (parts.some((p) => !p || p.stale || typeof p.text !== "string")) continue;  // 読んでいる間に、新しい版が届いた。取り直す
      return { etag: head.etag, text: parts.map((p) => p.text).join("") };
    }
    throw { code: "upstream_error" };
  }

  async function refresh() {
    if (busy || !mcp) return false;
    busy = true;
    try {
      const got = await readFile("state", etag);
      if (got) {
        const st = JSON.parse(got.text);
        etag = got.etag;
        pristine = got.text;
        hints = null;
        if (sink && sink.onmessage) sink.onmessage({ data: got.text });
        if (window.snapshotReady) window.snapshotReady(st);
      }
      fine();
      return true;
    } catch (e) {
      problem(e);
      return false;
    } finally {
      busy = false;
    }
  }

  async function start() {
    if (!mcp) {
      note("コネクターから読んでいます…");
      for (let i = 0; i < 100 && !(window.claude && window.claude.use); i++) await new Promise((r) => setTimeout(r, 100));
      try { mcp = window.claude && window.claude.use ? await window.claude.use("mcp") : null; } catch { mcp = null; }
      if (!mcp) return problem({ code: "not_granted" });
    }
    if (!pristine) note("コネクターから読んでいます…");
    if (!(await refresh()) || stop) return;
    // 画面を出している間は、1 分ごとに版だけを確かめる（裏にいる間は止まり、戻ると確かめ直す）。変わっていたら、読み直す
    stop = mcp.watchTool(SERVER, TOOL, { file: "state" }, (ev) => {
      if (ev.type === "error") return problem(ev.error);
      const head = payload(ev.result);
      if (head && typeof head.etag === "string" && head.etag !== etag) refresh(); else if (!busy) fine();
    }, { refetchInterval: POLL });
  }

  window.fetch = async (url, opt = {}) => {
    const u = String(url);
    if (!u.startsWith("/api/")) return realFetch(url, opt);
    const m = /^\/api\/sessions\/([^/]+)\/hint$/.exec(u);
    if (m && (!opt.method || opt.method === "GET")) {  // 応答の全文は、コネクターの hints から（読めなければ空）
      hints = hints || (mcp ? readFile("hints").then((g) => JSON.parse(g.text)).catch(() => ({})) : Promise.resolve({}));
      return json({ hint: (await hints)[decodeURIComponent(m[1])] || "" });
    }
    if (window.snapshotRefuse) window.snapshotRefuse();
    return json({ error: "read-only" }, 405);
  };
  // /api/stream の代わり：コネクターから読んだ写しを届ける
  window.EventSource = class {
    constructor() { sink = this; setTimeout(start, 0); }
    addEventListener() {}
    close() { if (stop) stop(); stop = null; }
  };
})();
