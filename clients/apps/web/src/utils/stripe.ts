import { loadStripe } from '@stripe/stripe-js'

const isUsableStripeKey = (key: string | undefined): key is string => {
  const cleaned = key?.trim()
  return Boolean(cleaned) && !cleaned.toUpperCase().includes('REPLACE')
}

export const loadRepalisStripe = () => {
  const key = process.env.NEXT_PUBLIC_STRIPE_KEY
  if (!isUsableStripeKey(key)) {
    return Promise.resolve(null)
  }
  return loadStripe(key, {
    developerTools: { assistant: { enabled: false } },
  })
}
