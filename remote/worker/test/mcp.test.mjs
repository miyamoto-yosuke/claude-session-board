// コネクター（MCP）の入口のテスト。ログインの確認は index.js の側なので、ここでは中身だけ
import assert from "node:assert/strict";
import { test } from "node:test";
import { handleMcp, overview, PART_CHARS, TOOLS } from "../src/mcp.js";

const STATE = {
  now: 1798516743, tz_offset: 32400, snapshot_live: 60,
  sessions: [
    { session_id: "a1", lane: "you", title: "資料の登録", label: "お願い 1件", ask: "下書きを確かめて送る", updated_at: 1798516000, web_link: "https://claude.ai/code/session_01A" },
    { session_id: "b2", lane: "you", title: "（名前を伏せたセッション）", ask: "（文は載せていません）", updated_at: 1798510000 },
    { session_id: "c3", lane: "claude", title: "集計の見直し", topic: "月次の集計", updated_at: 1798516700 },
    { session_id: "d4", lane: "done", title: "済んだ仕事", updated_at: 1798400000 },
  ],
  tasks: [{ id: 1, text: "あとでやる" }], autotasks: [],
};
function env(files = { "f:state.json": JSON.stringify(STATE), "f:hints.json": '{"a1":"全文"}' }) {
  return { BOARD: {
    async get(key) { return key in files ? files[key] : null; },
    async getWithMetadata(key) { return key in files ? { value: files[key], metadata: { etag: "e" + files[key].length } } : { value: null, metadata: null }; },
  } };
}
const rpc = async (e, body, method = "POST") => {
  const r = await handleMcp(new Request("https://x.test/mcp", { method, body: method === "POST" ? (typeof body === "string" ? body : JSON.stringify(body)) : undefined }), e, { "X-Test": "1" });
  return { status: r.status, body: r.status === 202 ? null : await r.json(), headers: r.headers };
};
const call = (e, name, args) => rpc(e, { jsonrpc: "2.0", id: 7, method: "tools/call", params: { name, arguments: args } });

test("はじめのやり取り：initialize・通知・tools/list", async () => {
  const e = env();
  const init = await rpc(e, { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "1" } } });
  assert.equal(init.status, 200);
  assert.equal(init.body.result.protocolVersion, "2025-06-18");
  assert.equal(init.body.result.serverInfo.name, "session-board");
  assert.ok(init.body.result.capabilities.tools);
  assert.equal(init.headers.get("X-Test"), "1");
  assert.equal((await rpc(e, { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "1999-01-01" } })).body.result.protocolVersion, "2025-11-25");
  assert.equal((await rpc(e, { jsonrpc: "2.0", method: "notifications/initialized" })).status, 202);
  const list = await rpc(e, { jsonrpc: "2.0", id: 2, method: "tools/list" });
  assert.deepEqual(list.body.result.tools.map((t) => t.name), ["board_read", "board_overview"]);
  for (const t of TOOLS) assert.equal(t.annotations.readOnlyHint, true, t.name);  // 読むだけ（ページの watchTool は、これが無いと断られる）
  assert.deepEqual((await rpc(e, { jsonrpc: "2.0", id: 3, method: "ping" })).body.result, {});
});

