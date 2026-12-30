import { expect, mock, test } from 'claude-code/testing'

// パネルが描けなくなる不具合（同じ名前の部品が2つ出る）を防ぐためのテスト。
// ボードのサーバーの代わりに、決まった中身を返す。
const NOW = 1_800_000_000
const STATE = {
  tz_offset: 32400,
  sessions: [
    { session_id: 's1', state: 'idle', title: 'サンプル業務', cwd: 'C:/projects/a', updated_at: NOW - 60, stars: 0, kind: 'idle', label: '完了', lane: 'you', project: 'a' },
    { session_id: 's2', state: 'idle', title: '保留のセッション', cwd: 'C:/projects/b', updated_at: NOW - 9 * 3600, stars: 0, kind: 'parked', label: '保留', lane: 'done', project: 'b' },
    { session_id: 's3', state: 'ended', title: '終了したセッション', cwd: 'C:/projects/c', updated_at: NOW - 3600, stars: 0, kind: 'ended', label: '終了', lane: 'done', project: 'c' },
  ],
  tasks: [
    { id: 1, session_id: null, text: '受信箱のタスク', done: 0, important: 0, later: 0, created_at: NOW - 600, position: 20 },
    { id: 5, session_id: null, text: '1行目' + String.fromCharCode(10) + '2行目', done: 0, important: 0, later: 1, created_at: NOW - 100, position: 1 },
    { id: 2, session_id: null, text: '受信箱のタスク2', done: 0, important: 0, later: 0, created_at: NOW - 500, position: 10 },
    { id: 4, session_id: null, text: '星付きのタスク', done: 0, important: 1, later: 0, created_at: NOW - 400, position: 5 },
    { id: 3, session_id: 's1', text: 'セッションのタスク', done: 0, important: 2, later: 0, created_at: NOW - 300 },
  ],
}

const PANE = {
  plugin: 'session-board',
  component: 'Pane',
  requestId: 'session-board',
  props: {
    title: 'セッションボード',
    isFocused: false,
    bodyColumns: 60,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 60 },
    view: {},
  },
} as const

