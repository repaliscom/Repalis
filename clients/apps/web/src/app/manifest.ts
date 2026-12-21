import type { MetadataRoute } from 'next'

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: 'Repalis',
    short_name: 'Repalis',
    description: 'Developer Monetization Platform & Merchant of Record',
    start_url: '/',
    display: 'standalone',
    icons: [
      {
        src: '/assets/brand/app-icon.png',
        sizes: '512x512',
        type: 'image/png',
      },
      {
        src: '/favicon.png',
        sizes: '192x192',
        type: 'image/png',
      },
    ],
  }
}
