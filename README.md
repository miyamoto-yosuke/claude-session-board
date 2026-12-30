# Session Board for Claude Code

A local dashboard that shows, in one page, what every Claude Code session on your machine is doing —
running, waiting for your permission, finished and waiting for you, or ended — and lets you keep a list
of "next tasks" beside them.

日本語の説明は [README.ja.md](README.ja.md) にあります。

![The board, filled with sample data](images/board.png)

*The board with made-up sample data — see [Try it without installing](#try-it-without-installing).*

> **Status.** This is a personal tool that one person uses every day, published in case it is useful to
> others. The screen, notifications and commands come in English and Japanese ([Language](#language)); code
> comments and logs are in Japanese. It is developed on Windows, the test suite and a full
> hook → server → restart round trip also pass on Linux, and it has been checked once on a real Mac
> (macOS 26, Python 3.14: install, start, restart, notifications and session names all worked). Expect rough edges.

## What it does

- **One page for all sessions.** Sessions are grouped by whose turn it is: *your turn* (finished, asking a
  question, waiting for permission), *Claude's turn* (running, working in the background), and *done*.
- **Live.** Claude Code hooks record each state change; the page updates over server-sent events.
- **Next tasks.** A task panel (now / later / per session), with stars, due dates and drag-and-drop.
  Claude can add tasks for you from any session with `nexttask.py`.
- **Notifications** when a session needs you (Windows tray icon; `osascript` on macOS; `notify-send` on Linux).
- **Scheduled tasks** of the Claude desktop app are listed with their last result.
- **Open.** *Open* on a row switches the Claude desktop app to that session (the board asks the app through its own
  `claude://` session link; checked on Windows; on macOS only the link itself so far). Sessions the app does not know, and the phone
  copy, link to the session's page on claude.ai instead, where the app has connected it to Remote Control.
- **Search**, per-project grouping, a one-line "what is it asking" summary, and a "tidy" tab for stale tasks.
- **Optional, off by default:** a read-only copy you can open from a phone, served by a Cloudflare Worker
  behind Cloudflare Access (`remote/`), and a panel for the Claude desktop app (`mod/`).

Everything is local. The data lives in `~/.claude/status/board.db` and nothing is sent anywhere unless you
set up the optional remote copy yourself.

## Try it without installing

```sh
git clone https://github.com/miyamoto-yosuke/claude-session-board.git
cd claude-session-board
python3 tools/demo.py     # Windows: py -3 tools/demo.py
```

This starts a separate board on port 4778, filled with made-up sessions and tasks, and opens it in your
browser. It does not read your own sessions and does not touch `~/.claude/settings.json`; its data lives in
a temporary folder that is removed when you stop it with Ctrl+C. The two running sessions keep moving, so you
can see the page update live. The pictures on this page were taken this way.

In a narrow window (or on a phone) the same board folds into one column:

<img src="images/board-narrow.png" width="340" alt="The board in a narrow window">

## Requirements

- Claude Code
- Python 3.9 or later (standard library only — nothing to `pip install`; tested with 3.10, 3.12 and 3.14)
- git (the server serves the committed version of the page, so half-edited files never reach the live board)

## Install

```sh
git clone https://github.com/miyamoto-yosuke/claude-session-board.git ~/.claude/session-board
cd ~/.claude/session-board
python3 install.py        # Windows: py -3 install.py
```

`install.py` adds the board's hook to `~/.claude/settings.json` (it writes a time-stamped backup of the file
first). From then on the board starts by itself the first time any Claude Code session starts.

Open the board:

```sh
python3 start.py          # starts the server if needed and opens http://127.0.0.1:4777/
```

On Windows you can double-click `start-board.cmd`; on macOS, `start-board.command`.

Good to know:

- **The first start on macOS** used to show a "Local Network" permission dialog, and the server did not
  listen until it was answered. The DNS lookup that caused it has been removed, and the board runs with that
  permission turned off. If your system still shows a dialog, `start.py` waits up to a minute and tells you to
  check for it.
- **Cards appear right after installing**, even for sessions that ran before the hook was added: the board reads
  the recent Claude Code logs and shows those sessions as "estimated" (推定).
- **The hook remembers which Python ran `install.py`.** If you remove or replace that Python, run
  `python3 install.py` again. (When `python3` on your PATH is the same interpreter, that stable path is used
  instead of a versioned one such as Homebrew's `python@3.14`.)

To let Claude add tasks for you, put something like this in your `~/.claude/CLAUDE.md`:

```
When I ask you to "add a next task", run:
python3 ~/.claude/session-board/nexttask.py add "<the task>"
```

## Uninstall

```sh
python3 install.py --uninstall     # removes only this board's hooks
```

Then delete the folder, and `~/.claude/status/` if you do not want to keep the data.

## Settings

| Environment variable | Meaning | Default |
|---|---|---|
| `SESSION_BOARD_PORT` | Port of the local server | `4777` |
| `SESSION_BOARD_DIR` | Where the database and logs live | `~/.claude/status` |
| `SESSION_BOARD_APP_DATA` | Folder(s) where the Claude desktop app keeps its data, if it is not found automatically | per OS |
| `SESSION_BOARD_SKIP` | Set it in a session you do not want on the board | unset |
| `SESSION_BOARD_LANG` | Language, `en` or `ja` (see [Language](#language)) | from the OS |

The Claude desktop app's data is looked for in `%LOCALAPPDATA%\Claude-Data\*` and `%APPDATA%\Claude` on Windows,
`~/Library/Application Support/Claude` on macOS, and `~/.config/Claude` on Linux. The board only reads it
(session titles, links to open a session, scheduled tasks). Without it the board still works from the hooks alone.

## How it works

| File | Role |
|---|---|
| `hook.py` | Called by Claude Code hooks; records state changes in the database. Never blocks or fails a session. |
| `server.py` | The local server (Python standard library only), bound to `127.0.0.1`. |
| `board.html`, `board.css`, `js/` | The page. |
| `placing.py` | The one place that decides which column a session goes to. |
| `osdep.py` | Everything that differs between Windows, macOS and Linux. |
| `nexttask.py` | Command-line access to the task list. |
| `install.py` | Registers / removes the hooks. |
| `start.py`, `restart.py` | Start the server and open the page; restart the server after changing Python files. |
| `check.py`, `tests/` | Checks run before each commit (`python3 check.py`). |
| `snapshot/`, `remote_push.py`, `remote/` | Optional read-only copy on Cloudflare. |
| `mod/` | Optional panel for the Claude desktop app. |

The server listens on localhost only and has no login: anyone who can run programs as you on this machine can
read the board. Do not expose the port to a network.

## Language

The board speaks English or Japanese. The language is chosen once per machine, in this order:

1. the `SESSION_BOARD_LANG` environment variable (`en` or `ja`),
2. the file `~/.claude/status/board_lang`, containing the one word `en` or `ja`,
3. the display language of the OS: Japanese gives `ja`, anything else gives `en`.

To choose it yourself, write the file and restart the board (the file is the easy way: the hooks and the
server both read it, wherever they are started from):

```sh
echo en > ~/.claude/status/board_lang
python3 restart.py
```

- It is per machine, not per browser. Part of the text (card labels, notifications, the reasons on the Tidy
  tab) is made by the server and the hooks, so the page would otherwise mix two languages. The phone copy
  uses the same language.
- Text recorded before you switched (a card's last line, for example) stays as it was recorded.
- The one-line summaries of replies are written by a model, which is asked to answer in the board's language.
- Still Japanese only: the desktop panel (`mod/`) and the short list it returns, the checker's output, logs
  and code comments. macOS language detection is written but has not been checked on a real Mac.

Japanese is the source text. In the code, a Japanese sentence wrapped in `T("…")` (Python) or `tr("…")` /
`` tr`…` `` (page scripts) is looked up in `lang_en.py` / `js/en.js`. `python3 check.py` fails when a wrapped
sentence has no English, when a visible Japanese sentence is not wrapped, or when a dictionary entry is unused.

## Changing it

```sh
python3 dev_board.py      # a trial board on port 4778 that shows your working files with a copy of the data
python3 check.py          # syntax, page scripts and tests; also runs as the pre-commit check
git commit                # the live board serves the committed page, so a commit is what "deploys" a page change
python3 restart.py        # only after changing Python files
```

The desktop panel is experimental: point the `CLAUDE_CODE_PLUGIN_DIRS` environment variable (the `env` block of
`~/.claude/settings.json`) at the `mod` folder to load it.

Known limits: on macOS and Linux a notification is shown but there is no tray icon with counts, and clicking the
notification does not open the board. On macOS the notification is sent with `osascript`, so it is listed under
"Script Editor" (and is silent if Script Editor's notifications are turned off); if the Claude desktop app also
notifies you, the same event shows up twice. The desktop panel (`mod/`) assumes port 4777.

## Optional: a read-only copy for your phone

`remote/worker` is a Cloudflare Worker that stores the latest copy of the board in KV and shows it behind
Cloudflare Access; `remote_push.py` pushes changes from your machine (outbound only — nothing connects in to
your machine). The copy contains your session names, prompts, replies and task text, so it must stay behind
Access with only your own email addresses allowed.

**Step-by-step setup, what protects the copy, and how to check that it is closed: [remote/README.md](remote/README.md).**

## Contributing

Issues and pull requests are welcome, but this is maintained in spare time around one person's workflow, so
responses may be slow and not every request will fit.

## License

MIT. See [LICENSE](LICENSE).

This project is not affiliated with or endorsed by Anthropic. "Claude" and "Claude Code" are trademarks of Anthropic.
