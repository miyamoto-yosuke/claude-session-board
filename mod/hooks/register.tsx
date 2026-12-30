import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { Board, BoardSession, BoardTask } from '../types'

// ローカルのセッションボード（~/.claude/session-board/server.py）を、アプリの横のパネルに出す。
// プロンプトの上の1行（件数と「表示／隠す」）と /board で切り替え、状態は全セッション共通で覚える。
//
// パネルは見張り専用（2026-12-02）：出すのは いま動いているもの・これまでの応答（新しい順）と、タスクの追加欄・「今やる」の上位だけ。
// 整理や編集（星・並べ替え・あとで・⚡・編集・削除・非表示）は、ブラウザのボードでする。
// パネルは全セッションに入るので、軽く・短く保つ（同じ機能をボードと二重に作らない）。
// 画面に出さなくても続けている仕事：▶ の指示を送る（processSends）・応答の1行要約（processSummaries）・使用量を読む（pushUsage）
const BASE = 'http://127.0.0.1:4777'
const PANE = 'session-board'
const TITLE = 'セッションボード'
const POLL_MS = 5000
const NOW_LIMIT = 8 // 「いま動いている」に並べる件数。残りは件数だけ出してボードへ
const PAST_LIMIT = 8 // 「これまでの応答」に並べる件数

const board = atom({ plugin: 'session-board', key: 'board' } as const, null, { shape: 'board-15' })
const error = atom({ plugin: 'session-board', key: 'error' } as const, null)
const tick = atom({ plugin: 'session-board', key: 'tick' } as const, 0)
// 最後の応答（またはエラーの文面）を全文で開いているカードのセッションID
const expanded = atom({ plugin: 'session-board', key: 'expanded' } as const, [])
// 「全文を表示」で取りに行った応答の全文（配信には頭だけが入っている）。鍵は「セッションID@その応答の時刻」
const fullText = atom({ plugin: 'session-board', key: 'fullText' } as const, {})
// タスク欄：全文を開いているタスクの番号、追加欄を空にするための番号
const taskOpen = atom({ plugin: 'session-board', key: 'taskOpen' } as const, null)
const addCount = atom({ plugin: 'session-board', key: 'addCount' } as const, 0)
// このセッションでパネルが今開いているか（プロンプトの上のボタンの「表示／隠す」はこれで決める）
const paneOpen = atom({ plugin: 'session-board', key: 'paneOpen' } as const, false)
const USAGE_MS = 60 * 1000 // アプリの使用量を読んでボードに送る間隔
const TASK_LIMIT = 5 // タスク欄に並べる「今やる」の件数。残りはボードで
// タスク欄をたたむ（件数と追加欄だけ）。全セッション共通で覚える
const taskFold = atom({ plugin: 'session-board', key: 'taskFold' } as const, false)
const UNDO_MS = 8000 // 完了にしてから「元に戻す」を出しておく時間
const STAR = '#e0a100'

// どの区画に出すかは、サーバーが決めて付けてくる（placing.py。ボード・パネル・通知で同じ判定）
type Kind = 'attention' | 'running' | 'idle' | 'acked' | 'leftover' | 'parked' | 'ended'
type Placed = { kind: Kind; label: string; isStalled?: boolean }

// ブラウザのボードと同じ配色。バッジの地は半透明にして、ライト／ダークのどちらでも淡い色地になるようにする
type Tone = { fg: string; bg: string }
const TONE: Record<Kind, Tone> = {
  attention: { fg: '#b91c1c', bg: 'rgba(185, 28, 28, 0.12)' },
  running: { fg: '#2f6fdb', bg: 'rgba(47, 111, 219, 0.13)' },
  idle: { fg: '#15803d', bg: 'rgba(21, 128, 61, 0.13)' },
  leftover: { fg: '#a16207', bg: 'rgba(161, 98, 7, 0.14)' },
  acked: { fg: '#6b6b66', bg: 'rgba(107, 107, 102, 0.14)' },
  parked: { fg: '#6b6b66', bg: 'rgba(107, 107, 102, 0.14)' },
  ended: { fg: '#6b6b66', bg: 'rgba(107, 107, 102, 0.14)' },
}
// 色は種類で決める（待たせている時間では赤くしない）
const ASK_TONE: Tone = { fg: '#c2410c', bg: 'rgba(194, 65, 12, 0.13)' } // 今日が期日のタスク
// これまでの応答に付ける目印（参考）。応答の中身から自動で付けたもので、並びには使わない。ボードと同じ
const MARK: Record<string, string> = { question: '質問', request: 'お願い', review: '確認', report: '報告' }
const isPast = (p: Placed) => p.kind !== 'running' && p.kind !== 'attention'
const markOf = (s: BoardSession) => (s.isAcked ? '済み' : MARK[s.askKind] ?? '')
// 最後の応答が終わった時刻。要約がまだ無いものは、終了で進んだ時刻ではなく、最後の指示の時刻
const lastAt = (s: BoardSession) => s.askedAt ?? ((s.state === 'ended' && s.promptAt) || s.updatedAt)
const QUOTE_BG = 'rgba(127, 127, 127, 0.08)' // 最後の応答などを引用する欄の地

function classify(s: BoardSession): Placed | null {
  if (!s.kind || !(s.kind in TONE)) return null
  return { kind: s.kind as Kind, label: s.label, isStalled: s.isStalled }
}

