import L from 'leaflet'
import { useEffect, useMemo } from 'react'
import { MapContainer, Marker, TileLayer, Tooltip, useMap } from 'react-leaflet'
import type { Listing } from '@/lib/types'
import { bedsLabel } from '@/lib/utils'

const SF: [number, number] = [37.7699, -122.4313]
// CARTO Positron needs a free basemap key (carto.com/basemaps/apikey). Without one, fall back to
// OpenStreetMap tiles, desaturated in CSS to keep the same light, neutral look.
const CARTO_KEY = import.meta.env.VITE_CARTO_KEY as string | undefined

const shortPrice = (n: number) => (n >= 1000 ? `$${(n / 1000).toFixed(n % 1000 === 0 ? 0 : 1)}k` : `$${n}`)

function FitBounds({ results }: { results: Listing[] }) {
  const map = useMap()
  const key = results.map((r) => r.id).join(',')
  useEffect(() => {
    if (results.length) map.fitBounds(results.map((r) => [r.lat, r.lon] as [number, number]), { padding: [56, 56], maxZoom: 15 })
    else map.setView(SF, 12)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, map])
  useEffect(() => {
    const ro = new ResizeObserver(() => map.invalidateSize())
    ro.observe(map.getContainer())
    return () => ro.disconnect()
  }, [map])
  return null
}

function PricePin({ listing: l, active, onClick }: { listing: Listing; active: boolean; onClick: () => void }) {
  // The price is a number, so it is safe to place in the marker's HTML.
  const icon = useMemo(() => L.divIcon({ className: `price-pin${active ? ' is-active' : ''}`, html: `<span>${shortPrice(l.price)}</span>`, iconSize: [0, 0] }), [l.price, active])
  return (
    <Marker position={[l.lat, l.lon]} icon={icon} zIndexOffset={active ? 1000 : 0} eventHandlers={{ click: onClick }} title={`${shortPrice(l.price)}, ${bedsLabel(l.beds)}`}>
      <Tooltip direction="top" offset={[0, -14]}>{bedsLabel(l.beds)}{l.neighborhood ? ` in ${l.neighborhood}` : ''}</Tooltip>
    </Marker>
  )
}

interface Props {
  results: Listing[]
  hoveredId: string | null
  selectedId: string | null
  onMarkerClick: (id: string) => void
}

export function MapView({ results, hoveredId, selectedId, onMarkerClick }: Props) {
  return (
    <div className="relative h-full min-h-72 overflow-hidden lg:rounded-2xl lg:shadow-card lg:ring-1 lg:ring-foreground/5">
      <MapContainer center={SF} zoom={12} scrollWheelZoom className="absolute inset-0 z-0">
        {CARTO_KEY ? (
          <TileLayer
            url={`https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png?key=${CARTO_KEY}`}
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>'
          />
        ) : (
          <TileLayer
            className="basemap-muted" url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          />
        )}
        <FitBounds results={results} />
        {results.map((l) => (
          <PricePin key={l.id} listing={l} active={l.id === hoveredId || l.id === selectedId} onClick={() => onMarkerClick(l.id)} />
        ))}
      </MapContainer>
      {!results.length && (
        <div className="pointer-events-none absolute inset-x-0 top-4 z-10 flex justify-center">
          <span className="rounded-full bg-background px-3.5 py-1.5 text-[13px] text-muted-foreground shadow-card">Your matches will be pinned here by price</span>
        </div>
      )}
    </div>
  )
}