test("board_read：写しのファイルを、分けて返す", async () => {
  const big = JSON.stringify({ ...STATE, pad: "あ\"\n".repeat(PART_CHARS) }).padEnd(PART_CHARS * 2 - 1, " ").slice(0, PART_CHARS * 2 - 1) + "🔥".repeat(PART_CHARS);
  assert.ok(!big.slice(0, PART_CHARS * 2).isWellFormed());   // そのまま切ると、絵文字の間になる並び  // 3 つに分かれる大きさ。引用符や改行も、そのまま戻る
  const e = env({ "f:state.json": big, "f:hints.json": '{"a1":"全文"}' });
  const read = async (args) => JSON.parse((await call(e, "board_read", args)).body.result.content[0].text);
  const head = await read({});
  assert.deepEqual(head, { file: "state", etag: "e" + big.length, parts: Math.ceil(big.length / PART_CHARS), chars: big.length });
  assert.ok(head.parts >= 3);
  let joined = "";
  for (let i = 0; i < head.parts; i++) {
    const p = await read({ part: i, etag: head.etag });
    assert.equal(p.part, i);
    assert.ok(p.text.length <= PART_CHARS + 1);
    assert.ok(p.text.isWellFormed());              // 絵文字を、間で切っていない
    assert.ok(JSON.stringify(p).length < 150000);  // claude.ai が受け取る上限より下
    joined += p.text;
  }
  assert.equal(joined, big);
  assert.deepEqual(await read({ part: 0, etag: "old" }), { ...head, stale: true });   // 途中で版が変わったら、取り直せるように知らせる
  assert.equal((await read({ part: 0 })).text, big.slice(0, PART_CHARS));            // etag なしでも読める
  assert.equal((await read({ part: 1 })).text.length, PART_CHARS + 1);               // 絵文字の後ろまで、1 つ延ばす
  assert.equal((await call(e, "board_read", { part: head.parts })).body.result.isError, true);
  assert.equal((await call(e, "board_read", { part: -1 })).body.result.isError, true);
  assert.equal((await call(e, "board_read", { part: "0" })).body.result.isError, true);
  const hints = await read({ file: "hints", part: 0 });
  assert.deepEqual([hints.parts, hints.text], [1, '{"a1":"全文"}']);
  assert.equal((await call(e, "board_read", { file: "../secret" })).body.result.isError, true);
  assert.equal((await call(e, "board_read", { file: "index.html" })).body.result.isError, true);
  assert.equal((await call(env({}), "board_read", {})).body.result.isError, true);  // まだ届いていない
});

test("board_overview：会話用の短い一覧", async () => {
  const text = (await call(env(), "board_overview", {})).body.result.content[0].text;
  assert.match(text, /あなたの番 2 件・Claude が作業中 1 件・済み 1 件・タスク 1 件/);
  assert.match(text, /資料の登録｜お願い 1件｜12\/29 12:46/);
  assert.match(text, /https:\/\/claude\.ai\/code\/session_01A/);
  assert.match(text, /（文は載せていません）/);       // 伏せたものは、伏せたまま
  assert.ok(!text.includes("済んだ仕事"));            // 既定では、済みは出さない
  assert.ok(text.indexOf("資料の登録") < text.indexOf("（名前を伏せたセッション）"));  // 新しい順
  assert.ok((await call(env(), "board_overview", { lane: "done" })).body.result.content[0].text.includes("済んだ仕事"));
  assert.equal((await call(env(), "board_overview", { lane: "x" })).body.result.isError, true);
  assert.equal(overview(STATE, { lane: "you", limit: 1 }).split("\n").filter((l) => l.startsWith("- ")).length, 1);
  assert.ok(text.length < 2000);
});

test("おかしな呼び方は、決まりのエラーで返す", async () => {
  const e = env();
  assert.equal((await rpc(e, "not json")).body.error.code, -32700);
  assert.equal((await rpc(e, { id: 1, method: "ping" })).body.error.code, -32600);
  assert.equal((await rpc(e, { jsonrpc: "2.0", id: 1, method: "resources/list" })).body.error.code, -32601);
  assert.equal((await call(e, "board_write", {})).body.error.code, -32602);
  assert.equal((await rpc(e, { jsonrpc: "2.0", id: 1, method: "tools/call", params: {} })).body.error.code, -32602);
  assert.equal((await rpc(e, [])).status, 400);
  assert.equal((await rpc(e, "x".repeat(70000))).status, 413);
  assert.equal((await rpc(e, null, "GET")).status, 405);
  assert.equal((await rpc(e, null, "DELETE")).status, 405);
  const batch = await rpc(e, [{ jsonrpc: "2.0", id: 1, method: "ping" }, { jsonrpc: "2.0", method: "notifications/initialized" }]);
  assert.equal(batch.body.length, 1);
});
