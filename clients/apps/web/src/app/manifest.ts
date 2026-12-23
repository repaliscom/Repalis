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
        sizes: '466x466',
        type: 'image/png',
      },
      {
        src: '/favicon.png',
        sizes: '128x128',
        type: 'image/png',
      },
    ],
  }
}
