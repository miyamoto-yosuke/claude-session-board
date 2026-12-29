// セッションボードの写しを配る Worker。
// - GET：Cloudflare Access のログイン（JWT）を検証し、ALLOWED_EMAILS の人にだけ、KV に置いたファイルを返す。読むだけ
// - PUT /push：PC のボードが、変わったファイルを送る。秘密の値 PUSH_KEY で確かめる
// - POST /mcp：コネクター（MCP）の入口。GET と同じログインの確認を通った人にだけ、写しを読ませる。読むだけ（中身は mcp.js）
// 設定が欠けているときは、だれにも見せない・受け取らない（閉じる側に倒す）
import { timingSafeEqual } from "node:crypto";
import { createLocalJWKSet, createRemoteJWKSet, jwtVerify } from "jose";
import { handleMcp } from "./mcp.js";

const MAX_PUSH = 8 * 1024 * 1024;  // 1回に受け取る量の上限（写しの一式は 1MB に満たない）
const MAX_FILES = 40;
const PATH_OK = /^(?:[a-z0-9_-]+\/)?[a-z0-9_.-]+\.(html|css|js|json)$/;
const TYPES = {
  html: "text/html; charset=utf-8",
  css: "text/css; charset=utf-8",
  js: "text/javascript; charset=utf-8",
  json: "application/json; charset=utf-8",
};
const SECURITY = {
  "Cache-Control": "private, no-store",
  "X-Robots-Tag": "noindex, nofollow, noarchive",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
  // ページは、自分のファイルだけを読む。外へは「開く」のリンク（claude.ai）で出るだけ
  "Content-Security-Policy":
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; " +
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
};

const text = (body, status, extra = {}) =>
  new Response(body, { status, headers: { "Content-Type": "text/plain; charset=utf-8", ...SECURITY, ...extra } });
const log = (message, more = {}) => console.log(JSON.stringify({ message, ...more }));

// 発行元ごとの公開鍵（リクエストをまたいで持ってよいのは、これだけ）
const jwksCache = new Map();

function keysFor(env, issuer) {
  if (env.ENVIRONMENT === "test" && env.TEST_ACCESS_JWKS) return createLocalJWKSet(JSON.parse(env.TEST_ACCESS_JWKS));
  let keys = jwksCache.get(issuer);
  if (!keys) {
    keys = createRemoteJWKSet(new URL(`${issuer}/cdn-cgi/access/certs`));
    jwksCache.set(issuer, keys);
  }
  return keys;
}

/** Access のログインを確かめる。→ メールアドレス（小文字）。確かめられなければ null */
export async function loginEmail(request, env) {
  const token = request.headers.get("Cf-Access-Jwt-Assertion");
  if (!token || !env.ACCESS_AUD || !env.ACCESS_TEAM_DOMAIN) return null;
  const issuer = `https://${env.ACCESS_TEAM_DOMAIN}`;
  try {
    const { payload } = await jwtVerify(token, keysFor(env, issuer), {
      issuer,
      audience: env.ACCESS_AUD,
      algorithms: ["RS256"],
      requiredClaims: ["exp", "iat"],
    });
    return typeof payload.email === "string" && payload.email ? payload.email.toLowerCase() : null;
  } catch {
    return null;
  }
}

