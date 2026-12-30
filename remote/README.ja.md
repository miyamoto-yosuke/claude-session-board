# 写し（スマホから見る。Cloudflare に置く）

[English](README.md)

これは任意です。ボードは、これが無くても動きます。

ボードの**読むだけの写し**を Cloudflare に置き、スマホや別の PC から見られるようにします。
PC は送るだけで、外から PC へ入る道は作りません。

```
PC（ボード） ──PUT /push・秘密の値──▶  Worker と KV  ◀──Cloudflare Access のログイン──  スマホ
  127.0.0.1 のまま                    （自分のアカウント）                              （読むだけ）
```

## 先に決めること

- **PC の外に出るもの：** セッションごとに、名前、プロジェクトの名前、最後に送った指示、Claude の最新の応答、
  聞かれていること。タスクの文。定期タスクの題と説明。デスクトップアプリが持っていれば、claude.ai でその
  セッションを開くリンクと、いまスマホから使えるかどうか。フォルダーの場所と、いま動かしている道具の様子は送りません。置き場は、*自分の*
  Cloudflare のアカウントの KV です。
- **読める人：** Cloudflare Access のログインを通り、*かつ* 自分で挙げたメールアドレスに入っている人だけです。
  扱っている仕事の中身からみて、それでも外に置けないなら、入れないでください。
- **要るもの：** ドメインを置いてある Cloudflare のアカウント、そのアカウントの Cloudflare Zero Trust（Access）、
  Node.js（`wrangler` のため）。

## 写しを守っているもの

知っておくと、うっかり外してしまうのを防げます。

1. **Cloudflare Access** が、ホスト名の手前に立ちます。ログインしなければ、ページは出ません。
2. **Worker も、自分でログインを確かめ直します。** Access のトークンの署名・発行元・宛先（AUD）・期限を確かめ、
   そのうえでメールアドレスを `ALLOWED_EMAILS` と照らします。`ACCESS_AUD` か `ALLOWED_EMAILS` が空のあいだは、
   だれにも何も見せません。
3. **データを受け取るのは `/push` だけ**で、長い乱数の秘密の値（`PUSH_KEY`）が要ります。
   `workers.dev` の側のほかの場所も、ログインが無ければ何も返しません。
4. **見る側は読むだけです。** ページへの `GET`・`HEAD` のほかは断ります。
5. **PC には何も届きません。** ボードは `127.0.0.1` で待ち受けたままで、トンネルも使いません。

## 入れ方

とくに断りがなければ、`remote/worker` で実行します。

**1. 入れて、ログインする**

```sh
cd remote/worker
npm install
npx wrangler login
```

**2. KV を作る**

```sh
npx wrangler kv namespace create session-board
```

出てきた `id` を控えます。

**3. 設定を書く**

```sh
cp wrangler.example.jsonc wrangler.jsonc
```

★の付いた値を埋めます。

| 値 | 入れるもの |
|---|---|
| `routes[0].pattern` | 開くときのホスト名。例 `board.example.com`（自分の Cloudflare のアカウントにあるドメイン） |
| `kv_namespaces[0].id` | 手順 2 の id |
| `ACCESS_TEAM_DOMAIN` | Zero Trust のチームのドメイン。例 `your-team.cloudflareaccess.com` |
| `ALLOWED_EMAILS` | 自分のメールアドレス（複数ならカンマ区切り） |
| `ACCESS_AUD` | いまは空のまま |

`wrangler.jsonc` は `.gitignore` に入っています。公開するリポジトリに入れないでください。

**4. デプロイする（まだ閉じたまま）**

```sh
npx wrangler deploy
```

出てきた `workers.dev` のアドレスを控えます。`ACCESS_AUD` が空なので、この時点では、だれにも何も見せません。

**5. Access のアプリを作る**（Cloudflare の管理画面）

Cloudflare の説明
「[self-hosted public application](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/)」
のとおりに作ります。

- 公開ホスト名：手順 3 のホスト名。
- ポリシー：アクションは **Allow**、含める条件は **Emails** で、自分のアドレスだけ。
- *Bypass* のポリシーや「Everyone」の条件は**付けない**。公開する道（public path overrides）も足さない。
- セッションの長さ：好みで（Access は最長 1 か月まで）。

**6. Worker に、どのアプリのものかを教える**

