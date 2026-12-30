export type BoardSession = {
  id: string
  state: string
  isInferred: boolean
  isAutomated: boolean
  stars: number
  title: string
  topic: string         // 作業名（そのセッションが何の作業か。まだ無ければ空）
  prompt: string        // 動いているものの、直近の指示の頭
  isAcked: boolean      // 「済み」の印
  cwd: string
  detail: string
  hint: string          // 最後の応答の文。長いものは頭だけ（hasMore）
  hasMore: boolean      // hint が頭だけか。全文は「全文を表示」で取りに行く
  updatedAt: number
  promptAt: number | null
  canSend: boolean
  webLink: string | null // claude.ai（Remote Control）のページの番地。つないだことのないセッションは null
  isAsleep: boolean     // PC で止まっている・Remote Control が入っていない（開いても読むだけになる）
  kind: string | null   // サーバーが決めた区画の種類（placing.py）。null は出さない
  label: string
  isStalled: boolean
  project: string       // フォルダ名（深いフォルダは「親/最後」）
  need: string | null   // 'ask'＝返事・作業が必要、'read'＝読むだけ、null＝まだ1行要約が無い
  ask: string           // 最後の応答の1行要約（求めていること。報告なら結論）
  asks: string[]        // 求めていることが2件以上あるときの箇条書き
  askKind: string       // question＝質問 / request＝お願い / review＝確認 / report＝報告
  askedAt: number | null // 最後の応答が終わった時刻
  isCarried: boolean    // 持ち越し（返事・作業が必要なまま、日をまたいだ）
  forced: string | null // 分け方を手で直した印
}

export type BoardTask = {
  id: number
  sessionId: string | null
  text: string
  isDone: boolean
  isImportant: boolean
  stars: number
  isLater: boolean
  doneAt: number | null
  day: string | null   // 文の先頭に書いた日付（YYYY-MM-DD。その作業をする日）
  createdAt: number
  position: number
  isSpare: boolean
  isFable: boolean     // Fable 待ち（Fable が使えるようになったら取り掛かる）
  sendState: string | null
  sendError: string | null
}

export type BoardUsage = { label: string; remaining: number; secondsLeft: number; projected: number; isGoodTime: boolean; isFresh: boolean }

// autoAlerts：要確認の自動タスクの数（予定の時刻に動いていない・実行が止まっている）。一覧はボードで
export type Board = { sessions: BoardSession[]; tasks: BoardTask[]; tzOffset: number; usage: BoardUsage | null; isFableReady: boolean; pendingSummaries: number; autoAlerts: number }

declare module 'claude-code' {
  interface PluginState {
    'session-board': { board: Shaped<Board | null>; error: string | null; tick: number; expanded: string[]; fullText: Record<string, string>; taskOpen: number | null; addCount: number; paneOpen: boolean; taskFold: boolean }
  }
}
