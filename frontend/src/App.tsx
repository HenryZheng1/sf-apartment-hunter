import { RotateCcw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Chat } from '@/components/Chat'
import { DraftDialog } from '@/components/DraftDialog'
import { FilterChips } from '@/components/FilterChips'
import { MapView } from '@/components/MapView'
import { AgentLog, Flagged, Shortlist } from '@/components/Panels'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api'
import type { AgentEvent, ChatMessage, ChatResponse, Filters, Listing } from '@/lib/types'

const newSessionId = () => 's-' + crypto.randomUUID().replace(/-/g, '').slice(0, 20)

function useSessionId(): [string, () => void] {
  const [id, setId] = useState(() => {
    const saved = localStorage.getItem('sf-apt-session')
    if (saved) return saved
    const fresh = newSessionId()
    localStorage.setItem('sf-apt-session', fresh)
    return fresh
  })
  const reset = () => { const fresh = newSessionId(); localStorage.setItem('sf-apt-session', fresh); setId(fresh) }
  return [id, reset]
}

export default function App() {
  const [sessionId, resetSession] = useSessionId()
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [filters, setFilters] = useState<Filters>({})
  const [results, setResults] = useState<Listing[]>([])
  const [flagged, setFlagged] = useState<Listing[]>([])
  const [events, setEvents] = useState<AgentEvent[]>([])
  const [liveEvents, setLiveEvents] = useState<AgentEvent[]>([])
  const [loading, setLoading] = useState(false)
  const [searched, setSearched] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tab, setTab] = useState('shortlist')
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [draftFor, setDraftFor] = useState<Listing | null>(null)
  const [health, setHealth] = useState<string | null>(null)
  const cardRefs = useRef<Record<string, HTMLDivElement | null>>({})
  const lastEventId = useRef(0)
  const lastAction = useRef<(() => void) | null>(null)

  const addEvents = useCallback((incoming: AgentEvent[]) => {
    if (!incoming.length) return
    lastEventId.current = Math.max(lastEventId.current, ...incoming.map((e) => e.id))
    setEvents((prev) => { const seen = new Set(prev.map((e) => e.id)); return [...prev, ...incoming.filter((e) => !seen.has(e.id))] })
  }, [])

  // Restore the session after a reload or a backend restart: profile, messages, results and log are all in SQLite.
  useEffect(() => {
    let cancelled = false
    setMessages([]); setFilters({}); setResults([]); setFlagged([]); setEvents([]); setSearched(false); setError(null); setSelectedId(null)
    lastEventId.current = 0
    api.session(sessionId).then((s) => {
      if (cancelled) return
      setMessages(s.messages); setFilters(s.profile); setResults(s.results); setFlagged(s.flagged)
      setSearched(s.results.length > 0); addEvents(s.events)
    }).catch((e: Error) => { if (!cancelled) setError(e.message) })
    api.health().then((h) => { if (!cancelled) setHealth(`${h.llm}, ${h.travel_times === 'google' ? 'live travel times' : 'estimated travel times'}`) }).catch(() => {})
    return () => { cancelled = true }
  }, [sessionId, addEvents])

  // While a turn runs, poll its events so the chat can show a live step line.
  useEffect(() => {
    if (!loading) return
    const after = lastEventId.current
    const timer = setInterval(() => { api.events(sessionId, after).then((r) => setLiveEvents(r.events)).catch(() => {}) }, 450)
    return () => clearInterval(timer)
  }, [loading, sessionId])

  const run = useCallback(async (call: () => Promise<ChatResponse>, isSearch: boolean) => {
    setLoading(true); setError(null); setLiveEvents([])
    try {
      const r = await call()
      setMessages((m) => [...m, { role: 'assistant', content: r.reply, kind: r.kind }])
      setFilters(r.filters); setResults(r.results); setFlagged(r.flagged); addEvents(r.events)
      if (isSearch || r.results.length) setSearched(true)
      setSelectedId((id) => (r.results.some((x) => x.id === id) ? id : null))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [addEvents])

  const send = (text: string) => {
    setMessages((m) => [...m, { role: 'user', content: text }])
    lastAction.current = () => run(() => api.chat(sessionId, text), false)
    lastAction.current()
  }
  const editFilters = (next: Filters) => {
    setFilters(next)
    lastAction.current = () => run(() => api.search(sessionId, next), true)
    lastAction.current()
  }
  const selectFromMap = (id: string) => {
    setTab('shortlist'); setSelectedId(id)
    setTimeout(() => cardRefs.current[id]?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60)
  }

  return (
    <TooltipProvider delayDuration={120}>
      <div className="flex h-full flex-col">
        <header className="flex flex-wrap items-center gap-x-4 gap-y-2.5 border-b bg-background px-5 py-3">
          <span className="shrink-0 font-display text-xl font-semibold leading-none tracking-tight">SF Apartment Hunter</span>
          <div className="order-last min-w-0 basis-full sm:order-none sm:flex-1 sm:basis-0"><FilterChips filters={filters} disabled={loading} onChange={editFilters} /></div>
          <Button variant="outline" size="sm" className="ml-auto" onClick={resetSession} title="Start over with a clean profile"><RotateCcw /><span className="hidden sm:inline">New search</span></Button>
        </header>

        <main className="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[380px_minmax(0,1fr)_minmax(300px,0.62fr)] lg:overflow-hidden">
          <section className="h-[72vh] border-b bg-background lg:h-auto lg:min-h-0 lg:border-b-0 lg:border-r" aria-label="Chat">
            <Chat messages={messages} loading={loading} liveEvents={liveEvents} error={error} onSend={send} onRetry={() => lastAction.current?.()} />
          </section>

          <section className="flex min-h-[60vh] flex-col lg:min-h-0" aria-label="Results">
            <Tabs value={tab} onValueChange={setTab} className="flex min-h-0 flex-1 flex-col">
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 pt-4">
                <TabsList>
                  <TabsTrigger value="shortlist">Shortlist{results.length > 0 && <span className="tabular-nums text-muted-foreground">{results.length}</span>}</TabsTrigger>
                  <TabsTrigger value="flagged">Flagged{flagged.length > 0 && <span className="tabular-nums text-accent">{flagged.length}</span>}</TabsTrigger>
                  <TabsTrigger value="log">Agent log</TabsTrigger>
                </TabsList>
                {health && <span className="text-xs text-muted-foreground" title="Language model and travel-time source">{health}</span>}
              </div>
              <div className="flex-1 lg:min-h-0 lg:overflow-y-auto">
                <TabsContent value="shortlist">
                  <Shortlist results={results} loading={loading} searched={searched} selectedId={selectedId} cardRefs={cardRefs}
                    onHover={setHoveredId} onSelect={setSelectedId} onDraft={setDraftFor} />
                </TabsContent>
                <TabsContent value="flagged"><Flagged flagged={flagged} loading={loading} /></TabsContent>
                <TabsContent value="log"><AgentLog events={events} /></TabsContent>
              </div>
            </Tabs>
          </section>

          <section className="h-[55vh] lg:h-auto lg:min-h-0 lg:py-4 lg:pr-4" aria-label="Map">
            <MapView results={results} hoveredId={hoveredId} selectedId={selectedId} onMarkerClick={selectFromMap} />
          </section>
        </main>
      </div>
      <DraftDialog sessionId={sessionId} listing={draftFor} onClose={() => setDraftFor(null)} onEvents={addEvents} />
    </TooltipProvider>
  )
}
