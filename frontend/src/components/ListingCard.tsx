import { AlertTriangle, Bike, Building2, Car, ExternalLink, Footprints, Home, Mail, Phone, ShieldAlert, Tag, TrainFront } from 'lucide-react'
import { forwardRef, useState, type ReactNode } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import type { Listing } from '@/lib/types'
import { bedsLabel, cn, money } from '@/lib/utils'

const MODE_ICON = { transit: TrainFront, walk: Footprints, bike: Bike, drive: Car }
const DEAL = {
  good: { text: 'Good deal', variant: 'green' },
  fair: { text: 'Fair price', variant: 'default' },
  high: { text: 'Above typical', variant: 'outline' },
  suspicious: { text: 'Suspiciously cheap', variant: 'amber' },
  unknown: { text: '', variant: 'default' },
} as const
const COMPONENT_LABEL: Record<string, string> = { price: 'Price', commute: 'Commute', semantic: 'Matches your wishes', building: 'Building record', safety: 'Nearby crime reports' }
const SOURCE_NAME: Record<string, string> = { zillow: 'Zillow', apartments: 'Apartments.com', craigslist: 'Craigslist', zumper: 'Zumper' }

export const sourceName = (l: Listing) => SOURCE_NAME[l.source] ?? l.source
// Only http(s) links are rendered: the URL comes from scraped data.
export const listingUrl = (l: Listing) => (l.url && /^https?:\/\//i.test(l.url) ? l.url : null)

export function SourceLink({ listing, className }: { listing: Listing; className?: string }) {
  const url = listingUrl(listing)
  if (!url) return null
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}
      className={cn('inline-flex items-center gap-1 font-medium text-bay underline-offset-2 hover:underline', className)}>
      View on {sourceName(listing)}<ExternalLink className="size-3.5" aria-hidden />
    </a>
  )
}

export function Photo({ listing, className }: { listing: Listing; className?: string }) {
  const [failed, setFailed] = useState(false)
  const src = listing.photos?.[0]
  if (!src || failed) {
    return <div className={cn('flex items-center justify-center bg-muted text-muted-foreground', className)}><Home className="size-7" aria-label="No photo" /></div>
  }
  return <img src={src} alt={`${listing.address}`} loading="lazy" onError={() => setFailed(true)} className={cn('bg-muted object-cover', className)} />
}

function ScoreBar({ listing }: { listing: Listing }) {
  const score = listing.score
  if (!score) return null
  const pct = Math.round(score.total * 100)
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button type="button" onClick={(e) => e.stopPropagation()} className="flex w-full items-center gap-2.5 rounded text-left" aria-label={`Match score ${pct} out of 100. Show breakdown`}>
          <span className="text-[13px] text-muted-foreground">Match</span>
          <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted"><span className="block h-full rounded-full bg-bay" style={{ width: `${pct}%` }} /></span>
          <span className="text-[13px] font-semibold tabular-nums">{pct}</span>
        </button>
      </TooltipTrigger>
      <TooltipContent className="w-64">
        <p className="mb-2 font-semibold">How this score adds up</p>
        <div className="space-y-2">
          {Object.entries(score.components).map(([k, c]) => (
            <div key={k}>
              <div className="flex justify-between gap-3 text-muted-foreground"><span>{COMPONENT_LABEL[k] ?? k} <span className="opacity-70">({Math.round(c.weight * 100)}%)</span></span><span className="tabular-nums text-foreground">{Math.round(c.score * 100)}</span></div>
              <div className="mt-1 h-1 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-bay" style={{ width: `${Math.round(c.score * 100)}%` }} /></div>
            </div>
          ))}
        </div>
      </TooltipContent>
    </Tooltip>
  )
}

