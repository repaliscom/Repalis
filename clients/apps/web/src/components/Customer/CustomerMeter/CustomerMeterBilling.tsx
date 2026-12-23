'use client'

import { CondensedTableEmpty } from '@/components/Shared/CondensedTable'
import { SectionHeader } from '@/components/Shared/SectionHeader'
import { schemas } from '@repalis/client'
import { Box } from '@repalis/orbit/Box'
import { FileText } from '@repalis/orbit/icons'

// What the customer's usage on the meter was billed at, period by period.
export const CustomerMeterBilling = ({
  organization,
  meter,
  subscription,
}: {
  organization: schemas['Organization']
  meter: schemas['Meter']
  subscription: schemas['Subscription'] | null
}) => {
  if (!subscription) {
    return (
      <Box flexDirection="column" rowGap="m">
        <SectionHeader title="Billing" />
        <CondensedTableEmpty
          icon={FileText}
          title="Not on a plan"
          description={`No active subscription bills this customer for ${meter.name}.`}
        />
      </Box>
    )
  }

  return (
    <Box flexDirection="column" rowGap="m">
      <SectionHeader
        title="Billing"
        viewAll={{
          href: `/dashboard/${organization.slug}/sales/subscriptions/${subscription.id}`,
          label: 'View subscription',
        }}
      />
    </Box>
  )
}