// アプリの代わり。パネルの開け閉めと、サーバーへ送った変更（PATCH）を覚えておく
function engine(on: any, state: any = STATE, route?: (url: string) => unknown) {
  const sent: { url: string; body: any }[] = []
  const posted: { url: string; body: any }[] = []  // POST（済みなど）
  const urls: string[] = []  // 取りに行った先
  let open = false
  on('http.fetch', (_: any, e: any) => {
    urls.push(e.url)
    const other = route?.(e.url)  // 状態のほかに返すもの（応答の全文など）
    if (other !== undefined) return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(other) } }
    if (e.init?.method === 'PATCH') sent.push({ url: e.url, body: JSON.parse(e.init.body) })
    if (e.init?.method === 'POST' && e.init.body) posted.push({ url: e.url, body: JSON.parse(e.init.body) })
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(state) } }
  })
  on('clock.every', () => ({ value: null }))
  on('clock.after', () => ({ value: null }))
  on('store.get', () => ({ value: undefined }))
  on('store.set', () => ({ value: undefined }))
  on('command.register', () => ({ value: { command: 'board' } }))
  on('ui.open', () => { open = true; return { value: { isPlaced: true } } })
  on('ui.close', () => { open = false; return { value: undefined } })
  on('ui.panes', () => ({ value: open ? [{ id: 'session-board' }] : [] }))
  on('clock.now', () => ({ value: NOW * 1000 }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  // パネルの下でアプリが描くもの（このテストでは空）
  on('ui.render', ($: any, e: any) => { const { Text } = $.ui.resolve(e); return <Text>engine</Text> })
  return { sent, posted, urls }
}

test('プロンプトの上のボタンは、このセッションでパネルが開いているかで「表示／隠す」が決まる', async ($, on) => {
  engine(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount({ plugin: 'session-board', component: 'AbovePrompt', props: {}, surface: 'desktop' } as any)
  expect((await band.find({ key: 'toggle-board' }))?.text).toBe('ボードを隠す')
  await band.press({ key: 'toggle-board' })
  expect((await band.find({ key: 'toggle-board' }))?.text).toBe('ボードを表示')
  await band.press({ key: 'toggle-board' })
  expect((await band.find({ key: 'toggle-board' }))?.text).toBe('ボードを隠す')
  await band.unmount()
})

test('「ブラウザで開く」：ボードのタブが無ければ開き、ブラウザのペインを前に出す', async ($, on) => {
  engine(on)
  const calls: any[] = []
  let opened = false
  on('tool.list', () => ({ value: ['Read', 'mcp__Claude_Browser__preview_start', 'mcp__Claude_Browser__tabs_context', 'mcp__Claude_Browser__tabs_select', 'mcp__Claude_Browser__navigate', 'mcp__ccd_view__show_pane'].map(name => ({ name })) }))
  on('tool.call', (_: any, e: any) => {
    calls.push(e)
    if (e.tool.endsWith('preview_start')) opened = true
    if (e.tool.endsWith('tabs_context') && opened) return { result: { text: '{"browserOpen":true,"tabs":[{"tabId":"t1","origin":"https://example.com","isActive":true},{"tabId":"t2","origin":"http://localhost:4777","isActive":false}]}' } }
    if (e.tool.endsWith('tabs_context')) return { result: { text: '{"browserOpen":true,"tabs":[{"tabId":"t1","origin":"https://example.com","isActive":true}]}\nThe pane is hidden.' } }
    return { result: { text: 'ok' } }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'open-in-app' })
  // 開いたあと、もう一度探して、ペインを出してからボードのタブ（t2）を前に出す
  expect(calls.map(c => c.tool)).toEqual(['mcp__Claude_Browser__tabs_context', 'mcp__Claude_Browser__preview_start', 'mcp__Claude_Browser__tabs_context', 'mcp__ccd_view__show_pane', 'mcp__Claude_Browser__tabs_select'])
  expect(calls[1]).toMatchObject({ url: 'http://localhost:4777/' })
  expect(calls[3]).toMatchObject({ pane: 'preview' })
  expect(calls[4]).toMatchObject({ tabId: 't2' })
  await ui.unmount()
})

test('「ブラウザで開く」：ボードのタブがもうあれば、新しく開かずに前に出す', async ($, on) => {
  engine(on)
  const calls: any[] = []
  on('tool.list', () => ({ value: ['mcp__Claude_Browser__preview_start', 'mcp__Claude_Browser__tabs_context', 'mcp__Claude_Browser__tabs_select', 'mcp__Claude_Browser__navigate', 'mcp__ccd_view__show_pane'].map(name => ({ name })) }))
  on('tool.call', (_: any, e: any) => {
    calls.push(e)
    if (e.tool.endsWith('tabs_context')) return { result: { text: '{"browserOpen":true,"tabs":[{"tabId":"b7","origin":"http://localhost:4777","isActive":false}]}' } }
    return { result: { text: 'ok' } }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'open-in-app' })
  expect(calls.map(c => c.tool)).toEqual(['mcp__Claude_Browser__tabs_context', 'mcp__ccd_view__show_pane', 'mcp__Claude_Browser__tabs_select'])
  expect(calls[2]).toMatchObject({ tabId: 'b7' })
  await ui.unmount()
})

test('見張り専用：編集・並べ替え・星・あとで・⚡・削除・非表示の操作は出さない（ボードでする）', async ($, on) => {
  engine(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const keys = (await ui.findAll({ type: 'Button' })).map((b: any) => String(b.key ?? ''))
  for (const prefix of ['tw-edit-', 'tw-later-', 'tw-up-', 'tw-down-', 'tw-del-', 'tw-spare-', 'tw-tstar-', 'tw-tab-', 'star-', 'hide-s', 'plus-', 'task-check-', 'toggle-compact']) {
    expect(keys.filter(k => k.startsWith(prefix))).toEqual([])
  }
  // セッションに付いた「次にやること」は件数だけ
  expect(await ui.find({ type: 'Text', text: /☐ 次にやること 1/ })).toBeDefined()
  await ui.unmount()
})

test('タスク欄：「今やる」を 星 → 手で決めた順 に出す。☐ で完了、文を押すと全文', async ($, on) => {
  const state = { ...STATE, tasks: [...STATE.tasks,
    { id: 6, session_id: null, text: '1行目' + String.fromCharCode(10) + '2行目', done: 0, important: 0, later: 0, created_at: NOW - 90, position: 15 }] }
  const { sent } = engine(on, state)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /^今やる / }))?.text).toBe('今やる 4・あとで 1・セッション 1')
  // 並び：★の 4 → position の小さい順（2 → 6 → 1）。「あとで」（5）とセッションのもの（3）は出さない
  const rows = (await ui.findAll({ type: 'Button' })).map((b: any) => String(b.key ?? '')).filter(k => k.startsWith('tw-text-'))
  expect(rows).toEqual(['tw-text-4', 'tw-text-2', 'tw-text-6', 'tw-text-1'])
  // 複数行のタスクは、ふだん1行目だけ。押すと全文
  expect((await ui.find({ key: 'tw-text-6' }))?.text).toBe('1行目 …（2行）')
  expect(await ui.find({ type: 'Text', text: /2行目/ })).toBeUndefined()
  await ui.press({ key: 'tw-text-6' })
  expect(sent).toEqual([])
  expect(await ui.find({ type: 'Text', text: /2行目/ })).toBeDefined()
  // ☐ で完了
  await ui.press({ key: 'tw-check-2' })
  expect(sent).toEqual([{ url: 'http://127.0.0.1:4777/api/tasks/2', body: { done: true } }])
  await ui.unmount()
})

