import { AnimatePresence, motion } from 'framer-motion'
import { ArrowUp, Check, Loader2, RotateCcw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import type { AgentEvent, ChatMessage } from '@/lib/types'
import { cn } from '@/lib/utils'

const EXAMPLES = [
  'Studio or 1BR under $2k within 10 min of Caltrain, bright and quiet',
  '2 bedroom in the Mission or Noe Valley under $4,200, pet friendly with a yard',
  '1BR under $2,800 within a 20 minute bike ride of UCSF Parnassus',
  'What can you do?',
]

// Friendly names for the live steps. Nodes not listed here stay out of it.
const STEP_LABELS: Record<string, string> = {
  route: 'Understanding your request',
  parse_filters: 'Reading your criteria',
  'tool:search_listings': 'Searching listings',
  'tool:get_commute': 'Checking commutes',
  'tool:get_building_record': 'Pulling building records',
  'tool:get_deal_rating': 'Comparing rent with the area',
  rank: 'Ranking the matches',
  relax: 'Exploring alternatives',
  summarize: 'Writing the summary',
  answer_question: 'Answering',
  draft: 'Drafting',
  output_guard: 'Checking the reply',
}

export function stepLine(events: AgentEvent[]): string[] {
  const steps: string[] = []
  for (const e of events) {
    const label = STEP_LABELS[e.node]
    if (label && steps[steps.length - 1] !== label) steps.push(label)
  }
  return steps
}

interface Props {
  messages: ChatMessage[]
  loading: boolean
  liveEvents: AgentEvent[]
  error: string | null
  onSend: (text: string) => void
  onRetry: () => void
}

export function Chat({ messages, loading, liveEvents, error, onSend, onRetry }: Props) {
  const [text, setText] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const steps = stepLine(liveEvents)

  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [messages.length, loading, steps.length])

  const send = () => {
    const t = text.trim()
    if (!t || loading) return
    onSend(t)
    setText('')
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-6">
        {messages.length === 0 && !loading && (
          <div>
            <h1 className="font-display text-[34px] font-semibold leading-[1.05] tracking-tight">Tell me about the place you want.</h1>
            <p className="mt-3 text-[15px] leading-relaxed text-muted-foreground">
              Budget, bedrooms, neighborhood, commute, anything else that matters. You get a ranked shortlist with scam checks, each building's record and a draft message to the landlord.
            </p>
            <p className="mb-2.5 mt-7 text-sm font-medium">Or start from one of these</p>
            <div className="space-y-2">
              {EXAMPLES.map((ex) => (
                <button key={ex} type="button" onClick={() => onSend(ex)}
                  className="block w-full rounded-xl bg-canvas px-4 py-3 text-left text-[14.5px] leading-snug transition-colors hover:bg-muted">
                  {ex}
                </button>
              ))}
            </div>
          </div>
        )}
        <AnimatePresence initial={false}>
          {messages.map((m, i) => (
            <motion.div key={i} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.18 }} className={cn('flex', m.role === 'user' && 'justify-end')}>
              {m.role === 'user' ? (
                <div className="max-w-[85%] whitespace-pre-wrap rounded-[20px] rounded-br-md bg-foreground px-4 py-2.5 text-[15px] leading-relaxed text-background">{m.content}</div>
              ) : (
                <div className={cn('whitespace-pre-wrap text-[15px] leading-[1.65]', m.kind === 'error' && 'rounded-xl bg-red-50 px-4 py-3 text-red-800')}>{m.content}</div>
              )}
            </motion.div>
          ))}
        </AnimatePresence>
        {loading && (
          <ol className="space-y-2" aria-live="polite">
            {(steps.length ? steps : ['Starting']).map((s, i, all) => {
              const current = i === all.length - 1
              return (
                <li key={i} className={cn('flex items-center gap-2.5 text-sm', current ? 'font-medium text-foreground' : 'text-muted-foreground')}>
                  {current ? <Loader2 className="size-4 animate-spin text-accent" /> : <Check className="size-4 text-bay" />}
                  {s}
                </li>
              )
            })}
          </ol>
        )}
        {error && (
          <div className="flex items-start justify-between gap-3 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-800" role="alert">
            <span>{error}</span>
            <button type="button" onClick={onRetry} className="flex shrink-0 items-center gap-1 font-semibold underline-offset-2 hover:underline"><RotateCcw className="size-3.5" />Try again</button>
          </div>
        )}
        <div ref={end} />
      </div>
      <form className="p-4 pt-2" onSubmit={(e) => { e.preventDefault(); send() }}>
        <div className="flex items-end gap-2 rounded-3xl border border-foreground/15 bg-background py-2 pl-5 pr-2 shadow-card transition-colors focus-within:border-foreground/50">
          <textarea
            value={text} rows={1} maxLength={1200} placeholder="Describe your ideal apartment" aria-label="Message"
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }}
            className="max-h-36 min-h-9 flex-1 resize-none bg-transparent py-1.5 text-[15px] leading-6 outline-none placeholder:text-muted-foreground"
          />
          <Button type="submit" size="icon" disabled={loading || !text.trim()} aria-label="Send"><ArrowUp /></Button>
        </div>
        {text.length > 900 && <p className={cn('mt-1.5 pr-3 text-right text-xs text-muted-foreground', text.length > 1000 && 'text-red-600')}>{text.length} / 1000</p>}
      </form>
    </div>
  )
}
