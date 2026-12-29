// 手元で確かめるための道具（本番では使わない）。
// 1. テスト用の鍵を作り、.dev.vars に書く（wrangler dev が読む。git に入れない）
// 2. 8788 番で待ち、Access の代わりにログインの印（JWT）を付けて、wrangler dev（8787 番）へ渡す
// 使い方： node test/dev-proxy.mjs  →  別の窓で npx wrangler dev --port 8787  →  http://127.0.0.1:8788/
import { writeFileSync } from "node:fs";
import http from "node:http";
import { exportJWK, generateKeyPair, SignJWT } from "jose";

const TEAM = "dev.example.test", AUD = "d".repeat(64), ME = "dev@example.test", KEY = "dev-" + "k".repeat(40);
const pair = await generateKeyPair("RS256");
const jwk = { ...(await exportJWK(pair.publicKey)), kid: "dev", alg: "RS256", use: "sig" };
writeFileSync(new URL("../.dev.vars", import.meta.url), [
  "ENVIRONMENT=test", `TEST_ACCESS_JWKS=${JSON.stringify({ keys: [jwk] })}`, `ACCESS_TEAM_DOMAIN=${TEAM}`, `ACCESS_AUD=${AUD}`,
  `ALLOWED_EMAILS=${ME}`, `PUSH_KEY=${KEY}`, ""].join("\n"));

http.createServer(async (req, res) => {
  const headers = { ...req.headers, host: "127.0.0.1:8787" };
  if (!req.url.startsWith("/nologin/")) {
    headers["cf-access-jwt-assertion"] = await new SignJWT({ email: ME }).setProtectedHeader({ alg: "RS256", kid: "dev" })
      .setIssuer(`https://${TEAM}`).setAudience(AUD).setIssuedAt().setExpirationTime("5m").sign(pair.privateKey);
  }
  const up = http.request({ host: "127.0.0.1", port: 8787, method: req.method, path: req.url.replace(/^\/nologin/, ""), headers }, (r) => {
    res.writeHead(r.statusCode, r.headers);
    r.pipe(res);
  });
  up.on("error", () => { res.writeHead(502); res.end("wrangler dev が動いていません"); });
  req.pipe(up);
}).listen(8788, "127.0.0.1", () => console.log("http://127.0.0.1:8788/ （ログインの印つき）"));
