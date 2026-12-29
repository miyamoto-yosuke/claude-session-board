// コネクター（MCP）の入口。claude.ai のコネクターとして登録すると、アーティファクトのページと Claude の会話から、写しを読める。
// - 読むだけ。道具は 2 つ：board_read（ページ用。写しのファイルを、分けて返す）、board_overview（会話用。短い一覧の文）
// - claude.ai が受け取る 1 回の返事は約 15 万字まで。状態（約 14 万字）は増えるので、PART_CHARS 字ずつに分けて渡す
// - 状態を持たない（Streamable HTTP の、1 回の POST に 1 回の JSON の返事）。SSE の流しは使わない
// - ここは、ログインの確認を済ませたあとに呼ばれる（確認は index.js の側）
const VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const MAX_BODY = 64 * 1024;
const FILES = { state: "f:state.json", hints: "f:hints.json" };
export const PART_CHARS = 50000;  // 1 回に渡す字数（JSON の中の文字列になるので、引用符の分だけ増える。上限の半分より下に置く）
const LANES = { you: "あなたの番", claude: "Claude が作業中", done: "済み" };

export const TOOLS = [
  {
    name: "board_read",
    title: "セッションボードの写しを読む（ページ用）",
    description:
      "セッションボード（Claude Code の作業の一覧）の写しを返す。アーティファクトのページが使う道具で、全体は 10 万字を超える。" +
      "会話の中で今の状況を知りたいときは、代わりに board_overview を使うこと。file: state＝一覧（セッション・タスク・自動タスク）、hints＝応答の全文。" +
      "part を付けないと、版（etag）と分けた数（parts）だけを返す。part（0 から）を付けると、その部分の文字列（text）を返す。" +
      "全部の text を順につなぐと、JSON になる。etag を付けて呼ぶと、版が変わっていたときに stale: true が返る。",
    inputSchema: {
      type: "object",
      properties: {
        file: { type: "string", enum: ["state", "hints"], description: "state（既定）か hints" },
        part: { type: "integer", minimum: 0, description: "何番目の部分か（0 から）。省くと、版と分けた数だけ" },
        etag: { type: "string", description: "前に受け取った版。変わっていたら stale: true" },
      },
      additionalProperties: false,
    },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
  {
    name: "board_overview",
    title: "セッションボードの今の状況（短い一覧）",
    description:
      "セッションボードの今の状況を、短い文の一覧で返す。「あなたの番」のセッション（名前・頼まれていること・最後に動いた時刻・開くリンク）と、" +
      "Claude が作業中のセッション、タスクの件数。lane で絞れる（you / claude / done / all。既定は you と claude）。",
    inputSchema: {
      type: "object",
      properties: {
        lane: { type: "string", enum: ["you", "claude", "done", "all"], description: "どの列を出すか（既定：you と claude）" },
        limit: { type: "integer", minimum: 1, maximum: 100, description: "セッションの件数の上限（既定 40）" },
      },
      additionalProperties: false,
    },
    annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false },
  },
];

/** k 番目の部分の始まり。絵文字など 2 つで 1 字になる文字を、間で切らない（切ると、途中の中継で字が壊れることがある） */
function cut(text, k) {
  const p = k * PART_CHARS;
  if (p >= text.length) return text.length;
  const c = text.charCodeAt(p - 1);
  return p > 0 && c >= 0xd800 && c <= 0xdbff ? p + 1 : p;
}

const rpcError = (id, code, message) => ({ jsonrpc: "2.0", id: id ?? null, error: { code, message } });
const rpcResult = (id, result) => ({ jsonrpc: "2.0", id, result });
const toolText = (text, isError = false) => ({ content: [{ type: "text", text }], isError });

function clock(sec, offset) {
  const d = new Date((sec + (offset || 0)) * 1000);
  return `${d.getUTCMonth() + 1}/${d.getUTCDate()} ${d.getUTCHours()}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

/** 会話用の短い一覧（1 セッション 1〜2 行）。値は写しのまま（伏せたものは伏せたまま） */
export function overview(state, { lane, limit } = {}) {
  const want = lane === "all" ? ["you", "claude", "done"] : lane ? [lane] : ["you", "claude"];
  const max = Math.min(Math.max(Number(limit) || 40, 1), 100);
  const off = state.tz_offset || 0;
  const all = Array.isArray(state.sessions) ? state.sessions : [];
  const lines = [`セッションボードの写し（${clock(state.now, off)} 時点。PC のボードが変わると、数分で新しくなる）`];
  const count = (l) => all.filter((s) => s.lane === l).length;
  lines.push(`あなたの番 ${count("you")} 件・Claude が作業中 ${count("claude")} 件・済み ${count("done")} 件・タスク ${(state.tasks || []).length} 件`);
  for (const l of want) {
    const rows = all.filter((s) => s.lane === l).sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
    if (!rows.length) continue;
    lines.push("", `## ${LANES[l] || l}（${rows.length} 件${rows.length > max ? `。新しい順に ${max} 件` : ""}）`);
    for (const s of rows.slice(0, max)) {
      const head = [s.title || s.session_id, s.label, s.updated_at ? clock(s.updated_at, off) : null].filter(Boolean).join("｜");
      lines.push(`- ${head}`);
      const ask = s.ask || s.topic;
      if (ask) lines.push(`  ${String(ask).slice(0, 200)}`);
      if (s.web_link) lines.push(`  ${s.web_link}`);
    }
  }
  return lines.join("\n");
}