function fmtDur(ms: number): string {
  const m = Math.floor(Math.max(0, ms) / 60000)
  if (m < 1) return '1分未満'
  if (m < 60) return `${m}分`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}時間${m % 60 ? `${m % 60}分` : ''}`
  return `${Math.floor(h / 24)}日`
}

const pad = (n: number) => String(n).padStart(2, '0')

// 「今日 14:35」「昨日 22:10」「11/26 09:12」。時差はサーバーが教える（パネルの実行環境は UTC のことがある）
function fmtAt(t: number, now: number, tzOffset: number): string {
  const d = new Date((t + tzOffset) * 1000)
  const day = Math.floor((t + tzOffset) / 86400)
  const today = Math.floor((now / 1000 + tzOffset) / 86400)
  const hm = `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`
  if (day === today) return `今日 ${hm}`
  if (day === today - 1) return `昨日 ${hm}`
  return `${d.getUTCMonth() + 1}/${d.getUTCDate()} ${hm}`
}

function timeText(s: BoardSession, p: Placed, now: number, tzOffset: number): string {
  const at = (t: number) => fmtAt(t, now, tzOffset)
  const since = (t: number) => fmtDur(now - t * 1000)
  const u = isPast(p) ? lastAt(s) : s.updatedAt
  if (p.kind === 'running') return s.promptAt ? `${at(s.promptAt)} 開始・実行 ${since(s.promptAt)}` : `${at(u)} 更新`
  if (p.kind === 'attention' && s.state === 'stopped') return `${at(u)} に停止（${since(u)}前）`
  if (p.kind === 'attention') return p.isStalled ? `${at(u)} から更新なし（${since(u)}）` : `${at(u)} から待機（${since(u)}）`
  return `${at(u)}（${since(u)}前）`
}

// タスクの並び：星の多い順 → 手で決めた順（position、小さいほど上）
function byOrder(a: BoardTask, b: BoardTask): number {
  return b.stars - a.stars || a.position - b.position
}

// 一覧では1行目だけ出し、続きがあれば「…（n行）」と添える。全文は押したときに出す
function oneLine(text: string): string {
  const lines = text.split('\n')
  return lines.length > 1 ? `${lines[0]} …（${lines.length}行）` : text
}

// 「開く」に使う番地の形（ボードの js/rows.js の WEB_LINK と同じ）。ほかの形のものはリンクにしない
const WEB_LINK = /^https:\/\/claude\.ai\/code\/session_[A-Za-z0-9]+$/

function toBoard(raw: any): Board {
  const sessions: BoardSession[] = (raw.sessions ?? []).map((s: any) => ({
    id: String(s.session_id),
    state: String(s.state ?? ''),
    isInferred: Boolean(s.inferred),
    isAutomated: Boolean(s.automated),
    stars: Number(s.stars ?? 0),
    title: String(s.title ?? ''),
    topic: String(s.topic ?? ''),
    prompt: String(s.prompt ?? ''),
    isAcked: Boolean(s.acked),
    cwd: String(s.cwd ?? ''),
    detail: String(s.detail ?? ''),
    hint: String(s.hint ?? ''),
    hasMore: Boolean(s.hint_more),
    updatedAt: Number(s.updated_at ?? 0),
    promptAt: s.prompt_at ? Number(s.prompt_at) : null,
    canSend: Boolean(s.can_send),
    webLink: WEB_LINK.test(String(s.web_link ?? '')) ? String(s.web_link) : null,
    isAsleep: s.phone === 'sleep' || s.phone === 'off',
    kind: s.kind ? String(s.kind) : null,
    label: String(s.label ?? ''),
    isStalled: Boolean(s.stalled),
    project: String(s.project ?? ''),
    need: s.need ? String(s.need) : null,
    ask: String(s.ask ?? ''),
    asks: Array.isArray(s.asks) ? s.asks.map((a: any) => String(a)) : [],
    askKind: String(s.ask_kind ?? ''),
    askedAt: s.asked_at ? Number(s.asked_at) : null,
    isCarried: Boolean(s.carried),
    forced: s.forced ? String(s.forced) : null,
  }))
  const tasks: BoardTask[] = (raw.tasks ?? []).map((t: any) => ({
    id: Number(t.id),
    sessionId: t.session_id ? String(t.session_id) : null,
    text: String(t.text ?? ''),
    isDone: Boolean(t.done),
    isImportant: Number(t.important ?? 0) > 0,
    stars: Math.max(0, Math.min(3, Number(t.important ?? 0))),
    isLater: Boolean(t.later),
    doneAt: t.done_at ? Number(t.done_at) : null,
    day: t.day ? String(t.day) : null,
    createdAt: Number(t.created_at ?? 0),
    position: t.position == null ? -Number(t.created_at ?? 0) : Number(t.position),
    isSpare: Boolean(t.spare),
    isFable: t.model === 'fable',
    sendState: t.send_state ? String(t.send_state) : null,
    sendError: t.send_error ? String(t.send_error) : null,
  }))
  const u = raw.usage
  const usage = u ? {
    label: String(u.label ?? '週'),
    remaining: Number(u.remaining ?? 0),
    secondsLeft: Number(u.seconds_left ?? 0),
    projected: Number(u.projected ?? 0),
    isGoodTime: Boolean(u.good_time),
    isFresh: Boolean(u.fresh),
  } : null
  // パネル向けの配信（?view=panel）は件数だけ。古いサーバーは一覧を返すので、そこから数える
  const autoAlerts = raw.auto_alerts != null ? Number(raw.auto_alerts)
    : Array.isArray(raw.autotasks) ? raw.autotasks.filter((a: any) => a?.status === 'attention').length : 0
  return { sessions, tasks, tzOffset: Number(raw.tz_offset ?? 0), usage, isFableReady: raw.fable?.state === 'ready', pendingSummaries: Number(raw.pending_summaries ?? 0), autoAlerts }
}

const base = (p: string) => p.replace(/[\\/]+$/, '').split(/[\\/]/).pop() ?? ''

let lastKey = ''
let lastError: string | null = null
// 前回受け取った状態の印。同じならサーバーは {unchanged: true} だけ返すので、5秒ごとの確認が軽くなる
let lastTag = ''
// ▶ で送る依頼が出ているか（出ているときだけ引き取りに行く）
let hasSends = false
// まだ1行にまとめていない応答があるか（あるときだけ引き取りに行く）
let hasSummaries = false

async function refresh($: any, force = false) {
  try {
    // view=panel：パネルが出す分だけに絞った配信（文は、動いているものと新しい応答の頭だけ）
    const since = !force && lastTag && lastError === null ? `&since=${encodeURIComponent(lastTag)}` : ''
    const r = await $.http.fetch(`${BASE}/api/state?view=panel${since}`)
    if (!r.ok) throw new Error(`HTTP ${r.status}`)
    const raw = JSON.parse(r.text)
    if (raw.unchanged) return
    lastTag = String(raw.tag ?? '')
    const next = toBoard(raw)
    hasSends = next.tasks.some(t => t.sendState === 'requested' || t.sendState === 'sending')
    hasSummaries = next.pendingSummaries > 0
    if (hasSummaries) void processSummaries($)
    const key = JSON.stringify(next)
    if (key !== lastKey) {
      lastKey = key
      await update($, board, () => next)
    }
    if (lastError !== null) {
      lastError = null
      await update($, error, () => null)
    }
  } catch (err: any) {
    const msg = `ボードのサーバーに接続できません（${String(err?.message ?? err)}）`
    if (msg !== lastError) {
      lastError = msg
      await update($, error, () => msg)
    }
  }
}

// 応答の全文を取りに行く（配信には頭だけ）。取れなければ、頭だけのまま出す
const textKey = (s: BoardSession) => `${s.id}@${lastAt(s)}`
async function loadFull($: any, s: BoardSession) {
  try {
    const r = await $.http.fetch(`${BASE}/api/sessions/${s.id}/hint`)
    if (!r.ok) return
    const hint = JSON.parse(r.text)?.hint
    if (typeof hint === 'string' && hint) await update($, fullText, m => ({ [textKey(s)]: hint, ...Object.fromEntries(Object.entries(m).slice(0, 7)) }))
  } catch { /* 頭だけのまま */ }
}

async function send($: any, method: string, path: string, body?: unknown) {
  try {
    await $.http.fetch(`${BASE}${path}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    $.ui.toast('ボードに保存できませんでした')
  }
  await refresh($)
}