function Fact({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return <li className="flex gap-2.5 text-[13.5px] leading-snug"><span className="mt-0.5 shrink-0 text-muted-foreground [&_svg]:size-4">{icon}</span><span className="min-w-0">{children}</span></li>
}

interface Props {
  listing: Listing
  rank: number
  selected: boolean
  onHover: (id: string | null) => void
  onSelect: (id: string) => void
  onDraft: (listing: Listing) => void
}

export const ListingCard = forwardRef<HTMLDivElement, Props>(function ListingCard({ listing: l, rank, selected, onHover, onSelect, onDraft }, ref) {
  const ModeIcon = l.commute ? MODE_ICON[l.commute.mode] : TrainFront
  const deal = l.deal && l.deal.label !== 'unknown' ? l.deal : null
  const hasContact = l.contact_name || l.contact_phone || l.contact_email
  return (
    <article
      ref={ref} onMouseEnter={() => onHover(l.id)} onMouseLeave={() => onHover(null)} onClick={() => onSelect(l.id)}
      className={cn('flex h-full cursor-pointer flex-col overflow-hidden rounded-2xl bg-background shadow-card ring-1 transition-shadow hover:shadow-lift',
        selected ? 'ring-2 ring-accent' : 'ring-foreground/5')}
    >
      <div className="relative">
        <Photo listing={l} className="aspect-[16/10] w-full" />
        <span className="absolute left-3 top-3 rounded-full bg-background/95 px-2.5 py-1 text-xs font-semibold shadow-sm">{rank === 1 ? 'Top match' : `No. ${rank}`}</span>
        {deal && <Badge className="absolute right-3 top-3 shadow-sm" variant={deal.label === 'high' ? 'default' : DEAL[deal.label].variant} title={`Rent is ${deal.summary}`}>{DEAL[deal.label].text}</Badge>}
      </div>

      <div className="flex flex-1 flex-col gap-3.5 p-4">
        <div>
          <div className="flex items-baseline justify-between gap-2">
          <p className="font-display text-[26px] font-semibold leading-none tracking-tight tabular-nums">{money(l.price)}<span className="font-sans text-sm font-normal tracking-normal text-muted-foreground"> / month</span></p>
            <span className="text-xs text-muted-foreground" title="Listing ID, as used in the chat">{l.id}</span>
          </div>
          <p className="mt-2 text-[15px] font-medium">
            {[bedsLabel(l.beds), l.baths != null && `${l.baths} bath`, l.sqft != null && `${l.sqft.toLocaleString()} sq ft`].filter(Boolean).join(', ')}
          </p>
          <p className="mt-0.5 text-sm text-muted-foreground">
            {l.neighborhood && <span className="text-foreground">{l.neighborhood}. </span>}{l.address}{l.unit ? ` #${l.unit}` : ''}
          </p>
        </div>

        <ul className="space-y-2">
          {l.commute && (
            <Fact icon={<ModeIcon />}>
              {Math.round(l.commute.minutes)} min to {l.commute.place}
              {l.commute.estimate && <span className="text-muted-foreground" title="Straight-line estimate, not a routed travel time"> (estimate)</span>}
            </Fact>
          )}
          {deal && deal.pct_vs_median != null && (
            <Fact icon={<Tag />}>
              {Math.abs(Math.round(deal.pct_vs_median * 100))}% {deal.pct_vs_median < 0 ? 'below' : 'above'} typical rent nearby
              {deal.price_per_sqft != null && <span className="text-muted-foreground">, ${deal.price_per_sqft.toFixed(2)} per sq ft</span>}
            </Fact>
          )}
          {l.building && <Fact icon={<Building2 />}><span className="line-clamp-2" title={l.building.summary}>{l.building.summary}</span></Fact>}
        </ul>

        {(l.scam_level === 'medium' || l.injection_flag) && (
          <div className="flex flex-wrap gap-1.5">
            {l.scam_level === 'medium' && <Badge variant="amber" title={l.scam_reasons.join('; ')}><AlertTriangle />Check before you pay</Badge>}
            {l.injection_flag && <Badge variant="amber" title="The description contains text that tries to instruct AI tools. It is treated as data and ignored."><ShieldAlert />Suspicious text in listing</Badge>}
          </div>
        )}

        <div className="mt-auto space-y-3.5">
          <ScoreBar listing={l} />
          {hasContact && (
            <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-muted-foreground">
              {l.contact_name && <span className="font-medium text-foreground">{l.contact_name}</span>}
              {l.contact_phone && <span className="flex items-center gap-1"><Phone className="size-3.5" />{l.contact_phone}</span>}
              {l.contact_email && <span className="flex min-w-0 items-center gap-1"><Mail className="size-3.5 shrink-0" /><span className="truncate">{l.contact_email}</span></span>}
            </p>
          )}
          <div className="flex items-center justify-between gap-3 border-t pt-3.5">
            <SourceLink listing={l} className="text-[13.5px]" />
            <Button size="sm" className="ml-auto" onClick={(e) => { e.stopPropagation(); onDraft(l) }}>Draft inquiry</Button>
          </div>
        </div>
      </div>
    </article>
  )
})
