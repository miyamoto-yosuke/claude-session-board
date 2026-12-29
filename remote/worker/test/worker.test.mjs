// Worker のテスト（Node で動かす。KV は Map の代わり、Access の鍵はその場で作る）
import assert from "node:assert/strict";
import { test } from "node:test";
import { exportJWK, generateKeyPair, SignJWT } from "jose";
import worker from "../src/index.js";

const TEAM = "team.example.test";
const AUD = "a".repeat(64);
const KEY = "k".repeat(43);
const ME = "me@example.test";

function fakeKV() {
  const m = new Map();
  return {
    m,
    async put(key, value, opt = {}) { m.set(key, { value, metadata: opt.metadata || null }); },
    async get(key) { const hit = m.get(key); return hit ? hit.value : null; },
    async getWithMetadata(key, opt = {}) {
      const hit = m.get(key);
      if (!hit) return { value: null, metadata: null };
      return { value: opt.type === "text" ? hit.value : new Response(hit.value).body, metadata: hit.metadata };
    },
  };
}

const pair = await generateKeyPair("RS256");
const other = await generateKeyPair("RS256");
const jwk = { ...(await exportJWK(pair.publicKey)), kid: "k1", alg: "RS256", use: "sig" };

function env(over = {}) {
  return { ENVIRONMENT: "test", TEST_ACCESS_JWKS: JSON.stringify({ keys: [jwk] }), ACCESS_TEAM_DOMAIN: TEAM, ACCESS_AUD: AUD,
           ALLOWED_EMAILS: `Other@example.test, ${ME}`, PUSH_KEY: KEY, BOARD: fakeKV(), ...over };
}
async function token({ email = ME, aud = AUD, iss = `https://${TEAM}`, exp = "1h", key = pair.privateKey } = {}) {
  return new SignJWT({ email }).setProtectedHeader({ alg: "RS256", kid: "k1" }).setIssuer(iss).setAudience(aud).setIssuedAt().setExpirationTime(exp).sign(key);
}
const get = (e, path, headers = {}, method = "GET") => worker.fetch(new Request("https://board.example.test" + path, { method, headers }), e);
const login = async (opt) => ({ "Cf-Access-Jwt-Assertion": await token(opt) });
const etag = "0123456789abcdef0123456789abcdef";
const put = (e, body, key = KEY, extra = {}) =>
  worker.fetch(new Request("https://x.workers.test/push", { method: "PUT", headers: { ...(key ? { Authorization: "Bearer " + key } : {}), ...extra },
                                                           body: typeof body === "string" ? body : JSON.stringify(body) }), e);
const files = (over = {}) => ({ files: { "index.html": { body: "<h1>board</h1>", etag }, "state.json": { body: '{"now":1}', etag }, "js/base.js": { body: "1", etag }, ...over } });

test("ログインが無ければ、何も見せない", async () => {
  const e = env();
  await put(e, files());
  for (const path of ["/", "/index.html", "/state.json", "/js/base.js", "/nothing.html"]) {
    const r = await get(e, path);
    assert.equal(r.status, 401, path);
    assert.ok(!(await r.text()).includes("board"));
  }
});

test("ログインした本人には見せる。読むだけの決まりのヘッダーが付く", async () => {
  const e = env();
  await put(e, files());
  const r = await get(e, "/", await login());
  assert.equal(r.status, 200);
  assert.equal(await r.text(), "<h1>board</h1>");
  assert.match(r.headers.get("Content-Type"), /^text\/html/);
  assert.equal(r.headers.get("Cache-Control"), "private, no-store");
  assert.match(r.headers.get("Content-Security-Policy"), /script-src 'self'/);
  assert.match(r.headers.get("X-Robots-Tag"), /noindex/);
  const s = await get(e, "/state.json", await login());
  assert.equal(await s.text(), '{"now":1}');
  assert.match(s.headers.get("Content-Type"), /^application\/json/);
  assert.equal((await get(e, "/js/base.js", await login())).status, 200);
  assert.equal((await get(e, "/", await login(), "HEAD")).status, 200);
});

test("ほかの人・ほかのアプリ・切れたログイン・にせの署名は通さない", async () => {
  const e = env();
  await put(e, files());
  assert.equal((await get(e, "/", await login({ email: "someone@example.test" }))).status, 403);
  assert.equal((await get(e, "/", await login({ aud: "b".repeat(64) }))).status, 401);
  assert.equal((await get(e, "/", await login({ iss: "https://evil.example.test" }))).status, 401);
  assert.equal((await get(e, "/", await login({ exp: "-1m" }))).status, 401);
  assert.equal((await get(e, "/", await login({ key: other.privateKey }))).status, 401);
  assert.equal((await get(e, "/", { "Cf-Access-Jwt-Assertion": "x.y.z" })).status, 401);
  assert.equal((await get(e, "/", await login({ email: "" }))).status, 401);
});

test("設定が欠けているときは、閉じる", async () => {
  const hdr = await login();
  for (const over of [{ ACCESS_AUD: "" }, { ACCESS_TEAM_DOMAIN: "" }]) {
    const e = env(over);
    await put(e, files());
    assert.equal((await get(e, "/", hdr)).status, 401, JSON.stringify(over));
  }
  const e = env({ ALLOWED_EMAILS: "" });
  await put(e, files());
  assert.equal((await get(e, "/", hdr)).status, 403);
  // 本番では、テスト用の鍵は使わない（本物の発行元へ取りに行き、取れなければ通さない）
  const prod = env({ ENVIRONMENT: "production", ACCESS_TEAM_DOMAIN: "access.invalid" });
  assert.equal((await get(prod, "/", await login({ iss: "https://access.invalid" }))).status, 401);
});