// ボードを、アプリの右側のブラウザ（内蔵ブラウザ）で開いて前に出す。
// 内蔵ブラウザはアプリが足すツールで /mcp の一覧には出ないため、ツールの一覧から名前を探して呼ぶ。
//  1. ボードのタブがもうあれば、それを前に出す（タブを増やさない）。無ければ開く
//  2. ブラウザのペインを表示する（「プラグイン」のタブの後ろに隠れたままにしない）
const BOARD_URL = 'http://localhost:4777/'
async function callTool($: any, tools: string[], suffix: string, input: Record<string, unknown>) {
  const name = tools.find(n => n.endsWith(suffix))
  if (!name) return null
  const r = await $.tool.call({ tool: name, ...input })
  if (r && 'deny' in r) throw new Error(String(r.deny))
  const text = toolText(r)
  if (r?.isError) throw new Error(text || 'エラー')
  return text
}

// ツールの返事を文字にする（text が無いときは result の中身から）
function toolText(r: any): string {
  if (typeof r?.text === 'string') return r.text
  const res = r?.result
  if (typeof res === 'string') return res
  const blocks = Array.isArray(res) ? res : Array.isArray(res?.content) ? res.content : null
  if (blocks) return blocks.map((b: any) => (typeof b === 'string' ? b : b?.text ?? '')).join('\n')
  if (typeof res?.text === 'string') return res.text
  return res === undefined ? '' : JSON.stringify(res)
}

// タブの一覧（JSON か、1行に1つのタブの文）から、ボード（:4777）のタブの番号を探す
function findBoardTab(text: string): string | undefined {
  const isBoard = (s: string) => /(localhost|127\.0\.0\.1):4777/.test(s)
  const json = text.match(/\{[\s\S]*\}/)?.[0]
  if (json) {
    try {
      const tab = (JSON.parse(json).tabs ?? []).find((t: any) => isBoard(String(t.origin ?? t.url ?? '')))
      if (tab?.tabId) return String(tab.tabId)
    } catch { /* JSON でなければ行ごとに見る */ }
  }
  for (const line of text.split('\n')) {
    if (isBoard(line)) {
      const id = line.match(/tabId\W+([\w-]+)/)?.[1]
      if (id) return id
    }
  }
  return undefined
}