test('プロンプトの上の 🌐 で、アプリのブラウザにボードを開く', async ($, on) => {
  engine(on)
  const calls: any[] = []
  on('tool.list', () => ({ value: ['mcp__Claude_Browser__preview_start', 'mcp__Claude_Browser__tabs_context', 'mcp__Claude_Browser__tabs_select', 'mcp__ccd_view__show_pane'].map(name => ({ name })) }))
  on('tool.call', (_: any, e: any) => { calls.push(e); return { result: { text: '{"browserOpen":true,"tabs":[]}' } } })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount({ plugin: 'session-board', component: 'AbovePrompt', props: {}, surface: 'desktop' } as any)
  expect((await band.find({ key: 'open-board-browser' }))?.text).toBe('🌐')
  await band.press({ key: 'open-board-browser' })
  expect(calls.some(c => c.tool.endsWith('preview_start') && c.url === 'http://localhost:4777/')).toBe(true)
  expect(calls.some(c => c.tool.endsWith('show_pane'))).toBe(true)
  await band.unmount()
})

test('これまでの応答は、保留・終了も含めて、新しい順に並ぶ', async ($, on) => {
  engine(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /いま動いているものはありません/ })).toBeDefined()
  expect((await ui.findAll({ type: 'Button', text: '済み' })).map((b: any) => String(b.key))).toEqual(['ack-s1', 'ack-s3', 'ack-s2'])
  await ui.unmount()
})

// ⚡ 余力タスク用：使用量（投げどき）と、送れるセッション・⚡ の付いたタスクを足した中身
const SPARE_STATE = {
  ...STATE,
  sessions: STATE.sessions.map(s => (s.session_id === 's1' ? { ...s, can_send: true } : s)),
  tasks: [...STATE.tasks, { id: 7, session_id: 's1', text: '余力でやる指示', done: 0, important: 0, later: 0, created_at: NOW - 50, position: 0, spare: 1 }],
  usage: { label: '週', remaining: 30, seconds_left: 4 * 3600, projected: 72, good_time: true, fresh: true },
}

