'use client'

import { ArrowBack } from '@repalis/orbit/icons'
import { schemas } from '@repalis/client'
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from '@repalis/ui/components/atoms/Sidebar'
import Link from 'next/link'
import { twMerge } from 'tailwind-merge'
import { usePathname } from 'next/navigation'
import {
  useAccountRoutes,
  useGeneralRoutes,
  useOrganizationRoutes,
} from '../../Dashboard/navigation'
import { useSettingsRouteGroups } from '../../Dashboard/navigationSettings'
import { CatalogNavigation } from './CatalogNavigation'
import { NavList } from './NavList'

export const useIsSettingsPath = (organization?: schemas['Organization']) => {
  const pathname = usePathname()
  return (
    !!organization &&
    pathname.startsWith(`/dashboard/${organization.slug}/settings`)
  )
}

export const SettingsNavigationHeader = ({
  organization,
}: {
  organization: schemas['Organization']
}) => (
  <SidebarMenu>
    <BackLink href={`/dashboard/${organization.slug}`} title="Settings" />
  </SidebarMenu>
)

export const OrganizationNavigation = ({
  organization,
}: {
  organization: schemas['Organization']
}) => {
  if (useIsSettingsPath(organization)) {
    return <SettingsNavigation organization={organization} />
  }

  if (organization.feature_settings?.config_as_code_enabled) {
    return <CatalogNavigation organization={organization} />
  }

  return <StandardOrganizationNavigation organization={organization} />
}

const StandardOrganizationNavigation = ({
  organization,
}: {
  organization: schemas['Organization']
}) => {
  const routes = [
    ...useGeneralRoutes(organization),
    ...useOrganizationRoutes(organization),
  ]
  return <NavList routes={routes} navType="organization" />
}

const BackLink = ({
  href,
  title,
  className,
}: {
  href: string
  title: string
  className?: string
}) => {
  const { state, isMobile, setOpenMobile } = useSidebar()
  const isCollapsed = state === 'collapsed' && !isMobile

  return (
    <SidebarMenuItem
      className={twMerge('flex flex-row items-center gap-2', className)}
    >
      <SidebarMenuButton tooltip={`Back to Dashboard`} asChild>
        <Link
          href={href}
          className={twMerge(
            'dark:hover:bg-repalis-900! flex flex-row items-center rounded-lg px-2 text-black transition-[color,background-color,gap] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] hover:bg-white! dark:text-white',
            isCollapsed ? 'gap-0' : 'gap-4',
          )}
          onClick={() => {
            if (isMobile) setOpenMobile(false)
          }}
        >
          <span className="flex shrink-0 flex-col items-center justify-center overflow-visible rounded-full bg-transparent text-[15px]">
            <ArrowBack fontSize="inherit" />
          </span>
          <span
            className={twMerge(
              'overflow-hidden whitespace-nowrap transition-[opacity,max-width] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
              isCollapsed ? 'max-w-0 opacity-0' : 'max-w-[160px] opacity-100',
            )}
          >
            {title}
          </span>
        </Link>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}

const SettingsNavigation = ({
  organization,
}: {
  organization: schemas['Organization']
}) => {
  const groups = useSettingsRouteGroups(organization)
  const { state, isMobile } = useSidebar()
  const isCollapsed = state === 'collapsed' && !isMobile

  return (
    <div className="flex w-full flex-col gap-6">
      {groups.map((group, index) => (
        <div key={group.title} className="flex w-full flex-col gap-2">
          {index > 0 && (
            <div
              className={twMerge(
                'grid transition-[grid-template-rows,opacity] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
                isCollapsed
                  ? 'grid-rows-[0fr] opacity-0'
                  : 'grid-rows-[1fr] opacity-100',
              )}
            >
              <span className="dark:text-repalis-500 min-h-0 overflow-hidden px-2 text-xs font-medium whitespace-nowrap text-gray-400">
                {group.title}
              </span>
            </div>
          )}
          <NavList routes={group.routes} navType="organization" />
        </div>
      ))}
    </div>
  )
}

export const AccountNavigation = () => {
  const routes = useAccountRoutes()

  return (
    <NavList
      routes={routes}
      navType="account"
      header={
        <BackLink href="/dashboard" title="Account Settings" className="mb-4" />
      }
    />
  )
}