アプリの **Application Audience (AUD) Tag**
（[見つけ方](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/#get-your-aud-tag)）
を `wrangler.jsonc` の `ACCESS_AUD` に入れて、もう一度デプロイします。

```sh
npx wrangler deploy
```

**7. 送るための鍵を作る**（リポジトリのいちばん上で）

```sh
python3 remote/setup_key.py https://session-board.<自分のサブドメイン>.workers.dev/push
```

乱数の鍵を作り、Worker の秘密の値 `PUSH_KEY` に登録し、PC の `~/.claude/status/board_remote.json` に書きます。
鍵は画面に出しません。このファイルには鍵が入っています。git に入れたり、共有の場所に写したりしないでください。

**8. 送り始める**

```sh
python3 restart.py
```

手で 1 回だけ送って結果を見るには：`python3 remote_push.py --once`

**9. 開く**

スマホでホスト名を開いて、ログインします。

## 閉じていることを確かめる

入れたあとに 1 回、Access の設定を変えたあとにもう 1 回、確かめます。

| 試すこと | こうなるはず |
|---|---|
| シークレットウィンドウでホスト名を開く | Access のログイン画面 |
| `curl -i https://session-board.<自分のサブドメイン>.workers.dev/` | `401` |
| `curl -i -X PUT https://session-board.<自分のサブドメイン>.workers.dev/push` | `403` |
| 一覧に無いアドレスでログインする | 断られる |

同じことは、Worker のテストでも確かめています（`remote/worker` で `npm test`）。

## 特定のセッションやタスクを伏せる

ログインの内側でも、外に置かないほうがよいものがあります。

- `snapshot/exclude.json`（と、git に入らない `~/.claude/status/snapshot_exclude.json`）に、伏せるものを挙げます。
  `sessions`（セッションの ID）、`tasks`（タスクの番号）、`autotasks`（定期タスクの ID）。行は残るので、
  セッションが待っていることには気づけますが、文は置き換わります。名前も伏せるときは、`names` にセッションの ID を入れます。
- 鍵やパスワードに見える文字列は、自動で伏せ字にします。これは念のための網で、保証ではありません。
  秘密を守る手段として当てにしないでください。

## ふだんの動き

- ボードは、変化があると送ります（最短 2 分おき）。変化がなくても 10 分ごとに送ります（ページが「PC は動いている」と
  分かるように）。ページは 1 分ごとに読み直します。
- 写しが 30 分より古いと、ページに「PC かボードが止まっているかもしれません」と出ます。
- KV の無料プランは、書き込みが 1 日 1,000 回までです
  （[上限](https://developers.cloudflare.com/kv/platform/limits/)）。既定の設定は、これに収まります。
  送る回数を減らすには、`board_remote.json` に `"min_gap": 300`（秒）を足します。
- 送れなかったときの記録は `~/.claude/status/remote_push.log` にあります。

## うまくいかないとき

| 起きること | ありそうな原因 |
|---|---|
| ログインしたのに `401` | `ACCESS_AUD` か `ACCESS_TEAM_DOMAIN` が Access のアプリと合っていない。または、デプロイし直していない |
| `403`「権限がありません」 | Access は通ったが、アドレスが `ALLOWED_EMAILS` に無い |
| ページが新しくならない | ボードを再起動していない。または `board_remote.json` が無い（`python3 remote_push.py --once` で確かめる） |
| `--once` が HTTP 403 と出る | PC と Worker の鍵が違う（`remote/setup_key.py` をやり直す） |

## 鍵を替える・やめる

- **鍵を替える：** `remote/setup_key.py` をやり直して、ボードを再起動します。前の鍵は使えなくなります。
  ファイルを写されたかもしれないとき、PC を失くしたときは、替えてください。
- **送るのをやめる：** `~/.claude/status/board_remote.json` を消して、ボードを再起動します。
- **ぜんぶ片付ける：** `npx wrangler delete`、次に `npx wrangler kv namespace delete --namespace-id <id>`、
  最後に管理画面で Access のアプリを消します。

## MCP の入口

Worker は `POST /mcp` にも答えます（読むだけの道具が 2 つ。同じログインの内側）。MCP のクライアントから写しを読むためのものです。
Access 越しに MCP のクライアントをつなぐには、Access のアプリに OAuth の設定を足す必要があります。ここでは扱いません。
