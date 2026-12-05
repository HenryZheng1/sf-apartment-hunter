import { X } from 'lucide-react'
import { useState } from 'react'
import type { Filters } from '@/lib/types'
import { money } from '@/lib/utils'

interface Chip {
  key: string
  label: string
  editValue: string
  hint: string
  remove: (f: Filters) => Filters
  apply: (f: Filters, value: string) => Filters | string // string = validation error
}

const num = (v: string) => Number(v.replace(/[$,\s]/g, '').replace(/k$/i, '000'))

function chipsFor(f: Filters): Chip[] {
  const chips: Chip[] = []
  const price = (key: 'min_price' | 'max_price', word: string) => {
    const v = f[key]
    if (v == null) return
    chips.push({
      key, label: `${word} ${money(v)}`, editValue: String(v), hint: 'dollars per month',
      remove: (x) => ({ ...x, [key]: null }),
      apply: (x, s) => (Number.isFinite(num(s)) && num(s) >= 300 && num(s) <= 20000 ? { ...x, [key]: Math.round(num(s)) } : 'Enter a price between 300 and 20,000'),
    })
  }
  price('min_price', 'Min')
  price('max_price', 'Max')
  if (f.beds?.length) {
    chips.push({
      key: 'beds', label: f.beds.map((b) => (b === 0 ? 'Studio' : `${b}BR`)).join(' or '), editValue: f.beds.join(', '), hint: '0 = studio, e.g. 0, 1',
      remove: (x) => ({ ...x, beds: null }),
      apply: (x, s) => {
        const beds = s.split(/[,\s]+/).filter(Boolean).map((t) => (/studio/i.test(t) ? 0 : Number(t)))
        return beds.length && beds.every((b) => Number.isInteger(b) && b >= 0 && b <= 6) ? { ...x, beds } : 'Use numbers 0 to 6, separated by commas'
      },
    })
  }
  if (f.min_baths != null) {
    chips.push({
      key: 'min_baths', label: `${f.min_baths}+ baths`, editValue: String(f.min_baths), hint: 'minimum bathrooms',
      remove: (x) => ({ ...x, min_baths: null }),
      apply: (x, s) => (Number(s) >= 0 && Number(s) <= 6 ? { ...x, min_baths: Number(s) } : 'Enter a number from 0 to 6'),
    })
  }
  if (f.neighborhoods?.length) {
    chips.push({
      key: 'neighborhoods', label: f.neighborhoods.join(', '), editValue: f.neighborhoods.join(', '), hint: 'comma-separated neighborhoods',
      remove: (x) => ({ ...x, neighborhoods: null }),
      apply: (x, s) => ({ ...x, neighborhoods: s.split(',').map((t) => t.trim()).filter(Boolean) }),
    })
  }
  if (f.commute) {
    const c = f.commute
    chips.push({
      key: 'commute', label: `≤ ${c.max_minutes} min to ${c.place} · ${c.mode}`, editValue: String(c.max_minutes), hint: 'max minutes',
      remove: (x) => ({ ...x, commute: null }),
      apply: (x, s) => (Number.isInteger(Number(s)) && Number(s) >= 1 && Number(s) <= 120 ? { ...x, commute: { ...c, max_minutes: Number(s) } } : 'Enter minutes from 1 to 120'),
    })
  }
  if (f.soft) {
    chips.push({
      key: 'soft', label: `“${f.soft}”`, editValue: f.soft, hint: 'soft preferences',
      remove: (x) => ({ ...x, soft: null }),
      apply: (x, s) => ({ ...x, soft: s.trim() || null }),
    })
  }
  for (const [k, level] of Object.entries(f.importance ?? {})) {
    if (level === 'normal') continue
    chips.push({
      key: `imp-${k}`, label: `${k}: ${level} priority`, editValue: level, hint: 'low, normal or high',
      remove: (x) => { const imp = { ...(x.importance ?? {}) }; delete imp[k]; return { ...x, importance: imp } },
      apply: (x, s) => (['low', 'normal', 'high'].includes(s.trim()) ? { ...x, importance: { ...(x.importance ?? {}), [k]: s.trim() as 'low' | 'normal' | 'high' } } : 'Use low, normal or high'),
    })
  }
  return chips
}

export function FilterChips({ filters, disabled, onChange }: { filters: Filters; disabled: boolean; onChange: (f: Filters) => void }) {
  const [editing, setEditing] = useState<string | null>(null)
  const [value, setValue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const chips = chipsFor(filters)

  if (!chips.length) return <p className="truncate text-sm text-muted-foreground">Your filters show up here. Click one to change it.</p>

  const commit = (chip: Chip) => {
    const next = chip.apply(filters, value)
    if (typeof next === 'string') return setError(next)
    setEditing(null)
    setError(null)
    onChange(next)
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-1.5">
      {chips.map((chip) =>
        editing === chip.key ? (
          <form key={chip.key} className="relative" onSubmit={(e) => { e.preventDefault(); commit(chip) }}>
            <input
              autoFocus value={value} aria-label={chip.hint} placeholder={chip.hint}
              onChange={(e) => { setValue(e.target.value); setError(null) }}
              onFocus={(e) => e.target.select()}
              onBlur={() => { setEditing(null); setError(null) }}
              onKeyDown={(e) => e.key === 'Escape' && setEditing(null)}
              className="h-8 w-44 rounded-full border border-foreground/40 bg-background px-3 text-[13px] outline-none"
            />
            {error && <span className="absolute left-2 top-8 z-10 whitespace-nowrap rounded border bg-background px-2 py-1 text-[11px] text-red-600">{error}</span>}
          </form>
        ) : (
          <span key={chip.key} className="inline-flex h-8 items-center rounded-full bg-canvas text-[13.5px] font-medium">
            <button
              type="button" disabled={disabled} title="Click to edit"
              onClick={() => { setEditing(chip.key); setValue(chip.editValue); setError(null) }}
              className="max-w-56 truncate rounded-l-full py-1 pl-3 pr-1.5 hover:bg-muted disabled:opacity-60"
            >
              {chip.label}
            </button>
            <button
              type="button" disabled={disabled} aria-label={`Remove ${chip.label}`} onClick={() => onChange(chip.remove(filters))}
              className="rounded-r-full py-1.5 pl-1 pr-2 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-60"
            >
              <X className="size-3.5" />
            </button>
          </span>
        ),
      )}
    </div>
  )
}