async function openInAppBrowser($: any) {
  try {
    const tools: string[] = (await $.tool.list()).map((t: { name: string }) => t.name)
    if (!tools.some(n => n.endsWith('Claude_Browser__preview_start'))) throw new Error('このセッションでは内蔵ブラウザが使えません')
    // ボードのタブを探す（調べられなければ無いものとして開く）
    const boardTab = async () => {
      try {
        const ctx = await callTool($, tools, 'Claude_Browser__tabs_context', {})
        return ctx ? findBoardTab(ctx) : undefined
      } catch { return undefined }
    }
    // 1. 無ければ開く。開いたタブは後ろに回ることがあるので、もう一度探して番号を得る
    let tabId = await boardTab()
    if (!tabId) {
      await callTool($, tools, 'Claude_Browser__preview_start', { url: BOARD_URL })
      tabId = await boardTab()
    }
    // 2. ブラウザのペインを表示する
    await callTool($, tools, 'ccd_view__show_pane', { pane: 'preview' })
    // 3. 最後に、ペインの中でボードのタブを前に出す（ペインを出す前だと効かないことがある）
    if (tabId) await callTool($, tools, 'Claude_Browser__tabs_select', { tabId })
  } catch (err: any) {
    $.ui.toast(`アプリのブラウザで開けませんでした（${String(err?.message ?? err).slice(0, 80)}）。「外部」から開いてください`)
  }
}

// ---- ⚡ 余力タスク：使用量を読む・自分の送り先を知らせる・▶ で頼まれた指示を送る ----
let myAppId: string | null = null

async function toolNames($: any): Promise<string[]> {
  try { return (await $.tool.list()).map((t: { name: string }) => t.name) } catch { return [] }
}

function jsonIn(text: string): any {
  const m = text.match(/\{[\s\S]*\}/)
  try { return m ? JSON.parse(m[0]) : null } catch { return null }
}

// アプリ側のこのセッションのID（local_…）を、ボードのセッションID と組にしてボードへ知らせる
async function reportApp($: any) {
  try {
    const tools = await toolNames($)
    const text = await callTool($, tools, 'ccd_session_mgmt__get_session', { session_id: 'self' })
    const info = text ? jsonIn(text) : null
    const cli = await $.session.id()
    if (!info?.sessionId || !cli) return
    myAppId = String(info.sessionId)
    await $.http.fetch(`${BASE}/api/sessions/${cli}/app`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ app_id: myAppId, link: info.link ?? null, title: info.title ?? null, cwd: info.cwd ?? null }),
    })
  } catch { /* 送り先が分からないだけ（▶ が出ないセッションになる） */ }
}

// アプリの使用量（週の上限など）を読んで、ボードへ送る
// 使用量はどのパネルが読んでも同じなので、サーバーが「読む番」を55秒に1つのパネルにだけ渡す
async function pushUsage($: any) {
  try {
    const turn = await $.http.fetch(`${BASE}/api/usage/claim`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
    if (!turn.ok || !JSON.parse(turn.text).go) return
    const tools = await toolNames($)
    const text = await callTool($, tools, 'ccd_session_mgmt__get_usage', {})
    const plan = text ? jsonIn(text)?.plan : null
    if (!plan || plan.status !== 'ok') return
    await $.http.fetch(`${BASE}/api/usage`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(plan),
    })
  } catch { /* 読めなければメーターを出さないだけ */ }
}

// ▶ で送る指示の末尾に足す一文。送り役のセッションは、たまたま動いていたパネルにすぎないので、
// 結果を送り返さず、依頼先のセッションに残してもらう
const RELAY_NOTE = '\n\n（セッションボードの ⚡ から送った指示です。送り元のセッションへの返信や報告は不要です。結果はこのセッションに残してください。）'

// ▶ で「送る」と頼まれた指示を引き取り、そのセッションへ送る（ボードのサーバーが二重に渡さない）
let sending = false
async function processSends($: any) {
  if (sending || !hasSends) return
  sending = true
  try {
    const r = await $.http.fetch(`${BASE}/api/sends/claim`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
    const list: { task_id: number; app_id: string; text: string }[] = r.ok ? JSON.parse(r.text).sends ?? [] : []
    if (!list.length) return
    const tools = await toolNames($)
    for (const job of list) {
      let ok = false
      let error = ''
      try {
        if (job.app_id === myAppId) throw new Error('このセッション自身には送れません。このセッションでそのまま入力してください')
        const text = await callTool($, tools, 'ccd_session_mgmt__send_message', { session_id: job.app_id, message: job.text + RELAY_NOTE })
        if (text === null) throw new Error('アプリの「送る」機能が使えません')
        ok = /delivered|queued/.test(text)
        if (!ok) error = text.slice(0, 200)
      } catch (err: any) {
        error = String(err?.message ?? err)
      }
      await $.http.fetch(`${BASE}/api/tasks/${job.task_id}/sent`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ok, error }),
      })
      $.ui.toast(ok ? '指示を送りました' : `送れませんでした（${error.slice(0, 60)}）`)
    }
    await refresh($, true)
  } catch { /* 次の回にまた見る */ } finally {
    sending = false
  }
}