function spareEngine(on: any, sends: any[] = [], ownClock = true) {
  const sent: { url: string; body: any }[] = []
  const tools: any[] = []
  on('http.fetch', (_: any, e: any) => {
    if (e.init?.method === 'PATCH' || e.url.endsWith('/sent')) sent.push({ url: e.url, body: JSON.parse(e.init.body) })
    if (e.url.endsWith('/api/sends/claim')) {
      const out = sends.splice(0)
      return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ sends: out }) } }
    }
    // 送る依頼が残っている間は、ボードの状態にも「送る依頼あり」が載る（パネルはそのときだけ引き取りに行く）
    const state = sends.length
      ? { ...SPARE_STATE, tasks: SPARE_STATE.tasks.map(t => (t.id === sends[0].task_id ? { ...t, send_state: 'requested' } : t)) }
      : SPARE_STATE
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify(state) } }
  })
  if (ownClock) {
    on('clock.every', () => ({ value: null }))
    on('clock.after', () => ({ value: null }))
    on('clock.now', () => ({ value: NOW * 1000 }))
  }
  on('store.get', () => ({ value: undefined }))
  on('store.set', () => ({ value: undefined }))
  on('command.register', () => ({ value: { command: 'board' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.close', () => ({ value: undefined }))
  on('ui.panes', () => ({ value: [] }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('session.id', () => ({ value: 'cli-self' }))
  on('tool.list', () => ({ value: ['mcp__ccd_session_mgmt__send_message', 'mcp__ccd_session_mgmt__get_session', 'mcp__ccd_session_mgmt__get_usage'].map(name => ({ name })) }))
  on('tool.call', (_: any, e: any) => {
    tools.push(e)
    if (e.tool.endsWith('get_session')) return { result: { text: '{"sessionId":"local_self","link":"claude://x"}' } }
    if (e.tool.endsWith('send_message')) return { result: { text: 'ok (delivery: queued; message_id: m1)' } }
    return { result: { text: '{}' } }
  })
  on('ui.render', ($: any, e: any) => { const { Text } = $.ui.resolve(e); return <Text>engine</Text> })
  return { sent, tools }
}

test('⚡：パネルには「投げどき」の件数だけ出す（付ける・送るはボードで）', async ($, on) => {
  spareEngine(on)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ key: 'tw-board' }))?.text).toBe('⚡ 投げどき 1（ボードで見る）')
  expect(await ui.find({ key: 'tw-send-7' })).toBeUndefined()
  await ui.unmount()
})

test('▶ で頼まれた指示は、パネルがそのセッションへ送り、結果をボードへ返す', async ($, on) => {
  const clock = mock.clock(on, { now: NOW * 1000 })
  const { sent, tools } = spareEngine(on, [{ task_id: 7, app_id: 'local_other', session_id: 's1', text: '余力でやる指示' }], false)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const band = await $.ui.mount({ plugin: 'session-board', component: 'AbovePrompt', props: {}, surface: 'desktop' } as any)
  expect(await band.find({ type: 'Text', text: /⚡ 投げどき 1/ })).toBeDefined()
  await band.unmount()
  // 5秒ごとの見回りを進める
  await clock.advance(6000)
  const call = tools.find(t => t.tool.endsWith('send_message'))
  expect(call).toMatchObject({ session_id: 'local_other' })
  // 指示の本文に、「送り元への返信は不要。結果はこのセッションに残す」の一文が付く
  expect(call.message.startsWith('余力でやる指示')).toBe(true)
  expect(call.message).toContain('送り元のセッションへの返信や報告は不要です')
  expect(sent).toContainEqual({ url: 'http://127.0.0.1:4777/api/tasks/7/sent', body: { ok: true, error: '' } })
})

test('応答のあと裏で作業が動いているセッションは、「裏で作業中」として実行中の区画に出る', async ($, on) => {
  engine(on, {
    ...STATE,
    sessions: [...STATE.sessions, { session_id: 's4', state: 'background', title: 'サンプル案件', cwd: 'C:/projects/d',
      updated_at: NOW - 20 * 60, stars: 0, detail: '裏で作業中（1件）: PowerShell: 取り直し', kind: 'running', label: '裏で作業中', lane: 'claude', project: 'd' }],
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  // 20分たっても「応答なし?」にならない
  expect(await ui.find({ type: 'Text', text: /裏で作業中/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /応答なし/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /いま動いている.*1/ })).toBeDefined()
  await ui.unmount()
})

test('タスク欄は小さく保つ：「今やる」5件まで、残りは件数だけ出してボードへ。▾ でたたむ', async ($, on) => {
  const many = Array.from({ length: 10 }, (_, i) => ({ id: 100 + i, session_id: null, text: `たくさんのタスク${i}`, done: 0, important: 0,
    later: 0, created_at: NOW - 1000 - i, position: 100 + i }))
  const { posted } = engine(on, { ...STATE, tasks: [...STATE.tasks, ...many] })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const rows = async () => (await ui.findAll({ type: 'Button' })).filter((b: any) => String(b.key ?? '').startsWith('tw-text-')).length
  // 今やるは 13件。出すのは5件
  expect(await rows()).toBe(5)
  expect((await ui.find({ key: 'tw-board' }))?.text).toBe('ほか 8 件（ボードで見る）')
  // 追加欄は1行。足したものは「今やる」に入る
  const add: any = await ui.find({ key: 'tw-add-0' })
  expect(add?.props?.placeholder).toBe('＋ タスクを追加')
  await ui.input({ key: 'tw-add-0', text: '新しいタスク' })
  expect(posted).toContainEqual({ url: 'http://127.0.0.1:4777/api/tasks', body: { text: '新しいタスク', session_id: null, later: false } })
  // ▾ でたたむ：件数と追加欄だけ
  await ui.press({ key: 'tw-fold' })
  expect(await rows()).toBe(0)
  expect(await ui.find({ type: 'Input' })).toBeDefined()
  expect((await ui.find({ key: 'tw-fold' }))?.text).toBe('▸')
  await ui.unmount()
})

test('「済み」：押すとサーバーへ知らせる。済みにしたものは、その場所に「済み」の目印で残る', async ($, on) => {
  const state = { ...STATE, sessions: [...STATE.sessions,
    { session_id: 's5', state: 'idle', title: '済みのセッション', cwd: 'C:/projects/e', updated_at: NOW - 600, stars: 0, kind: 'acked', acked: true, label: '済み', lane: 'done', project: 'e' }] }
  const { posted } = engine(on, state)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'ack-s1' })
  expect(posted).toContainEqual({ url: 'http://127.0.0.1:4777/api/sessions/s1/ack', body: { acked: true } })
  expect(await ui.find({ type: 'Text', text: /済みのセッション/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^済み$/ })).toBeDefined()
  expect(await ui.find({ key: 'ack-s5' })).toBeUndefined()
  await ui.unmount()
})

test('カード：セッション名（小さく）・作業名・1行要約。種類は目印だけで、報告も同じ一覧に並ぶ', async ($, on) => {
  const state = { ...STATE, sessions: [
    { session_id: 'q1', state: 'idle', title: '申込の件', topic: '申込書の押印と下書き', ask_kind: 'request', cwd: 'C:/projects/q', updated_at: NOW - 600, stars: 0, kind: 'idle', label: 'お願い 2件', lane: 'you', project: 'q',
      hint: '下書きと申込書の準備まで進めました。' + String.fromCharCode(10) + '（長い本文）', need: 'ask', ask: '申込書に押印して、下書きを送信してください。', asks: ['申込書に押印する', '下書きを送信する'] },
    { session_id: 'r1', state: 'idle', title: '在庫の件', cwd: 'C:/projects/r', updated_at: NOW - 300, stars: 0, kind: 'idle', label: '報告', lane: 'you', project: 'r',
      hint: '切り替え終わりました。', need: 'read', ask: '在庫の切り替えが終わりました。', asks: [] },
  ] }
  engine(on, state)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /申込書に押印して、下書きを送信してください。/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /・申込書に押印する/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^お願い$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^申込の件$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^申込書の押印と下書き$/ })).toBeDefined()
  // 応答の文は、ふだんは出さない。「全文を表示」で出る
  expect(await ui.find({ type: 'Text', text: /長い本文/ })).toBeUndefined()
  await ui.press({ key: 'expand-q1' })
  expect(await ui.find({ type: 'Text', text: /長い本文/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /在庫の切り替えが終わりました。/ })).toBeDefined()
  await ui.unmount()
})

