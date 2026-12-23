import { useEvents } from '@/hooks/queries/events'
import { schemas } from '@repalis/client'

export type MeterLastEvent = {
  id: string
  at: Date
}

// The last event the meter received: undefined while loading, null when it
// has never had one.
export const useMeterLastEvent = (
  meter: schemas['Meter'],
): MeterLastEvent | null | undefined => {
  const { data } = useEvents(meter.organization_id, {
    meter_id: meter.id,
    limit: 1,
  })
  if (!data) return undefined
  const first = data.items[0]
  return first ? { id: first.id, at: new Date(first.timestamp) } : null
}