async function callTool(env, name, args) {
  if (name === "board_read") {
    const key = FILES[args.file || "state"];
    if (!key) return toolText("file は state か hints です。", true);
    const { value: text, metadata } = await env.BOARD.getWithMetadata(key, { type: "text" });
    if (text === null) return toolText("まだ、写しが届いていません。PC のボードが動いているかを確かめてください。", true);
    const etag = (metadata && metadata.etag) || String(text.length);
    const parts = Math.max(1, Math.ceil(text.length / PART_CHARS));
    const head = { file: args.file || "state", etag, parts, chars: text.length };
    if (args.part === undefined || args.part === null) return toolText(JSON.stringify(head));
    if (!Number.isInteger(args.part) || args.part < 0 || args.part >= parts) return toolText(`part は 0 から ${parts - 1} です。`, true);
    if (typeof args.etag === "string" && args.etag !== etag) return toolText(JSON.stringify({ ...head, stale: true }));
    return toolText(JSON.stringify({ ...head, part: args.part, text: text.slice(cut(text, args.part), cut(text, args.part + 1)) }));
  }
  if (name === "board_overview") {
    if (args.lane !== undefined && !["you", "claude", "done", "all"].includes(args.lane)) return toolText("lane は you / claude / done / all です。", true);
    const text = await env.BOARD.get(FILES.state, { type: "text" });
    if (text === null) return toolText("まだ、写しが届いていません。PC のボードが動いているかを確かめてください。", true);
    return toolText(overview(JSON.parse(text), args));
  }
  return null;
}

async function handleOne(env, msg) {
  if (!msg || typeof msg !== "object" || Array.isArray(msg) || msg.jsonrpc !== "2.0" || typeof msg.method !== "string") {
    return rpcError(msg && msg.id, -32600, "Invalid Request");
  }
  const { id, method } = msg;
  const params = msg.params && typeof msg.params === "object" ? msg.params : {};
  if (id === undefined || id === null) return null;  // 通知（notifications/initialized など）には返事をしない
  switch (method) {
    case "initialize":
      return rpcResult(id, {
        protocolVersion: VERSIONS.includes(params.protocolVersion) ? params.protocolVersion : VERSIONS[0],
        capabilities: { tools: { listChanged: false } },
        serverInfo: { name: "session-board", title: "セッションボード", version: "1.0.0" },
        instructions: "セッションボード（Claude Code の作業の一覧）の写しを読む。会話では board_overview を使う。board_read は大きいので、ページ用。",
      });
    case "ping":
      return rpcResult(id, {});
    case "tools/list":
      return rpcResult(id, { tools: TOOLS });
    case "tools/call": {
      const args = params.arguments && typeof params.arguments === "object" ? params.arguments : {};
      if (typeof params.name !== "string") return rpcError(id, -32602, "Invalid params");
      const out = await callTool(env, params.name, args);
      return out ? rpcResult(id, out) : rpcError(id, -32602, `Unknown tool: ${params.name.slice(0, 60)}`);
    }
    default:
      return rpcError(id, -32601, "Method not found");
  }
}

/** POST /mcp。headers は、呼ぶ側（index.js）が付ける決まりのヘッダー。read は、上限つきで本文を読む関数（超えたら null） */
export async function handleMcp(request, env, headers = {}, read = null) {
  const reply = (body, status = 200) =>
    new Response(body === null ? null : JSON.stringify(body), { status, headers: { ...(body === null ? {} : { "Content-Type": "application/json" }), ...headers } });
  if (request.method !== "POST") return reply(rpcError(null, -32000, "Method not allowed"), 405);
  const raw = read ? await read(request, MAX_BODY) : await request.text();
  if (raw === null || raw.length > MAX_BODY) return reply(rpcError(null, -32600, "Request too large"), 413);
  let msg;
  try {
    msg = JSON.parse(raw);
  } catch {
    return reply(rpcError(null, -32700, "Parse error"), 400);
  }
  if (Array.isArray(msg)) {
    if (!msg.length || msg.length > 20) return reply(rpcError(null, -32600, "Invalid Request"), 400);
    const out = (await Promise.all(msg.map((m) => handleOne(env, m)))).filter(Boolean);
    return out.length ? reply(out) : reply(null, 202);
  }
  const out = await handleOne(env, msg);
  return out ? reply(out) : reply(null, 202);
}
