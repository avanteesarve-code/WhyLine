import { useCallback, useEffect, useRef, useState } from 'react'

interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
}

interface Props {
  symbol: string | null
  onJump: (symbol: string, time: number) => void
}

const STARTER: ChatMessage = {
  role: 'assistant',
  content:
    'Ask about live prices, recent anomalies, or related news. I only use WhyLine tool data and treat news as context, not causation.',
}

export default function ChatPanel({ symbol, onJump }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([STARTER])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const listRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages, busy])

  const send = useCallback(
    async (text: string) => {
      const content = text.trim()
      if (!content || busy) return
      const next = [...messages, { role: 'user', content } as const]
      setMessages(next)
      setDraft('')
      setBusy(true)
      setError(null)
      try {
        const resp = await fetch('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ messages: next.slice(-12) }),
        })
        const body = (await resp.json().catch(() => ({}))) as { reply?: string; detail?: string }
        if (!resp.ok || typeof body.reply !== 'string') {
          throw new Error(body.detail || 'The assistant is unavailable.')
        }
        const reply = body.reply
        setMessages([...next, { role: 'assistant', content: reply }])
        const match = reply.match(/\b([A-Z]{2,10}USDT)-(\d{10,})\b/)
        if (match) onJump(match[1], Number(match[2]))
      } catch (err) {
        setError(err instanceof Error ? err.message : 'The assistant is unavailable.')
      } finally {
        setBusy(false)
      }
    },
    [busy, messages, onJump],
  )

  const quick = [
    symbol ? `What happened to ${symbol.replace(/USDT$/, '')} recently?` : 'Give me a market summary.',
    'Show the latest anomalies with real related news.',
  ]

  return (
    <section className="panel chat-panel">
      <header className="panel-title">
        <h2>Ask WhyLine</h2>
        <span className="panel-sub">tool-backed</span>
      </header>
      <div className="chat-messages" ref={listRef} aria-live="polite">
        {messages.map((m, i) => (
          <article key={i} className={`chat-msg chat-${m.role}`}>
            <p>{m.content}</p>
          </article>
        ))}
        {busy && (
          <article className="chat-msg chat-assistant chat-thinking">
            <p>Checking live data…</p>
          </article>
        )}
      </div>
      <div className="chat-quick">
        {quick.map((q) => (
          <button key={q} className="chat-chip" onClick={() => void send(q)} disabled={busy}>
            {q}
          </button>
        ))}
      </div>
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault()
          void send(draft)
        }}
      >
        <label className="sr-only" htmlFor="chat-input">
          Ask WhyLine
        </label>
        <input
          id="chat-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask about an anomaly, symbol, or related news…"
          maxLength={1200}
          disabled={busy}
        />
        <button type="submit" disabled={busy || !draft.trim()}>
          Send
        </button>
      </form>
      {error && <p className="chat-error" role="status">{error}</p>}
    </section>
  )
}