test('「開く」：claude.ai のセッションの番地があるカードにだけ出す。止まっているものは「読む」', async ($, on) => {
  const url = 'https://claude.ai/code/session_01AAAAAAAAAAAA'
  const state = { ...STATE, sessions: [
    { ...STATE.sessions[0], session_id: 'w1', web_link: url, phone: 'on' },
    { ...STATE.sessions[0], session_id: 'w2', web_link: url + 'B', phone: 'sleep' },
    { ...STATE.sessions[0], session_id: 'w3', web_link: 'javascript:alert(1)', phone: 'on' },
    { ...STATE.sessions[0], session_id: 'w4' },
  ] }
  engine(on, state)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const links = (await ui.findAll({ type: 'Link' })).filter((l: any) => String(l.props?.href ?? '').startsWith('https://claude.ai/'))
  expect(links.map((l: any) => [l.props.href, (l.children ?? []).join('')])).toEqual([[url, '開く'], [url + 'B', '読む']])
  await ui.unmount()
})

test('配信は、パネル向けに絞ったものを取る。頭だけの応答は、「全文を表示」で全文を取りに行く', async ($, on) => {
  const state = { ...STATE, auto_alerts: 2, sessions: [
    { session_id: 'h1', state: 'idle', title: '長い応答', cwd: 'C:/projects/h', updated_at: NOW - 600, stars: 0, kind: 'idle', label: '完了', lane: 'you', project: 'h',
      hint: '応答の頭…', hint_more: true },
  ] }
  const { urls } = engine(on, state, url => (url.endsWith('/api/sessions/h1/hint') ? { hint: '応答の頭から、最後の行まで' } : undefined))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(urls.some(u => u.startsWith('http://127.0.0.1:4777/api/state?view=panel'))).toBe(true)
  expect(urls.some(u => u === 'http://127.0.0.1:4777/api/state')).toBe(false)
  expect(await ui.find({ type: 'Text', text: /自動タスク 要確認 2/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /応答の頭…/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /最後の行まで/ })).toBeUndefined()
  await ui.press({ key: 'expand-h1' })
  expect(urls).toContain('http://127.0.0.1:4777/api/sessions/h1/hint')
  expect(await ui.find({ type: 'Text', text: /最後の行まで/ })).toBeDefined()
  await ui.unmount()
})