// 応答の1行要約：ボードのサーバーから1件引き取り、小さいモデルに聞いて、答えをそのまま返す。
// まとめ方の文面（system・prompt）と答えの読み取りはサーバー側（summarize.py）にある。
// どのパネルが引き取っても同じなので、サーバーが二重に渡さない
let summarizing = false
async function processSummaries($: any) {
  if (summarizing || !hasSummaries) return
  summarizing = true
  try {
    const r = await $.http.fetch(`${BASE}/api/summaries/claim`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
    const item = r.ok ? JSON.parse(r.text).item : null
    if (!item) return
    let reply = ''
    let error = ''
    try {
      const res = await $.model.complete({
        model: String(item.model), system: String(item.system), prompt: String(item.prompt),
        maxTokens: Number(item.max_tokens) || 500, effort: 'low', timeoutMs: 60000,
      })
      if (res.isAnswered) reply = res.text
      else error = `モデルの答えがありません（${res.reason}）`
    } catch (err: any) {
      error = String(err?.message ?? err).slice(0, 200)
    }
    await $.http.fetch(`${BASE}/api/sessions/${item.session_id}/summary`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ stamp: item.stamp, reply, error }),
    })
    await refresh($, true)
  } catch { /* 次の回にまた見る */ } finally {
    summarizing = false
  }
}

async function isPaneOpen($: any): Promise<boolean> {
  const panes = await $.ui.panes()
  return panes.some((p: { id: string }) => p.id === PANE)
}

// パネルが本当に開いているかを確かめて、ボタンの表示に反映する（5秒ごと・開け閉めのたび）
let lastPaneOpen: boolean | null = null
async function syncPane($: any) {
  let open = false
  try { open = await isPaneOpen($) } catch { return }
  if (open !== lastPaneOpen) {
    lastPaneOpen = open
    await update($, paneOpen, () => open)
  }
}

async function show($: any) {
  await $.store.set('visible', true)
  try {
    const opened = await $.ui.open({ id: PANE, title: TITLE })
    if (!opened.isPlaced) $.ui.toast(`パネルを開けませんでした（${opened.reason}）`)
  } catch (err: any) {
    $.ui.toast(`パネルを開けませんでした（${String(err?.message ?? err)}）`)
  }
  await syncPane($)
}

async function hide($: any) {
  await $.store.set('visible', false)
  await $.ui.close({ id: PANE })
  await syncPane($)
}

async function toggle($: any) {
  return (await isPaneOpen($)) ? hide($) : show($)
}

// 席を離れているときに見る「短い列」（要対応 → 質問・依頼）。文は、ボードのサーバーが作る（shortlist.py）
async function queueText($: any): Promise<string> {
  try {
    const r = await $.http.fetch(`${BASE}/api/queue`)
    if (!r.ok) throw new Error(`HTTP ${r.status}`)
    const text = String(JSON.parse(r.text).text ?? '')
    if (!text) throw new Error('empty')
    return text
  } catch (err: any) {
    return `ボードから待ちの列を取れませんでした（${String(err?.message ?? err).slice(0, 60)}）。PC でボードが動いているかを確かめてください。`
  }
}

