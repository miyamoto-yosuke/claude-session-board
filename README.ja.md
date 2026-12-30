# セッションボード（Claude Code 用）

この PC で動いている Claude Code のセッションが、いま何をしているか（実行中・許可待ち・完了してあなたの番・終了）を
1 枚で見るための、手元だけで動くボードです。横に「次にやること」のメモを置けます。

English: [README.md](README.md)

![見本のデータを入れたボード](images/board.ja.png)

*作りものの見本を入れた画面です（[入れずに試す](#入れずに試す)）。*

> **いまの状態。** 1 人が毎日使っている道具を、役に立つかもしれないので公開したものです。画面・通知・コマンドの文は、日本語と英語があります（[言葉](#言葉)）。
> Windows で作っています。Linux では、テストと「フック → 起動 → 再起動」の一連が通ることを確かめました。
> macOS は、実機で 1 回確かめました（macOS 26・Python 3.14。入れる・起動・再起動・通知・セッションの名前が動きました）。

## できること

- **全部のセッションを 1 枚で。** だれの番かで分けて出します：あなたの番（完了・質問・許可待ち）、Claude の番（実行中・裏で作業中）、済み。
- **その場で変わる。** Claude Code のフックが状態の変化を記録し、画面は開いたままで更新されます。
- **次にやること。** タスクの欄（今やる・あとで・セッションごと）。星、期限、ドラッグで並べ替え。
  どのセッションからでも、Claude が `nexttask.py` でタスクを足せます。
- **通知。** セッションがあなたを待つと知らせます（Windows は通知領域のアイコン、macOS は `osascript`、Linux は `notify-send`）。
- **自動タスク。** Claude のデスクトップアプリのスケジュール実行を、前回の結果つきで並べます。
- **開く。** 行の「開く」で、Claude のデスクトップアプリがそのセッションに切り替わります（アプリ自身のセッションのリンク
  `claude://…` を、ボードがアプリに渡します。Windows で確認。macOS は、リンクが通じることだけ確認）。アプリが知らないセッションと、スマホ用の写しでは、
  代わりに claude.ai のページを開きます（アプリが Remote Control につないだセッションだけ）。
- **検索**、案件ごとのまとめ、「何を求めているか」の 1 行、古いタスクを片付ける「整理」タブ。
- **任意（はじめは無効）：** スマホから見る読むだけの写し（Cloudflare Worker ＋ Cloudflare Access。`remote/`）、デスクトップアプリのパネル（`mod/`）。

データは手元だけに置きます（`~/.claude/status/board.db`）。写しを自分で設定しないかぎり、どこにも送りません。

## 入れずに試す

```sh
git clone https://github.com/miyamoto-yosuke/claude-session-board.git
cd claude-session-board
python3 tools/demo.py     # Windows は py -3 tools/demo.py
```

作りもののセッションとタスクを入れた別のボードが、ポート 4778 で立ち上がり、ブラウザーで開きます。
自分のセッションは読みません。`~/.claude/settings.json` にも触りません。データは一時フォルダに置き、Ctrl+C で止めると消します。
動いている 2 つのセッションは少しずつ進むので、画面がその場で変わる様子を見られます。このページの画像は、この方法で撮りました。

幅の狭いウィンドウ（スマホ）では、同じボードが 1 列になります。

<img src="images/board-narrow.ja.png" width="340" alt="幅の狭いウィンドウでのボード">

## 必要なもの

- Claude Code
- Python 3.9 以上（標準の機能だけ。`pip install` は要りません。3.10・3.12・3.14 で確かめています）
- git（サーバーはコミット済みの画面を出します。編集の途中のものが、動いているボードに出ないようにするためです）

## 入れ方

```sh
git clone https://github.com/miyamoto-yosuke/claude-session-board.git ~/.claude/session-board
cd ~/.claude/session-board
python3 install.py        # Windows は py -3 install.py
```

`install.py` が、`~/.claude/settings.json` にボードのフックを足します（先に、日時つきのバックアップを作ります）。
以後、Claude Code のセッションが始まると、ボードは自分で起動します。

開くとき：

```sh
python3 start.py          # 動いていなければ起動して、http://127.0.0.1:4777/ を開く
```

Windows は `start-board.cmd`、macOS は `start-board.command` のダブルクリックでも開けます。

知っておくとよいこと：

- **macOS のはじめての起動**で、以前は「ローカルネットワーク」の許可を求める表示が出て、答えるまでサーバーが
  待ち受けを始めませんでした。原因だった DNS の問い合わせは、やめてあります（この許可を切にしても動きます）。それでも表示が出る環境では、
  `start.py` が最長 1 分待ち、途中で「許可の表示を確かめてください」と出します。
- **入れた直後からカードが出ます。** フックを入れる前に動いていたセッションも、Claude Code の最近のログから読んで
  「推定」として出すためです。
- **フックは、`install.py` を動かした Python の場所を覚えます。** その Python を消したり入れ替えたりしたら、
  `python3 install.py` をもう一度実行してください（PATH の `python3` が同じ Python を指しているときは、
  Homebrew の `python@3.14` のような版つきの場所ではなく、そちらの変わらない場所を使います）。

Claude にタスクを足してもらうには、`~/.claude/CLAUDE.md` に次のように書いておきます。

```
「ネクストタスクに〇〇を追加して」と頼まれたら、次を実行する:
python3 ~/.claude/session-board/nexttask.py add "〇〇"
```

## やめるとき

```sh
python3 install.py --uninstall     # このボードのフックだけを外す
```

そのあと、フォルダを消します。データも要らなければ `~/.claude/status/` を消します。

## 設定

| 環境変数 | 意味 | はじめの値 |
|---|---|---|
| `SESSION_BOARD_PORT` | サーバーのポート | `4777` |
| `SESSION_BOARD_DIR` | データベースと記録の置き場 | `~/.claude/status` |
| `SESSION_BOARD_APP_DATA` | デスクトップアプリのデータの置き場（自動で見つからないとき） | OS ごと |
| `SESSION_BOARD_SKIP` | ボードに出したくないセッションで設定する | なし |
| `SESSION_BOARD_LANG` | 言葉。`ja` か `en`（[言葉](#言葉)） | OS に合わせる |

デスクトップアプリのデータは、Windows は `%LOCALAPPDATA%\Claude-Data\*` と `%APPDATA%\Claude`、
macOS は `~/Library/Application Support/Claude`、Linux は `~/.config/Claude` を探します。読むだけです
（セッションの名前、セッションを開くリンク、スケジュール実行）。見つからなくても、フックだけでボードは動きます。

## つくり

| ファイル | 役割 |
|---|---|
| `hook.py` | フックから呼ばれ、状態の変化を記録する。セッションを待たせず、失敗させない |
| `server.py` | サーバー（Python 標準ライブラリのみ。`127.0.0.1` だけで待ち受ける） |
| `board.html`・`board.css`・`js/` | 画面 |
| `placing.py` | どの区画に出すかを決める、ただ 1 つの場所 |
| `osdep.py` | Windows・macOS・Linux で違うところ |
| `nexttask.py` | コマンドからタスクを足す・見る・完了にする |
| `install.py` | フックの登録と解除 |
| `start.py`・`restart.py` | 起動して開く／Python を直したあとの入れ直し |
| `check.py`・`tests/` | コミットの前の検査（`python3 check.py`） |
| `snapshot/`・`remote_push.py`・`remote/` | 任意：Cloudflare に置く読むだけの写し |
| `mod/` | 任意：デスクトップアプリのパネル |

サーバーは自分の PC の中だけで待ち受け、ログインはありません。この PC であなたとしてプログラムを動かせる人は、ボードを読めます。
ポートをネットワークに出さないでください。

## 言葉

ボードの文は、日本語か英語です。どちらにするかは PC ごとに 1 つで、次の順に決まります。

1. 環境変数 `SESSION_BOARD_LANG`（`ja` か `en`）
2. ファイル `~/.claude/status/board_lang`（中身は `ja` か `en` の 1 語）
3. OS の表示の言葉（日本語なら `ja`、ほかは `en`）

自分で決めるときは、ファイルを書いてボードを再起動します（フックもサーバーも、このファイルを読みます）。

```sh
echo en > ~/.claude/status/board_lang
python3 restart.py
```

- ブラウザーごとではなく、PC ごとです。カードの見出し・通知・「整理」の理由はサーバーとフックが作るので、
  ブラウザーごとに決めると、1 つの画面に 2 つの言葉が混ざるためです。スマホ用の写しも同じ言葉になります。
- 切り替える前に記録された文（カードの最後の 1 行など）は、記録したときの言葉のままです。
- 応答の 1 行要約はモデルが書きます。ボードの言葉で答えるように頼んでいます。
- 日本語だけのもの：デスクトップアプリのパネル（`mod/`）とその短い一覧、検査の出力、記録、コードのコメント。
  macOS の言葉の見分けは書いてありますが、実機では確かめていません。

日本語が正本です。コードでは、日本語の文を `T("…")`（Python）か `tr("…")`・`` tr`…` ``（画面のスクリプト）で囲み、
英語は `lang_en.py`・`js/en.js` から引きます。囲んだ文に英語が無いとき、画面に出る日本語を囲んでいないとき、
使っていない英語が残っているときは、`python3 check.py` が止めます。

## 直すとき

```sh
python3 dev_board.py      # 試し用のボード（4778番）。編集中のファイルを、データの写しで見る
python3 check.py          # 文法・画面のスクリプト・テスト。コミットの前にも自動で動く
git commit                # 動いているボードは、コミット済みの画面を出す。画面の直しは、コミットで反映される
python3 restart.py        # Python を直したときだけ
```

デスクトップアプリのパネルは試しの機能です。`~/.claude/settings.json` の `env` で、環境変数 `CLAUDE_CODE_PLUGIN_DIRS` に
`mod` フォルダを指定すると読み込まれます。

いまの限界：macOS と Linux では、通知は出ますが、件数つきのアイコンはありません。通知を押してもボードは開きません。
macOS の通知は `osascript` で出すので、出どころは「スクリプトエディタ」になります（スクリプトエディタの通知を切っていると出ません）。
Claude のデスクトップアプリも通知を出す設定だと、同じ知らせが 2 つ並びます。
デスクトップアプリのパネル（`mod/`）は、ポートが 4777 の前提です。

## 写し（スマホから見る。Cloudflare に置く）

`remote/worker` は、ボードの最新の写しを KV に置き、Cloudflare Access の内側で見せる Worker です。
`remote_push.py` が、PC から変化を送ります（PC から外へ送るだけで、外から PC へ入る道は作りません）。
写しには、セッションの名前・指示・応答・タスクの文が入ります。必ず Access の内側に置き、自分のメールアドレスだけを許可してください。

**順を追った入れ方、写しを守っているもの、閉じていることの確かめ方は、[remote/README.ja.md](remote/README.ja.md) にあります。**

## 参加について

Issue と Pull Request は歓迎します。ただ、1 人の使い方に合わせて空いた時間で直しているので、返事が遅いことや、
取り入れられないことがあります。

## ライセンス

MIT（[LICENSE](LICENSE)）。

Anthropic とは関係のない、個人のプロジェクトです。「Claude」「Claude Code」は Anthropic の商標です。