test('まだ1行にまとめていない応答があれば、パネルが引き取って小さいモデルに聞き、答えをボードへ返す', async ($, typedOn) => {
  const on: any = typedOn  // アプリの代わりの返事は、形を省いて書く
  const posted: { url: string; body: any }[] = []
  const asked: any[] = []
  let claimed = false
  on('http.fetch', (_: any, e: any) => {
    const body = e.init?.body ? JSON.parse(e.init.body) : null
    if (e.init?.method === 'POST') posted.push({ url: e.url, body })
    if (e.url.endsWith('/api/summaries/claim')) {
      const item = claimed ? null : { session_id: 's1', stamp: 123.5, model: 'haiku', max_tokens: 500, system: '決まり', prompt: '<response>本文</response>' }
      claimed = true
      return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ item }) } }
    }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ ...STATE, pending_summaries: claimed ? 0 : 1 }) } }
  })
  on('model.complete', (_: any, e: any) => {
    asked.push(e)
    return { value: { isAnswered: true, text: '{"kind":"report","ask":"終わりました。","asks":[]}', usage: { input_tokens: 10, output_tokens: 5 } } }
  })
  on('clock.every', () => ({ value: null }))
  on('clock.after', () => ({ value: null }))
  on('store.get', () => ({ value: undefined }))
  on('store.set', () => ({ value: undefined }))
  on('command.register', () => ({ value: { command: 'board' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.panes', () => ({ value: [] }))
  on('clock.now', () => ({ value: NOW * 1000 }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('ui.render', ($: any, e: any) => { const { Text } = $.ui.resolve(e); return <Text>engine</Text> })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await expect(ui.drawn()).resolves.toBeDefined()
  expect(asked.length).toBe(1)
  expect(asked[0]).toMatchObject({ model: 'haiku', system: '決まり', prompt: '<response>本文</response>' })
  expect(posted).toContainEqual({ url: 'http://127.0.0.1:4777/api/sessions/s1/summary',
    body: { stamp: 123.5, reply: '{"kind":"report","ask":"終わりました。","asks":[]}', error: '' } })
  await ui.unmount()
})

test('並び：種類や星によらず、応答が終わった時刻の新しい順。出すのは8件まで', async ($, on) => {
  const base = { state: 'idle', cwd: 'C:/projects/x', stars: 0, kind: 'idle', lane: 'you', project: 'x', hint: '本文', asks: [] }
  const extra = ['e1', 'e2', 'e3'].map((id, i) => (
    { ...base, session_id: id, title: `さらに古いお願い${i}`, label: 'お願い', updated_at: NOW - 20000 - i, asked_at: NOW - 20000 - i, need: 'ask', ask_kind: 'request', ask: '古いお願いです。' }))
  const state = { ...STATE, sessions: [
    { ...base, session_id: 'old', title: '古いお願い', label: 'お願い', updated_at: NOW - 3000, asked_at: NOW - 3000, need: 'ask', ask_kind: 'request', ask: '古いお願いです。' },
    { ...base, session_id: 'new', title: '新しいお願い', label: 'お願い', updated_at: NOW - 60, asked_at: NOW - 60, need: 'ask', ask_kind: 'request', ask: '新しいお願いです。' },
    { ...base, session_id: 'q', title: '質問', label: '質問', updated_at: NOW - 6000, asked_at: NOW - 6000, need: 'ask', ask_kind: 'question', ask: 'どちらにしますか。' },
    { ...base, session_id: 'star', title: '星つき', label: '確認', stars: 2, updated_at: NOW - 9000, asked_at: NOW - 9000, need: 'ask', ask_kind: 'review', ask: '画面を確かめてください。' },
    { ...base, session_id: 'carry', title: '持ち越し分', label: 'お願い', state: 'ended', updated_at: NOW - 3600, asked_at: NOW - 30 * 3600, need: 'ask', ask_kind: 'request', ask: '昨日のお願いです。', carried: true },
    { ...base, session_id: 'rep', title: '報告', label: '報告', updated_at: NOW - 30, asked_at: NOW - 30, need: 'read', ask_kind: 'report', ask: '終わりました。' },
    ...extra,
  ] }
  engine(on, state)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  // 9件のうち8件まで。持ち越し（いちばん古い）だけが「ほか 1 件」になる
  const acks = (await ui.findAll({ type: 'Button', text: '済み' })).map((b: any) => String(b.key))
  expect(acks).toEqual(['ack-rep', 'ack-new', 'ack-old', 'ack-q', 'ack-star', 'ack-e1', 'ack-e2', 'ack-e3'])
  expect(await ui.find({ type: 'Text', text: /ほか 1 件（ブラウザで表示）/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /昨日のお願いです。/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /★★/ })).toBeDefined()  // 星は見るだけ（付け外しはボードで）
  await ui.unmount()
})


test('自動タスク：要確認（予定の時刻に動いていない・止まっている）があるときだけ、件数を出す', async ($, on) => {
  const auto = (status: string) => ({ id: status, title: `自動 ${status}`, status, label: status })
  engine(on, { ...STATE, autotasks: [auto('attention'), auto('ask'), auto('ok'), auto('paused')] })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /自動タスク 要確認 1/ })).toBeDefined()
  expect(await ui.find({ key: 'auto-open-board' })).toBeDefined()
  await ui.unmount()
})

test('自動タスク：要確認が無ければ、何も出さない', async ($, on) => {
  engine(on, { ...STATE, autotasks: [{ id: 'a', title: '自動', status: 'ok', label: '完了' }] })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /自動タスク/ })).toBeUndefined()
  await ui.unmount()
})