test("送る側：秘密の値が合わなければ受け取らない", async () => {
  const e = env();
  assert.equal((await put(e, files(), "")).status, 403);
  assert.equal((await put(e, files(), "wrong")).status, 403);
  assert.equal((await put(e, files(), KEY + "x")).status, 403);
  assert.equal(e.BOARD.m.size, 0);
  assert.equal((await put(env({ PUSH_KEY: "" }), files(), "")).status, 403);
  assert.equal((await put(env({ PUSH_KEY: "short" }), files(), "short")).status, 403);
  assert.equal((await put(e, files(), KEY, await login())).status, 200);  // ログインは要らないが、あっても同じ
  assert.equal((await put(e, files())).status, 200);
  assert.deepEqual([...e.BOARD.m.keys()].sort(), ["f:index.html", "f:js/base.js", "f:state.json"]);
  assert.equal((await get(e, "/push", await login())).status, 405);
});

test("送る側：おかしな名前・形・大きさは受け取らない", async () => {
  const e = env();
  for (const name of ["../secret.json", "a/b/c.js", "x.exe", "/abs.html", "f:state.json", "UPPER.html", "js/..%2Fx.js", ""]) {
    assert.equal((await put(e, { files: { [name]: { body: "x", etag } } })).status, 400, name);
  }
  assert.equal((await put(e, { files: { "a.html": { body: 1, etag } } })).status, 400);
  assert.equal((await put(e, { files: { "a.html": { body: "x", etag: "zz" } } })).status, 400);
  assert.equal((await put(e, { files: {} })).status, 400);
  assert.equal((await put(e, { files: [] })).status, 400);
  assert.equal((await put(e, "not json")).status, 400);
  assert.equal((await put(e, { files: { "a.html": { body: "x".repeat(9 * 1024 * 1024), etag } } })).status, 413);
  assert.equal((await put(e, files(), KEY, { "Content-Length": String(99 * 1024 * 1024) })).status, 413);
  assert.equal(e.BOARD.m.size, 0);
});

test("見る側：無いもの・おかしな道・書き込みは断る。変わっていなければ 304", async () => {
  const e = env();
  await put(e, files());
  const hdr = await login();
  for (const path of ["/nothing.html", "/a/b/c.js", "/js/%2e%2e%2fsecret.json", "/f:state.json", "/state.json.bak", "/%E0%A4%A", "/js/"]) {
    assert.equal((await get(e, path, hdr)).status, 404, path);
  }
  // 「..」は、URL の決まりで先に畳まれる（/../state.json は /state.json）。置いたファイルの外へは出られない
  assert.equal(await (await get(e, "/%2e%2e/state.json", hdr)).text(), '{"now":1}');
  for (const method of ["POST", "PUT", "DELETE", "PATCH"]) assert.equal((await get(e, "/state.json", hdr, method)).status, 405, method);
  const first = await get(e, "/state.json", hdr);
  assert.equal(first.headers.get("ETag"), `"${etag}"`);
  const again = await get(e, "/state.json", { ...hdr, "If-None-Match": `"${etag}"` });
  assert.equal(again.status, 304);
  assert.equal(await again.text(), "");
  assert.equal((await get(env(), "/", hdr)).status, 404);  // まだ届いていない
});

test("コネクターの入口（/mcp）：ページと同じログインが要る。読むだけ", async () => {
  const e = env();
  await put(e, files({ "state.json": { body: JSON.stringify({ now: 1798516743, tz_offset: 32400, sessions: [{ session_id: "a1", lane: "you", title: "資料の登録" }], tasks: [] }), etag } }));
  const post = (headers = {}, body = { jsonrpc: "2.0", id: 1, method: "tools/list" }, method = "POST") =>
    worker.fetch(new Request("https://board.example.test/mcp", { method, headers: { ...(method === "POST" ? { "Content-Type": "application/json" } : {}), ...headers },
                                                                  body: method === "POST" ? JSON.stringify(body) : undefined }), e);
  const none = await post();
  assert.equal(none.status, 401);
  assert.ok(!(await none.text()).includes("board_read"));
  assert.equal((await post(await login({ email: "stranger@example.test" }))).status, 403);
  assert.equal((await post(await login({ aud: "b".repeat(64) }))).status, 401);
  assert.equal((await post({ Authorization: "Bearer " + KEY })).status, 401);          // 送る側の秘密の値では、読めない
  const ok = await post(await login());
  assert.equal(ok.status, 200);
  assert.equal(ok.headers.get("Cache-Control"), "private, no-store");
  assert.deepEqual((await ok.json()).result.tools.map((t) => t.name), ["board_read", "board_overview"]);
  const call = async (name, args) => (await (await post(await login(), { jsonrpc: "2.0", id: 2, method: "tools/call", params: { name, arguments: args } })).json()).result;
  const part = JSON.parse((await call("board_read", { part: 0 })).content[0].text);
  assert.deepEqual([part.etag, part.parts, JSON.parse(part.text).sessions[0].title], [etag, 1, "資料の登録"]);
  assert.match((await call("board_overview", {})).content[0].text, /資料の登録/);
  assert.equal((await post({ ...(await login()), Origin: "https://evil.example.test" })).status, 403);   // ほかのページからは呼べない
  assert.equal((await post({ ...(await login()), Origin: "https://board.example.test" })).status, 200);
  assert.equal((await post({ ...(await login()), "Content-Type": "text/plain" })).status, 415);
  assert.equal((await post(await login(), null, "GET")).status, 405);
  assert.equal((await post(await login(), null, "DELETE")).status, 405);
  assert.equal((await post({ ...(await login()), "Content-Length": "999999" })).status, 413);
});