// /board に付ける語：これが付いていれば、どこから打っても列を返す（机で確かめるとき用）
const QUEUE_ARGS = /^(q|queue|list|列|待ち)$/i

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'board', description: 'セッションボードのパネルを表示／非表示（スマホからは、待ちの列を文で返す）' })
    void refresh($)
    $.clock.every(POLL_MS, () => { void refresh($); void syncPane($); void processSends($); void processSummaries($) })
    void reportApp($)
    void pushUsage($)
    $.clock.every(USAGE_MS, () => void pushUsage($))
    // セッション名と送り先は、サーバーがアプリのセッションファイルから直接読む（各パネルが一覧を読みに行かない）
    $.clock.every(30000, () => void update($, tick, n => n + 1)) // 経過時間の表示を進める
    if ((await $.store.get('taskFold')) === true) await update($, taskFold, () => true)
    if ((await $.store.get('visible')) !== false) {
      void $.ui.open({ id: PANE, title: TITLE }).then(() => syncPane($))
    } else {
      void syncPane($)
    }
    return next(e)
  })

  on('command.run', { command: 'board' }, async ($, e) => {
    // スマホや Web（Remote Control 越し）にはパネルが出ないので、待ちの列を文で返す。
    // 表示だけの文で、モデルには送らない（トークンを使わない）
    if (e.origin?.kind === 'bridge' || QUEUE_ARGS.test(String(e.args ?? '').trim())) {
      return { text: await queueText($), isTextDisplayOnly: true }
    }
    const wasOpen = await isPaneOpen($)
    await toggle($)
    return { text: wasOpen ? 'セッションボードを隠しました。' : 'セッションボードを表示しました。' }
  })

  // パネルを × で閉じたときも「非表示」として覚える
  on('ui.close', async ($, e, next) => {
    if (e.id === PANE && e.origin === 'person') await $.store.set('visible', false)
    const result = await next(e)
    if (e.id === PANE) {
      lastPaneOpen = false
      await update($, paneOpen, () => false)
    }
    return result
  })

  // プロンプトの上の1行：件数と、表示／隠すの切り替え
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) return next(e)
    const { Box, Text, Button } = $.ui.resolve(e)
    const data = await read($, board)
    const err = await read($, error)
    await read($, tick)
    const isVisible = await read($, paneOpen)  // このセッションで本当に開いているか
    const now = await $.clock.now()

    const counts: Record<Kind, number> = { attention: 0, running: 0, idle: 0, acked: 0, leftover: 0, parked: 0, ended: 0 }
    if (data) {
      for (const s of data.sessions) {
        const p = classify(s)
        if (p) counts[p.kind] += 1
      }
    }

    return (
      <Box flexDirection="row" gap={1} alignItems="center">
        <Text dimColor>セッション</Text>
        {err && <Text dimColor>未接続</Text>}
        {!err && counts.attention > 0 && (
          <Box backgroundColor={TONE.attention.bg} paddingX={1}><Text color={TONE.attention.fg} bold>要対応 {counts.attention}</Text></Box>
        )}
        {!err && <Box backgroundColor={TONE.running.bg} paddingX={1}><Text color={TONE.running.fg} bold>動いている {counts.running}</Text></Box>}
        {!err && data?.usage && (() => {
          const n = data.tasks.filter(t => t.isSpare && !t.isDone && t.sendState !== 'sent').length
          return data.usage.isGoodTime && n > 0
            ? <Box backgroundColor={TONE.idle.bg} paddingX={1}><Text color={TONE.idle.fg} bold>⚡ 投げどき {n}</Text></Box>
            : <Text dimColor>{data.usage.label} 残り{data.usage.remaining}%</Text>
        })()}
        <Button
          key="toggle-board"
          variant={isVisible ? 'secondary' : 'primary'}
          label={isVisible ? 'ボードを隠す' : 'ボードを表示'}
          onPress={() => void toggle($)}
        />
        {/* アプリのブラウザでボードを開いて前に出す（パネルの「ブラウザで開く」と同じ） */}
        <Button key="open-board-browser" plain dimColor label="🌐" onPress={() => openInAppBrowser($)} />
      </Box>
    )
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button, Input, Link } = $.ui.resolve(e)
    const data = await read($, board)
    const err = await read($, error)
    const openText = await read($, expanded)
    const fullTexts = await read($, fullText)
    const openTask = await read($, taskOpen)
    const quickKey = await read($, addCount)
    const isFolded = await read($, taskFold)
    await read($, tick)
    const now = await $.clock.now()

    const header = (
      <Box flexDirection="row" gap={2} alignItems="center">
        <Button key="open-in-app" plain label="ブラウザで開く" onPress={() => openInAppBrowser($)} />
        <Link href="http://localhost:4777/">外部</Link>
        <Button key="hide-pane" plain dimColor label="隠す" onPress={() => void hide($)} />
      </Box>
    )

    if (!data) {
      return (
        <Box flexDirection="column" gap={1}>
          {header}
          <Text dimColor>{err ?? '読み込み中…'}</Text>
        </Box>
      )
    }

    const groups: Record<Kind, { s: BoardSession; p: Placed }[]> = {
      attention: [], running: [], idle: [], acked: [], leftover: [], parked: [], ended: [],
    }
    for (const s of data.sessions) {
      const p = classify(s)
      if (p) groups[p.kind].push({ s, p })
    }
    // 並びはボードと同じ。いま動いているもの＝要対応（長く待たせている順）→ 実行中（始めた順）。どちらも星の多いものを先に。
    // これまでの応答＝応答が終わった時刻の新しい順だけ（誰の番かの見分けは外れることがあるので、並びには使わない）
    const byStars = (a: { s: BoardSession }, b: { s: BoardSession }) => b.s.stars - a.s.stars
    groups.attention.sort((a, b) => byStars(a, b) || a.s.updatedAt - b.s.updatedAt)
    groups.running.sort((a, b) => byStars(a, b) || (a.s.promptAt ?? a.s.updatedAt) - (b.s.promptAt ?? b.s.updatedAt))
    const past = [...groups.idle, ...groups.acked, ...groups.leftover, ...groups.parked, ...groups.ended]
      .sort((a, b) => lastAt(b.s) - lastAt(a.s))

    // セッションごとの「次にやること」（未完了）の数。中身と操作はボードで
    const openCount = new Map<string, number>()
    for (const t of data.tasks) if (!t.isDone && t.sessionId) openCount.set(t.sessionId, (openCount.get(t.sessionId) ?? 0) + 1)

    // 完了カードは最後の応答、ほかは今の作業やエラーの文面。長いものは「全文」で開閉する
    const textBlock = (s: BoardSession, text: string, mono: boolean) => {
      if (!text) return null
      const isOpen = openText.includes(s.id)
      return (
        <Box flexDirection="column" backgroundColor={QUOTE_BG} paddingX={1}>
          <Text dimColor size="footnote" mono={mono} {...(isOpen ? {} : mono ? { wrap: 'truncate-end' as const } : { maxLines: 2 })}>
            {text}
          </Text>
        </Box>
      )
    }
    const expandButton = (s: BoardSession, text: string, mono: boolean) => {
      if (!text || !(s.ask || (!mono && s.hasMore) || text.length > (mono ? 70 : 120) || text.includes('\n'))) return null
      const isOpen = openText.includes(s.id)
      return (
        <Button
          key={`expand-${s.id}`}
          plain
          dimColor
          label={isOpen ? '閉じる' : '全文を表示'}
          onPress={() => {
            // 開くときに、頭だけの応答なら全文を取りに行く
            if (!isOpen && !mono && s.hasMore && !fullTexts[textKey(s)]) void loadFull($, s)
            void update($, expanded, ids => (ids.includes(s.id) ? ids.filter(x => x !== s.id) : [...ids, s.id]))
          }}
        />
      )
    }

    // カード：名前（小さく）→ 作業名（太く）→ 要約（動いているものは直近の指示）。押せるのは「済み」と「全文を表示」だけ
    const card = ({ s, p }: { s: BoardSession; p: Placed }) => {
      const past = isPast(p)
      const tone = past ? TONE.ended : TONE[p.kind]
      const mark = past ? markOf(s) : p.label
      const title = s.title || base(s.cwd) || s.id.slice(0, 8)
      // 応答の文を出すカードか（動いているもの・要対応は、今の作業やエラーの文面を出す）
      const showHint = p.kind !== 'running' && p.kind !== 'attention' && Boolean(s.hint)
      const hasAsk = Boolean(showHint && s.ask)
      const body = showHint ? (openText.includes(s.id) && fullTexts[textKey(s)]) || s.hint : s.detail
      const todo = openCount.get(s.id) ?? 0
      return (
        <Box key={`card-${s.id}`} flexDirection="row" borderStyle="round" borderColor="subtle">
          <Box width={1} backgroundColor={tone.fg} />
          <Box flexDirection="column" flexGrow={1} flexShrink={1} minWidth={0} paddingX={1}>
            <Box flexDirection="row" justifyContent="space-between" alignItems="center" gap={1}>
              <Box flexDirection="row" gap={1} alignItems="center">
                {s.stars > 0 && <Text color={STAR} size="footnote">{'★'.repeat(s.stars)}</Text>}
                {mark && (
                  <Box backgroundColor={tone.bg} paddingX={1}>
                    <Text color={tone.fg} size="footnote" bold={!past}>{mark}</Text>
                  </Box>
                )}
              </Box>
              <Text dimColor size="footnote">{timeText(s, p, now, data.tzOffset)}</Text>
            </Box>
            {s.topic && <Text dimColor size="caption" wrap="truncate-end">{title}</Text>}
            <Text weight="semibold" wrap="truncate-end">{s.topic || title}</Text>
            {!s.topic && <Text dimColor size="caption" wrap="truncate-end">{s.project || 'フォルダ不明'}</Text>}
            {p.kind === 'running' && s.prompt && <Text size="footnote" maxLines={2}>指示：{s.prompt}</Text>}
            {hasAsk && <Text>{s.ask}</Text>}
            {hasAsk && s.asks.map((a, i) => <Text key={`ask-${s.id}-${i}`} size="footnote">・{a}</Text>)}
            {(!hasAsk || openText.includes(s.id)) && textBlock(s, body, !showHint)}
            <Box flexDirection="row" justifyContent="space-between" alignItems="center" gap={2}>
              <Box flexDirection="row" gap={2} alignItems="center">
                {/* 開く：そのセッションの claude.ai のページ。アプリの中で切り替わるかは、アプリの面が決める（試験中。2026-12-30） */}
                {s.webLink && <Link key={`open-${s.id}`} href={s.webLink}>{s.isAsleep ? '読む' : '開く'}</Link>}
                {expandButton(s, body, !showHint)}
                {todo > 0 && <Text dimColor size="footnote">☐ 次にやること {todo}</Text>}
              </Box>
              {/* 済み：対応した・見た印。場所は変わらない。次の応答が来ると外れる */}
              {past && !s.isAcked && (
                <Button key={`ack-${s.id}`} plain label="済み"
                  onPress={() => void send($, 'POST', `/api/sessions/${s.id}/ack`, { acked: true })} />
              )}
            </Box>
          </Box>
        </Box>
      )
    }

    const section = (name: string, list: typeof groups.idle, limit?: number) => {
      if (list.length === 0) return null
      const shown = limit ? list.slice(0, limit) : list
      return (
        <Box key={`sec-${name}`} flexDirection="column" gap={1}>
          <Text dimColor size="footnote" weight="semibold">{name}　{list.length}</Text>
          {shown.map(card)}
          {shown.length < list.length && <Text dimColor>ほか {list.length - shown.length} 件（ブラウザで表示）</Text>}
        </Box>
      )
    }

    // ---- タスク欄：件数・追加欄・「今やる」の上位だけ。チェックと全文を開くことだけできる ----
    // 完了直後のものは「元に戻す」のため少しだけ残す
    const visible = (t: BoardTask) => !t.isDone || (t.doneAt !== null && now - t.doneAt * 1000 < UNDO_MS)
    // 日付つきタスクの印と、Fable 待ちの出し分けに使う今日の日付。時差はサーバーが教える
    const today = new Date(now + data.tzOffset * 1000).toISOString().slice(0, 10)
    // Fable 待ちは件数だけ出す（一覧はボードの Fable のタブ）。日付の来たものだけは「今やる」にも出す
    const own = data.tasks.filter(t => !t.sessionId && !(t.isFable && !(t.day && t.day <= today)))
    const nowList = own.filter(t => visible(t) && !t.isLater).sort(byOrder)
    const nowCount = own.filter(t => !t.isDone && !t.isLater).length
    const laterCount = own.filter(t => !t.isDone && t.isLater).length
    const sessionCount = data.tasks.filter(t => !t.isDone && t.sessionId && !t.isFable).length
    const fableCount = data.tasks.filter(t => !t.isDone && t.isFable).length
    const spareCount = data.tasks.filter(t => !t.isDone && t.isSpare && t.sendState !== 'sent').length
    const doneCount = data.tasks.filter(t => t.isDone).length // この24時間に済みにしたもの（一覧と「元に戻す」はボードで）
    const shownTasks = nowList.slice(0, TASK_LIMIT)
    const hiddenCount = nowList.length - shownTasks.length

    const complete = (t: BoardTask) => {
      void send($, 'PATCH', `/api/tasks/${t.id}`, { done: !t.isDone })
      if (!t.isDone) $.clock.after(UNDO_MS + 500, () => void update($, tick, n => n + 1)) // 「元に戻す」を消すための描き直し
    }

    // 日付つきタスク（文の先頭に日付）：今日のものと、過ぎたものに印を出す
    const dayMark = (t: BoardTask) => {
      if (!t.day || t.isDone || t.day > today) return null
      const tone = t.day === today ? ASK_TONE : TONE.attention
      return <Box backgroundColor={tone.bg} paddingX={1}><Text size="footnote" color={tone.fg} bold>{t.day === today ? '今日' : '過ぎた'}</Text></Box>
    }

    const taskRow = (t: BoardTask) => (
      <Box key={`tw-row-${t.id}`} flexDirection="column">
        {/* 1行に収め、はみ出す分は隠す。文を押すと下に全文 */}
        <Box key={`tw-line-${t.id}`} flexDirection="row" gap={1} alignItems="center" overflow="hidden">
          <Button key={`tw-check-${t.id}`} plain dimColor={t.isDone} label={t.isDone ? '☑' : '☐'} onPress={() => complete(t)} />
          <Box flexGrow={1} flexShrink={1} minWidth={0} overflow="hidden">
            <Button key={`tw-text-${t.id}`} label={oneLine(t.text)} plain dimColor={t.isDone}
              onPress={() => void update($, taskOpen, cur => (cur === t.id ? null : t.id))} />
          </Box>
          {t.isDone ? (
            <Button key={`tw-undo-${t.id}`} plain dimColor label="元に戻す" onPress={() => void send($, 'PATCH', `/api/tasks/${t.id}`, { done: false })} />
          ) : (
            t.stars > 0 && <Text color={STAR} size="footnote">{'★'.repeat(t.stars)}</Text>
          )}
          {dayMark(t)}
        </Box>
        {openTask === t.id && !t.isDone && (
          <Box paddingLeft={2}><Text size="footnote">{t.text}</Text></Box>
        )}
      </Box>
    )

    const toggleFold = () => {
      const v = !isFolded
      void $.store.set('taskFold', v)
      void update($, taskFold, () => v)
    }
    // 一覧に出していないものは、件数だけ出してボードへ案内する
    const isGoodTime = Boolean(data.usage?.isGoodTime) && spareCount > 0
    const more = [
      hiddenCount > 0 ? `ほか ${hiddenCount} 件` : '',
      doneCount > 0 ? `済みにしたもの ${doneCount}` : '',
      isGoodTime ? `⚡ 投げどき ${spareCount}` : '',
      data.isFableReady && fableCount > 0 ? `Fable 使えます ${fableCount}` : '',
    ].filter(Boolean)
    const taskWidget = (
      <Box key="task-widget" flexDirection="column" borderStyle="round" borderColor="subtle" paddingX={1} overflow="hidden">
        <Box flexDirection="row" justifyContent="space-between" alignItems="center">
          <Text key="tw-counts" size="footnote" weight="semibold" dimColor>{`今やる ${nowCount}・あとで ${laterCount}・セッション ${sessionCount}${fableCount > 0 ? `・Fable 待ち ${fableCount}` : ''}`}</Text>
          <Button key="tw-fold" plain dimColor label={isFolded ? '▸' : '▾'} onPress={toggleFold} />
        </Box>
        <Input
          key={`tw-add-${quickKey}`}
          placeholder="＋ タスクを追加"
          submitLabel="追加"
          onSubmit={value => {
            const text = value.trim()
            if (!text) return
            void update($, addCount, n => n + 1) // 入力欄を空にする
            void send($, 'POST', '/api/tasks', { text, session_id: null, later: false })
          }}
        />
        {!isFolded && nowList.length === 0 && <Text dimColor size="footnote">今やることはありません。</Text>}
        {!isFolded && shownTasks.map(taskRow)}
        {!isFolded && (
          <Button key="tw-board" plain dimColor
            label={more.length > 0 ? `${more.join('・')}（ボードで見る）` : '整理・編集はボードで'}
            onPress={() => openInAppBrowser($)} />
        )}
      </Box>
    )

    const moving = [...groups.attention, ...groups.running]

    return (
      <Box flexDirection="column" gap={1}>
        {header}
        {err && <Text color="warning">{err}</Text>}
        {/* いちばん上は、いま動いているもの（要対応はその先頭）。ボードの狭い幅と同じ順 */}
        {moving.length > 0 ? section('いま動いている', moving, NOW_LIMIT) : <Text dimColor>いま動いているものはありません。</Text>}
        {taskWidget}
        {/* 自動タスク（スケジュール実行）は、要確認があるときだけ知らせる（予定の時刻に動いていない・止まっている）。一覧はボードで */}
        {data.autoAlerts > 0 && (
          <Box key="auto-line" flexDirection="row" gap={1} alignItems="center">
            <Box backgroundColor={TONE.attention.bg} paddingX={1}>
              <Text color={TONE.attention.fg} size="footnote" bold>自動タスク 要確認 {data.autoAlerts}</Text>
            </Box>
            <Button key="auto-open-board" plain dimColor label="🌐 ボードで見る" onPress={() => openInAppBrowser($)} />
          </Box>
        )}
        {section('これまでの応答（新しい順）', past, PAST_LIMIT)}
      </Box>
    )
  })
}