test('日付つきタスク：今日のものに「今日」、過ぎたものに「過ぎた」の印。先の日付には出さない', async ($, on) => {
  // NOW（UTC 2027-01-15 08:00）は、日本時間（tz_offset 32400）で 2027-01-15 17:00
  const task = (id: number, text: string, day: string | null) => ({ id, session_id: null, text, done: 0, important: 0, later: 0, created_at: NOW - id, position: id, day })
  engine(on, { ...STATE, tasks: [task(1, '1/15 今日の件', '2027-01-15'), task(2, '1/14 昨日の件', '2027-01-14'), task(3, '1/20 先の件', '2027-01-20'), task(4, '日付なし', null)] })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.findAll({ type: 'Text', text: /^今日$/ })).length).toBe(1)
  expect((await ui.findAll({ type: 'Text', text: /^過ぎた$/ })).length).toBe(1)
  await ui.unmount()
})

test('Fable 待ち：「今やる」には出さず件数だけ。日付の来たものは「今やる」にも出す', async ($, on) => {
  const task = (id: number, text: string, extra: any = {}) => ({ id, session_id: null, text, done: 0, important: 0, later: 0, created_at: NOW - id, position: id, day: null, ...extra })
  const tasks = [task(1, 'ふつうのタスク'), task(2, 'Fable の件', { model: 'fable' }), task(3, 'セッションの Fable の件', { model: 'fable', session_id: 's1' }),
    task(4, '1/15 日付の来た Fable の件', { model: 'fable', day: '2027-01-15' })]
  const state: any = { ...STATE, tasks, fable: { state: 'low', remaining: 8 } }
  engine(on, state)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const rows = async () => (await ui.findAll({ type: 'Button' })).map((b: any) => String(b.key ?? '')).filter(k => k.startsWith('tw-text-')).sort()
  expect(await rows()).toEqual(['tw-text-1', 'tw-text-4'])
  expect(await ui.find({ type: 'Text', text: /^今やる 2・あとで 0・セッション 0・Fable 待ち 3$/ })).toBeDefined()
  expect((await ui.find({ key: 'tw-board' }))?.text).toBe('整理・編集はボードで')
  await ui.unmount()
})

