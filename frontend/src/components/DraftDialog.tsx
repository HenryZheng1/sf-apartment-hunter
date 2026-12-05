import { Check, Copy, Mail, ShieldAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { api } from '@/lib/api'
import type { AgentEvent, DraftResponse, Listing } from '@/lib/types'

interface Props {
  sessionId: string
  listing: Listing | null
  onClose: () => void
  onEvents: (events: AgentEvent[]) => void
}

export function DraftDialog({ sessionId, listing, onClose, onEvents }: Props) {
  const [data, setData] = useState<DraftResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [body, setBody] = useState('')
  const [copied, setCopied] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!listing) return
    let cancelled = false
    setData(null); setError(null); setCopied(false)
    api.draft(sessionId, listing.id)
      .then((d) => { if (cancelled) return; setData(d); setBody(d.draft?.body ?? ''); onEvents(d.events) })
      .catch((e: Error) => { if (!cancelled) setError(e.message) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listing?.id, sessionId, attempt])

  const copy = async () => {
    await navigator.clipboard.writeText(`Subject: ${data?.draft?.subject}\n\n${body}`)
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }
  const email = data?.to?.email
  const mailto = email ? `mailto:${email}?subject=${encodeURIComponent(data?.draft?.subject ?? '')}&body=${encodeURIComponent(body)}` : undefined

  return (
    <Dialog open={!!listing} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogTitle className="pr-8 text-[15px] font-semibold">Inquiry for {listing?.address}{listing?.unit ? ` #${listing.unit}` : ''}</DialogTitle>
        <DialogDescription className="mt-1 text-sm text-muted-foreground">
          Addressed to the contact shown on the listing. Nothing is sent for you: copy it or open it in your mail app.
        </DialogDescription>
        <div className="mt-4">
          {error ? (
            <div className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
              <span>{error}</span><Button variant="outline" size="sm" onClick={() => setAttempt((a) => a + 1)}>Retry</Button>
            </div>
          ) : !data ? (
            <div className="space-y-2.5"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-36 w-full" /></div>
          ) : data.refused ? (
            <div className="flex gap-2.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm leading-relaxed text-amber-900"><ShieldAlert className="mt-0.5 size-4 shrink-0" />{data.reason}</div>
          ) : (
            <>
              <p className="text-xs text-muted-foreground">To: <span className="text-foreground">{data.to?.name ?? 'Listing contact'}</span>{email ? ` · ${email}` : data.to?.phone ? ` · ${data.to.phone}` : ''}</p>
              <p className="mt-1 text-xs text-muted-foreground">Subject: <span className="text-foreground">{data.draft?.subject}</span></p>
              <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={9} aria-label="Draft message"
                className="mt-3 w-full resize-none rounded-lg border px-3 py-2.5 text-sm leading-relaxed outline-none focus:border-foreground/40" />
              <div className="mt-3 flex justify-end gap-2">
                <Button variant="outline" onClick={copy}>{copied ? <Check /> : <Copy />}{copied ? 'Copied' : 'Copy'}</Button>
                {mailto && <a href={mailto}><Button><Mail />Open in mail app</Button></a>}
              </div>
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
