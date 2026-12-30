# A read-only copy for your phone (Cloudflare)

[日本語](README.ja.md)

This is optional. The board works without it.

It puts a **read-only copy** of your board on Cloudflare so you can look at it from a phone or another
computer. Your machine only sends; nothing connects in to it.

```
your machine (board)  ──PUT /push, secret key──▶  Worker + KV  ◀──Cloudflare Access login──  your phone
        127.0.0.1 only                             (your account)                            (read only)
```

## Decide first

- **What leaves your machine:** for each session its name, project name, your latest prompt, Claude's latest
  reply and what it is asking; the text of your tasks; the titles and descriptions of your scheduled tasks; and,
  where the desktop app has one, the link that opens the session on claude.ai and whether the session can be
  used from your phone right now. Folder paths and the current
  tool activity are not sent. It is stored in a KV namespace in *your* Cloudflare account.
- **Who can read it:** only people who pass the Cloudflare Access login *and* are on your own list of email
  addresses. If that is not acceptable for what you work on, do not set this up.
- **What you need:** a Cloudflare account with a domain on it, Cloudflare Zero Trust (Access) turned on for that
  account, and Node.js (for `wrangler`).

## What protects the copy

Knowing this helps you avoid undoing it by accident.

1. **Cloudflare Access** sits in front of the hostname. No login, no page.
2. **The Worker checks the login again by itself** — the signature, issuer, audience (AUD) and expiry of the
   Access token, and then the email address against `ALLOWED_EMAILS`. While `ACCESS_AUD` or `ALLOWED_EMAILS` is
   empty, it shows nothing to anybody.
3. **Only `/push` accepts data**, and only with a long random secret (`PUSH_KEY`). Everything else on the
   `workers.dev` address also requires the login.
4. **Viewing is read-only.** Anything other than `GET`/`HEAD` on a page is refused.
5. **Nothing reaches your machine.** The board keeps listening on `127.0.0.1` only; no tunnel is involved.

## Set it up

Run the commands in `remote/worker` unless noted.

**1. Install and sign in**

```sh
cd remote/worker
npm install
npx wrangler login
```

**2. Create the KV namespace**

```sh
npx wrangler kv namespace create session-board
```

Keep the `id` it prints.

**3. Write your configuration**

```sh
cp wrangler.example.jsonc wrangler.jsonc
```

Fill in the values marked ★:

| Value | What to put |
|---|---|
| `routes[0].pattern` | The hostname you will open, e.g. `board.example.com` (a domain on your Cloudflare account) |
| `kv_namespaces[0].id` | The id from step 2 |
| `ACCESS_TEAM_DOMAIN` | Your Zero Trust team domain, e.g. `your-team.cloudflareaccess.com` |
| `ALLOWED_EMAILS` | Your own email address(es), comma separated |
| `ACCESS_AUD` | Leave empty for now |

`wrangler.jsonc` is in `.gitignore`. Keep it out of any repository you publish.

**4. Deploy (still closed)**

```sh
npx wrangler deploy
```

Note the `workers.dev` address it prints. Because `ACCESS_AUD` is empty, nobody is shown anything yet.

**5. Create the Access application** (Cloudflare dashboard)

Follow Cloudflare's guide for a
[self-hosted public application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/):

- Public hostname: the hostname from step 3.
- Policy: action **Allow**, include **Emails** — your own address(es) only.
- Do **not** add a *Bypass* policy or an "Everyone" rule, and do not add public path overrides.
- Session duration: as you like (Access allows up to one month).

**6. Tell the Worker which application it belongs to**

Copy the application's **Application Audience (AUD) Tag**
([where to find it](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/#get-your-aud-tag))
into `ACCESS_AUD` in `wrangler.jsonc`, then deploy again:

```sh
npx wrangler deploy
```

**7. Create the push key** (from the repository root)

```sh
python3 remote/setup_key.py https://session-board.<your-subdomain>.workers.dev/push
```

This generates a random key, stores it as the Worker secret `PUSH_KEY`, and writes
`~/.claude/status/board_remote.json` on your machine. The key is never printed. That file holds the key: do not
commit it or copy it anywhere shared.

**8. Start pushing**

```sh
python3 restart.py
```

To send once by hand and see the result: `python3 remote_push.py --once`.

**9. Open it**

Open your hostname on the phone and log in.

## Check that it is closed

Do these once after setting up, and again after changing anything in Access.

| Try | Expected |
|---|---|
| Open the hostname in a private window | The Access login page |
| `curl -i https://session-board.<your-subdomain>.workers.dev/` | `401` |
| `curl -i -X PUT https://session-board.<your-subdomain>.workers.dev/push` | `403` |
| Log in with an address that is not on your list | Refused |

The Worker's own tests cover these cases too: `npm test` in `remote/worker`.

## Hiding particular sessions and tasks

Some things should not leave your machine even behind a login.

- `snapshot/exclude.json` (and `~/.claude/status/snapshot_exclude.json`, which stays out of git) list what to
  mask: `sessions` (session ids), `tasks` (task numbers), `autotasks` (scheduled-task ids). The row stays
  visible, so you still notice that a session is waiting, but its text is replaced. Put a session id in
  `names` to hide its name as well.
- Strings that look like keys or passwords are masked automatically. This is a safety net, not a guarantee —
  do not rely on it for secrets.

## Day to day

- The board pushes when something changes, at most once every 2 minutes, and at least every 10 minutes so
  the page can tell that your machine is alive. The page re-reads once a minute.
- If the copy is more than 30 minutes old, the page says your machine or the board may be stopped.
- KV's free plan allows 1,000 writes a day
  ([limits](https://developers.cloudflare.com/kv/platform/limits/)); the defaults stay under that. To push less
  often, add `"min_gap": 300` (seconds) to `board_remote.json`.
- Failures are logged in `~/.claude/status/remote_push.log`.

## If something is wrong

| What you see | Likely cause |
|---|---|
| `401` after logging in | `ACCESS_AUD` or `ACCESS_TEAM_DOMAIN` does not match the Access application, or you did not redeploy |
| `403`, "no permission" | Your address passed Access but is not in `ALLOWED_EMAILS` |
| The page never updates | The board was not restarted, or `board_remote.json` is missing — try `python3 remote_push.py --once` |
| `--once` reports HTTP 403 | The key on your machine and the Worker differ — run `remote/setup_key.py` again |

## Changing the key, and stopping

- **New key:** run `remote/setup_key.py` again and restart the board. The old key stops working. Do this if
  the file may have been copied, or the machine was lost.
- **Stop pushing:** delete `~/.claude/status/board_remote.json` and restart the board.
- **Remove everything:** `npx wrangler delete`, then `npx wrangler kv namespace delete --namespace-id <id>`, then
  delete the Access application in the dashboard.

## The MCP endpoint

The Worker also answers `POST /mcp` (two read-only tools, behind the same login) so that an MCP client can read
the copy. Connecting an MCP client through Access needs additional OAuth settings on the Access application;
that is not covered here.