test('Fable 待ち：使えるようになったら、件数をボードへの案内に出す', async ($, on) => {
  engine(on, { ...STATE, tasks: [{ id: 2, session_id: null, text: 'Fable の件', done: 0, important: 0, later: 0, created_at: NOW, position: 1, model: 'fable' }],
    fable: { state: 'ready', remaining: 100 } })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ key: 'tw-board' }))?.text).toBe('Fable 使えます 1（ボードで見る）')
  await ui.unmount()
})

test('/board q：待ちの列を、表示だけの文で返す（パネルは開け閉めしない）。語がなければ、これまでどおり開け閉めする', async ($, on) => {
  const { urls } = engine(on, STATE, url => (url.includes('/api/queue') ? { text: 'セッションボード：待ちの列\n1. サンプル業務（質問・5分前）' } : undefined))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const q = await $.command.run({ command: 'board', args: 'q' })
  expect(q.text).toContain('待ちの列')
  expect(q.isTextDisplayOnly).toBe(true)
  expect(urls.some(u => u.endsWith('/api/queue'))).toBe(true)
  const t = await $.command.run({ command: 'board' })
  expect(t.text).toMatch(/セッションボードを(表示しました|隠しました)。/)
  expect(t.isTextDisplayOnly).toBeUndefined()
})

test('/board q：ボードに届かないときは、その旨を返す', async ($, on) => {
  engine(on, STATE, url => (url.includes('/api/queue') ? { text: '' } : undefined))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const q = await $.command.run({ command: 'board', args: '列' })
  expect(q.text).toContain('待ちの列を取れませんでした')
})
