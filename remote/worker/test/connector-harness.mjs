// 手元で確かめるための道具（本番では使わない）。コネクターから読むページを、claude.ai の代わりに動かす。
// - 4791 番で、組み立てたページ（snapshot/build.py --connector --out <フォルダー>）を配る
// - ページの window.claude の代わり（/__stub.js）を差し込む。呼び出しは、同じ番号の /mcp から dev-proxy（8788 番）→ wrangler dev（8787 番）へ渡す
// 使い方： node test/dev-proxy.mjs ・ npx wrangler dev --port 8787 を動かしてから、 node test/connector-harness.mjs <フォルダー>  →  http://127.0.0.1:4791/
// 失敗の出方を見るとき： ページで window.__fail = "needs_reauth" などを入れる（空にすると、元に戻る）
import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";

const dir = path.resolve(process.argv[2] || ".");
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8" };
const STUB = `// window.claude の代わり（手元の確認用）
(() => {
  let id = 0;
  const call = async (tool, input) => {
    if (window.__fail) throw { code: window.__fail, message: "手元の試験で作った失敗" };
    const r = await fetch("/mcp", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: ++id, method: "tools/call", params: { name: tool, arguments: input || {} } }) });
    if (!r.ok) throw { code: r.status === 401 || r.status === 403 ? "needs_reauth" : "server_unavailable", message: "HTTP " + r.status };
    const j = await r.json();
    if (j.error) throw { code: "upstream_error", message: j.error.message };
    const text = (j.result.content.find((c) => c.type === "text") || {}).text;
    if (j.result.isError) throw { code: "tool_error", message: text, result: j.result };
    let payload = text;
    try { payload = JSON.parse(text); } catch {}
    window.__calls = (window.__calls || 0) + 1;
    return { content: j.result.content, payload };
  };
  const mcp = Object.freeze({
    callTool: (server, tool, input) => call(tool, input),
    watchTool: (server, tool, input, handler) => {
      const tick = () => { if (!document.hidden) call(tool, input).then((result) => handler({ type: "data", result }), (error) => handler({ type: "error", error })); };
      const t = setInterval(tick, 3000);   // 本物は 30 秒より短くならない。手元では、待たずに確かめる
      setTimeout(tick, 0);
      return () => clearInterval(t);
    },
  });
  setTimeout(() => { window.claude = { use: async (name) => (name === "mcp" && !window.__nomcp ? mcp : null) }; }, 300);  // 本物と同じく、あとから現れる
})();
`;

http.createServer(async (req, res) => {
  const url = new URL(req.url, "http://127.0.0.1:4791");
  if (url.pathname === "/mcp") {
    const headers = { ...req.headers, host: "127.0.0.1:8788" };
    delete headers.origin;   // claude.ai のサーバーからの呼び出しには、Origin が付かない
    const up = http.request({ host: "127.0.0.1", port: 8788, method: req.method, path: "/mcp", headers }, (r) => { res.writeHead(r.statusCode, r.headers); r.pipe(res); });
    up.on("error", () => { res.writeHead(502); res.end("dev-proxy が動いていません"); });
    return req.pipe(up);
  }
  if (url.pathname === "/__stub.js") { res.writeHead(200, { "Content-Type": TYPES[".js"] }); return res.end(STUB); }
  const name = url.pathname === "/" ? "index.html" : decodeURIComponent(url.pathname).replace(/^\/+/, "");
  const file = path.resolve(dir, name);
  if (!file.startsWith(dir + path.sep)) { res.writeHead(404); return res.end("not found"); }
  try {
    let body = await readFile(file);
    if (name === "index.html") body = body.toString("utf-8").replace('<script src="js/connector.js"></script>', '<script src="/__stub.js"></script>\n<script src="js/connector.js"></script>');
    res.writeHead(200, { "Content-Type": TYPES[path.extname(file)] || "application/octet-stream", "Cache-Control": "no-store" });
    res.end(body);
  } catch { res.writeHead(404); res.end("not found"); }
}).listen(4791, "127.0.0.1", () => console.log("http://127.0.0.1:4791/ （コネクターから読むページ。手元の確認用）"));
