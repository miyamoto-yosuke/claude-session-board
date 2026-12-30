// 写し：サーバーの代わりをする。state.json を1回だけ読み、書き込みは断る（この後に読み込まれるボードのスクリプトは、元のまま）
(() => {
  const realFetch = window.fetch.bind(window);
  let pristine = null, hints = null;
  const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json" } });
  window.snapshotText = () => pristine;
  window.fetch = async (url, opt = {}) => {
    const u = String(url);
    if (!u.startsWith("/api/")) return realFetch(url, opt);
    const m = /^\/api\/sessions\/([^/]+)\/hint$/.exec(u);
    if (m && (!opt.method || opt.method === "GET")) {  // 応答の全文は、hints.json から（無ければ空）
      hints = hints || realFetch("hints.json").then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
      return json({ hint: (await hints)[decodeURIComponent(m[1])] || "" });
    }
    if (window.snapshotRefuse) window.snapshotRefuse();
    return json({ error: "read-only" }, 405);
  };
  // /api/stream の代わり：写しを届ける。state.snapshot_live（秒）があれば、その間隔で新しい状態を取りに行く（Cloudflare に置いた形）
  window.EventSource = class {
    constructor() { this.etag = null; this.timer = null; this.busy = false; setTimeout(() => this.load(true), 0); }
    addEventListener() {}
    close() { clearInterval(this.timer); }
    fail(text) {
      const n = document.getElementById("snap-note");
      if (n) n.textContent = text;
    }
    async load(first) {
      if (this.busy) return;
      this.busy = true;
      try {
        const r = await realFetch("state.json", { cache: "no-store", headers: this.etag ? { "If-None-Match": this.etag } : {} });
        if (r.status === 304) return;
        const type = r.headers.get("Content-Type") || "";
        if (r.status === 401 || r.status === 403 || (r.ok && !first && !type.includes("json"))) {  // ログインが切れた（ログインの画面が返る）
          clearInterval(this.timer);
          return this.fail(tr("ログインが切れました。ページを開き直してください。"));
        }
        if (!r.ok) throw new Error("state.json " + r.status);
        const text = await r.text();
        const st = JSON.parse(text);
        this.etag = r.headers.get("ETag");
        if (text === pristine) return;
        pristine = text;
        hints = null;
        if (this.onmessage) this.onmessage({ data: text });
        if (window.snapshotReady) window.snapshotReady(st);
        if (first && st.snapshot_live) {
          this.timer = setInterval(() => this.load(false), st.snapshot_live * 1000);
          document.addEventListener("visibilitychange", () => { if (!document.hidden) this.load(false); });  // スマホは、裏にいる間は止まる
        }
      } catch (e) {
        if (first) this.fail(tr("写しのデータを読めませんでした。ページを開き直してください。"));  // 途中の失敗は、次の回でやり直す
      } finally {
        this.busy = false;
      }
    }
  };
})();
