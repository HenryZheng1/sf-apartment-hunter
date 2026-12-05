import { AnimatePresence, motion } from 'framer-motion'
import { Ban, Home, ListTree, SearchX } from 'lucide-react'
import type { ReactNode } from 'react'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import type { AgentEvent, Listing } from '@/lib/types'
import { bedsLabel, cn, money } from '@/lib/utils'
import { ListingCard, Photo, SourceLink } from './ListingCard'

const GRID = 'grid grid-cols-[repeat(auto-fill,minmax(270px,1fr))] gap-5 p-5'

export function Empty({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-8 py-20 text-center">
      <div className="mb-4 flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground [&_svg]:size-5">{icon}</div>
      <p className="font-display text-lg font-semibold">{title}</p>
      {children && <p className="mt-1.5 max-w-sm text-[15px] leading-relaxed text-muted-foreground">{children}</p>}
    </div>
  )
}

function CardSkeleton() {
  return (
    <div className="overflow-hidden rounded-2xl bg-background shadow-card">
      <Skeleton className="aspect-[16/10] w-full rounded-none" />
      <div className="space-y-3 p-4"><Skeleton className="h-6 w-28" /><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /><Skeleton className="h-1.5 w-full" /></div>
    </div>
  )
}

interface ShortlistProps {
  results: Listing[]
  loading: boolean
  searched: boolean
  selectedId: string | null
  cardRefs: React.RefObject<Record<string, HTMLDivElement | null>>
  onHover: (id: string | null) => void
  onSelect: (id: string) => void
  onDraft: (l: Listing) => void
}

export function Shortlist({ results, loading, searched, selectedId, cardRefs, onHover, onSelect, onDraft }: ShortlistProps) {
  if (loading && !results.length) return <div className={GRID}>{[0, 1, 2, 3].map((i) => <CardSkeleton key={i} />)}</div>
  if (!results.length) {
    return searched
      ? <Empty icon={<SearchX />} title="No listings match">Loosen a filter at the top of the page, or ask in the chat what to relax.</Empty>
      : <Empty icon={<Home />} title="Your shortlist goes here">Describe the place you want in the chat and the best matches appear here, ranked.</Empty>
  }
  return (
    <div className={cn(GRID, 'transition-opacity', loading && 'opacity-50')}>
      <AnimatePresence initial={false} mode="popLayout">
        {results.map((l, i) => (
          <motion.div key={l.id} layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.25, layout: { type: 'spring', stiffness: 380, damping: 36 } }}>
            <ListingCard ref={(el) => { cardRefs.current[l.id] = el }} listing={l} rank={i + 1} selected={selectedId === l.id} onHover={onHover} onSelect={onSelect} onDraft={onDraft} />
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  )
}

export function Flagged({ flagged, loading }: { flagged: Listing[]; loading: boolean }) {
  if (loading && !flagged.length) return <div className={GRID}>{[0, 1].map((i) => <CardSkeleton key={i} />)}</div>
  if (!flagged.length) return <Empty icon={<Ban />} title="Nothing flagged">Listings that match your filters but look like scams are kept off the shortlist and shown here with the reasons.</Empty>
  return (
    <div className="space-y-4 p-5">
      <p className="max-w-prose text-[15px] leading-relaxed text-muted-foreground">These match your filters but look like scams. They are left out of the shortlist and can't get an inquiry draft.</p>
      {flagged.map((l) => (
        <motion.div key={l.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex flex-col gap-4 rounded-2xl bg-background p-4 shadow-card ring-1 ring-red-200 sm:flex-row">
          <Photo listing={l} className="h-36 w-full shrink-0 rounded-xl opacity-70 grayscale sm:size-28" />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="font-display text-xl font-semibold tabular-nums">{money(l.price)}<span className="font-sans text-sm font-normal text-muted-foreground"> / month</span></p>
              <Badge variant="red"><Ban />High scam risk</Badge>
            </div>
            <p className="mt-1 text-sm">{bedsLabel(l.beds)}{l.neighborhood ? ` in ${l.neighborhood}` : ''}<span className="text-muted-foreground">, {l.address}{l.unit ? ` #${l.unit}` : ''}</span></p>
            <ul className="mt-2.5 list-disc space-y-1 pl-5 text-sm leading-relaxed">{l.scam_reasons.map((r) => <li key={r}>{r}</li>)}</ul>
            <SourceLink listing={l} className="mt-2.5 text-[13.5px]" />
          </div>
        </motion.div>
      ))}
    </div>
  )
}

const DOT = { ok: 'bg-emerald-500', warn: 'bg-amber-500', error: 'bg-red-500' }

export function AgentLog({ events }: { events: AgentEvent[] }) {
  if (!events.length) return <Empty icon={<ListTree />} title="No activity yet">Every step the agent takes shows up here: guards, routing, memory, tool calls and output checks.</Empty>
  return (
    <div className="p-5">
      <ol className="rounded-2xl bg-background p-5 shadow-card">
        {events.map((e, i) => {
          const newTurn = e.node === 'input_guard' || (e.node === 'validate' && events[i - 1]?.node === 'respond')
          return (
            <li key={e.id} className={cn('flex gap-3 pb-3.5 last:pb-0', newTurn && i > 0 && 'mt-3.5 border-t pt-4')}>
              <span className={cn('mt-[7px] size-2 shrink-0 rounded-full', DOT[e.status])} title={e.status} />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-2">
                  <code className="font-sans text-sm font-semibold">{e.node}</code>
                  <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{e.ms} ms</span>
                </div>
                <p className="break-words text-[13.5px] leading-relaxed text-muted-foreground">{e.summary}</p>
              </div>
            </li>
          )
        })}
      </ol>
    </div>
  )
}