const allowed = (env) =>
  String(env.ALLOWED_EMAILS || "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);

/** 秘密の値の比べ方：長さや中身が時間の差に出ないように、ハッシュにしてから比べる */
async function sameSecret(given, expected) {
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([crypto.subtle.digest("SHA-256", enc.encode(given)), crypto.subtle.digest("SHA-256", enc.encode(expected))]);
  return timingSafeEqual(new Uint8Array(a), new Uint8Array(b));
}

/** 本文を、上限つきで読む（上限を超えたら null） */
async function readLimited(request, limit) {
  if (Number(request.headers.get("Content-Length") || 0) > limit) return null;
  if (!request.body) return "";
  const reader = request.body.getReader();
  const chunks = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  const all = new Uint8Array(size);
  let at = 0;
  for (const c of chunks) {
    all.set(c, at);
    at += c.byteLength;
  }
  return new TextDecoder().decode(all);
}

async function push(request, env) {
  const given = (request.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  if (!env.PUSH_KEY || env.PUSH_KEY.length < 32 || !given || !(await sameSecret(given, env.PUSH_KEY))) return text("forbidden", 403);
  const raw = await readLimited(request, MAX_PUSH);
  if (raw === null) return text("too large", 413);
  let files;
  try {
    files = JSON.parse(raw).files;
  } catch {
    return text("bad json", 400);
  }
  const names = files && typeof files === "object" && !Array.isArray(files) ? Object.keys(files) : [];
  if (!names.length || names.length > MAX_FILES) return text("bad files", 400);
  for (const name of names) {
    const f = files[name];
    if (!PATH_OK.test(name) || !f || typeof f.body !== "string" || typeof f.etag !== "string" || !/^[0-9a-f]{16,64}$/.test(f.etag)) {
      return text("bad file: " + name.slice(0, 60), 400);
    }
  }
  await Promise.all(names.map((name) => env.BOARD.put("f:" + name, files[name].body, { metadata: { etag: files[name].etag } })));
  log("push", { files: names.length, bytes: raw.length });
  return Response.json({ ok: true, stored: names }, { headers: SECURITY });
}

/** ログインと、見てよい人かを確かめる。だめなら、返す Response。よければ null */
async function gate(request, env) {
  const email = await loginEmail(request, env);
  if (!email) return text("ログインが確認できません。ページを開き直してください。", 401);
  if (!allowed(env).includes(email)) {
    log("denied", { email });
    return text("このページを見る権限がありません。", 403);
  }
  return null;
}

/** コネクターの入口。ログインの確認は、ページと同じ（Access が付ける JWT）。ブラウザーのほかのページからは呼ばせない */
async function mcp(request, env, url) {
  const stop = await gate(request, env);
  if (stop) return stop;
  if (request.method !== "POST") return text("method not allowed", 405, { Allow: "POST" });
  const origin = request.headers.get("Origin");
  if (origin && origin !== url.origin) return text("forbidden", 403);
  if (!/^application\/json\b/i.test(request.headers.get("Content-Type") || "")) return text("unsupported media type", 415);
  return handleMcp(request, env, SECURITY, readLimited);
}

async function serve(request, env, url) {
  const stop = await gate(request, env);
  if (stop) return stop;
  let name;
  try {
    name = decodeURIComponent(url.pathname).replace(/^\/+/, "") || "index.html";
  } catch {
    return text("not found", 404);
  }
  const m = PATH_OK.exec(name);
  if (!m) return text("not found", 404);
  const { value, metadata } = await env.BOARD.getWithMetadata("f:" + name, { type: "stream" });
  if (value === null) {
    return text(name === "index.html" ? "まだ、写しが届いていません。PC のボードが動いているかを確かめてください。" : "not found", 404);
  }
  const etag = metadata && metadata.etag ? `"${metadata.etag}"` : null;
  const headers = { "Content-Type": TYPES[m[1]], ...SECURITY, ...(etag ? { ETag: etag } : {}) };
  if (etag && request.headers.get("If-None-Match") === etag) {
    await value.cancel();
    return new Response(null, { status: 304, headers });
  }
  return new Response(request.method === "HEAD" ? null : value, { headers });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    try {
      if (url.pathname === "/push") return request.method === "PUT" ? await push(request, env) : text("method not allowed", 405, { Allow: "PUT" });
      if (url.pathname === "/mcp") return await mcp(request, env, url);
      if (request.method !== "GET" && request.method !== "HEAD") return text("method not allowed", 405, { Allow: "GET, HEAD" });
      return await serve(request, env, url);
    } catch (err) {
      console.error(JSON.stringify({ message: "unhandled error", error: err instanceof Error ? err.message : String(err), path: url.pathname }));
      return text("internal error", 500);
    }
  },
};
