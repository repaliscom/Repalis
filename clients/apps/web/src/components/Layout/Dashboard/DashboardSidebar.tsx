import { SupportButton } from '@/components/Feedback/SupportButton'
import { useHasPermission } from '@/hooks/permissions'
import { useAuth, useLogout } from '@/hooks/auth'
import { NotificationsPopover } from '@/components/Notifications/NotificationsPopover'
import { OmniSearch } from '@/components/Search/OmniSearch'
import { CONFIG } from '@/utils/config'
import { isImpersonating } from '@/utils/impersonation'
import {
  ArrowOutwardOutlined,
  KeyboardArrowDown,
  LockOutlined,
  PanelLeft,
} from '@repalis/orbit/icons'
import { schemas } from '@repalis/client'
import {
  Avatar,
  Button,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@repalis/orbit'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from '@repalis/ui/components/atoms/Sidebar'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@repalis/ui/components/ui/dropdown-menu'
import { Separator } from '@repalis/ui/components/ui/separator'
import { m } from 'motion/react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useEffect, useState } from 'react'
import { twMerge } from 'tailwind-merge'
import { RepalisLogotype } from '../Public/RepalisLogotype'
import {
  AccountNavigation,
  OrganizationNavigation,
  SettingsNavigationHeader,
  useIsSettingsPath,
} from './DashboardNavigation'
import { useOrganizationSubscription } from '@/hooks/queries'

export const DashboardSidebar = ({
  type = 'organization',
  organization,
  organizations,
  memberOrganizations,
}: {
  type?: 'organization' | 'account'
  organization?: schemas['Organization']
  organizations: schemas['Organization'][]
  memberOrganizations: schemas['MemberOrganization'][]
}) => {
  const router = useRouter()
  const { currentUser } = useAuth()
  const logout = useLogout()
  const { state, isMobile, toggleSidebar } = useSidebar()
  const isCollapsed = state === 'collapsed' && !isMobile

  const [searchOpen, setSearchOpen] = useState(false)
  const isSettingsPath = useIsSettingsPath(organization)
  const isSubSidebar = type === 'account' || isSettingsPath

  const canManageBilling = useHasPermission(
    organization?.id,
    'organization:manage',
  )
  const subscriptionPlan = useOrganizationSubscription(
    organization?.id,
    canManageBilling,
  )
  const isOnFreePlan = subscriptionPlan.data?.subscription_id === null

  const navigateToOrganization = (org: schemas['Organization']) => {
    router.push(`/dashboard/${org.slug}`)
  }

  const accessibleOrganizationIds = new Set(organizations.map((org) => org.id))
  const signInOrganizations = memberOrganizations.filter(
    (org) => !accessibleOrganizationIds.has(org.id),
  )
  const signInToOrganization = (org: schemas['MemberOrganization']) => {
    if (org.requires_sso) {
      router.push(`/auth/sso/${org.slug}`)
      return
    }
    const searchParams = new URLSearchParams({
      sso_discovery: 'false',
      return_to: `/dashboard/${org.slug}`,
    })
    router.push(`/auth?${searchParams.toString()}`)
  }

  const [_isImpersonating, setIsImpersonating] = useState(false)
  useEffect(() => {
    // oxlint-disable-next-line react-hooks/set-state-in-effect -- client-only cookie read to avoid hydration mismatch
    setIsImpersonating(isImpersonating())
  }, [])
  const isTopBannerVisible = CONFIG.IS_SANDBOX || _isImpersonating

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault()
        setSearchOpen(true)
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [])

  return (
    <Sidebar variant="inset" collapsible="icon">
      <SidebarHeader
        className={twMerge(
          'transition-[padding] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
          isCollapsed
            ? 'flex flex-col items-center gap-2 px-0 md:pt-3.5'
            : 'flex flex-row items-center justify-between md:pt-3.5',
          isTopBannerVisible && 'md:pt-10',
        )}
      >
        <m.div
          layout={isMobile ? false : 'position'}
          transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
          className={isCollapsed ? '' : 'ml-1'}
        >
          <RepalisLogotype
            size={24}
            href={
              organization ? `/dashboard/${organization.slug}` : '/dashboard'
            }
          />
        </m.div>
        <m.div
          layout={isMobile ? false : 'position'}
          className={twMerge(
            'flex items-center gap-2',
            isCollapsed ? 'flex-col-reverse' : 'flex-row',
          )}
          initial={isMobile ? false : { opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{
            opacity: { duration: 0.3 },
            layout: { duration: 0.3, ease: [0.22, 1, 0.36, 1] },
          }}
        >
          <NotificationsPopover />
          <Tooltip delayDuration={150}>
            <TooltipTrigger asChild>
              <Button
                className="relative size-8! cursor-pointer p-0 transition-[color,background-color,transform] duration-200 active:scale-90"
                variant="ghost"
                onClick={toggleSidebar}
                aria-label={
                  isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'
                }
                aria-expanded={!isCollapsed}
              >
                <PanelLeft size={16} aria-hidden="true" />
              </Button>
            </TooltipTrigger>
            <TooltipContent side="right" align="center" sideOffset={8}>
              {isCollapsed
                ? 'Expand sidebar (Ctrl+B)'
                : 'Collapse sidebar (Ctrl+B)'}
            </TooltipContent>
          </Tooltip>
        </m.div>
      </SidebarHeader>

      {type === 'organization' && organization && isSettingsPath && (
        <div className="px-2 pt-2">
          <SettingsNavigationHeader organization={organization} />
        </div>
      )}

      <SidebarContent className="gap-4 px-2 py-2">
        {type === 'organization' && organization && (
          <OmniSearch
            open={searchOpen}
            onOpenChange={setSearchOpen}
            organization={organization}
          />
        )}
        <m.div
          className="flex flex-col items-center gap-2"
          initial={isMobile ? false : { opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.3 }}
        >
          {type === 'account' && <AccountNavigation />}
          {type === 'organization' && organization && (
            <OrganizationNavigation organization={organization} />
          )}
        </m.div>
      </SidebarContent>
      <SidebarFooter className="overflow-hidden px-2">
        {isOnFreePlan && !isSubSidebar && (
          <div
            aria-hidden={isCollapsed}
            className={twMerge(
              'grid transition-[grid-template-rows,opacity,margin] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
              isCollapsed
                ? 'pointer-events-none -mb-2 grid-rows-[0fr] opacity-0'
                : 'grid-rows-[1fr] opacity-100',
            )}
          >
            <div className="min-h-0 overflow-hidden">
              <div className="dark:bg-repalis-900 dark:border-repalis-700 flex flex-col gap-y-2 rounded-sm border border-gray-100 bg-white p-4">
                <h3 className="text-sm whitespace-nowrap">
                  Introducing Repalis Plans
                </h3>
                <p className="dark:text-repalis-500 text-sm text-gray-500">
                  Get a lower fee with our subscription plans
                </p>
                <Link
                  className="text-sm text-indigo-500"
                  tabIndex={isCollapsed ? -1 : undefined}
                  href={`/dashboard/${organization?.slug}/settings/billing/change-plan`}
                >
                  Upgrade
                </Link>
              </div>
            </div>
          </div>
        )}

        {!isSubSidebar && (
          <>
            {type === 'organization' && organization && (
              <SupportButton organization={organization} />
            )}
            <Tooltip delayDuration={150}>
              <TooltipTrigger asChild>
                <a
                  className="dark:text-repalis-500 dark:hover:text-repalis-200 flex h-8 w-full flex-row items-center overflow-hidden rounded-lg border border-transparent px-2 text-sm text-gray-500 transition-[color,padding] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] hover:text-black dark:border-transparent"
                  href="/docs"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="Documentation"
                >
                  <ArrowOutwardOutlined
                    className="shrink-0"
                    fontSize="inherit"
                  />
                  <span
                    className={twMerge(
                      'overflow-hidden font-medium whitespace-nowrap transition-[opacity,max-width,margin] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
                      isCollapsed
                        ? 'ml-0 max-w-0 opacity-0'
                        : 'ml-4 max-w-[160px] opacity-100',
                    )}
                  >
                    Documentation
                  </span>
                </a>
              </TooltipTrigger>
              {isCollapsed && (
                <TooltipContent side="right" align="center" sideOffset={8}>
                  Documentation
                </TooltipContent>
              )}
            </Tooltip>
            <Separator />
          </>
        )}
        {type === 'organization' && organization && (
          <SidebarMenu>
            <SidebarMenuItem>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <SidebarMenuButton
                    tooltip={organization.name}
                    className="transition-[width,height,padding,gap] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] group-data-[collapsible=icon]:p-1!"
                  >
                    <Avatar
                      name={organization.name}
                      avatar_url={organization.avatar_url}
                      className="h-6 w-6 shrink-0"
                    />
                    <span
                      className={twMerge(
                        'min-w-0 truncate transition-[opacity,max-width] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
                        isCollapsed
                          ? 'max-w-0 opacity-0'
                          : 'max-w-[160px] opacity-100',
                      )}
                    >
                      {organization.name}
                    </span>
                    <KeyboardArrowDown
                      className={twMerge(
                        'ml-auto shrink-0 transition-[opacity,width] duration-200 ease-[cubic-bezier(0.22,1,0.36,1)]',
                        isCollapsed ? 'w-0 opacity-0' : 'w-4 opacity-100',
                      )}
                      fontSize="small"
                    />
                  </SidebarMenuButton>
                </DropdownMenuTrigger>
                <DropdownMenuContent
                  side="top"
                  align="center"
                  className="w-(--radix-popper-anchor-width) min-w-[200px]"
                >
                  {organizations.map((org) => (
                    <DropdownMenuItem
                      key={org.id}
                      className="flex flex-row items-center gap-x-2"
                      onClick={() => navigateToOrganization(org)}
                    >
                      <Avatar
                        name={org.name}
                        avatar_url={org.avatar_url}
                        className="h-6 w-6"
                      />
                      <span className="min-w-0 truncate">{org.name}</span>
                    </DropdownMenuItem>
                  ))}
                  {signInOrganizations.map((org) => (
                    <DropdownMenuItem
                      key={org.id}
                      className="flex flex-row items-center gap-x-2"
                      onClick={() => signInToOrganization(org)}
                    >
                      <Avatar
                        name={org.name}
                        avatar_url={org.avatar_url}
                        className="h-6 w-6"
                      />
                      <span className="min-w-0 truncate">{org.name}</span>
                      <span className="dark:bg-repalis-700 ml-auto flex shrink-0 items-center gap-x-1 rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-500 dark:text-gray-400">
                        {org.requires_sso ? (
                          <>
                            <LockOutlined fontSize="inherit" />
                            SSO
                          </>
                        ) : (
                          'Sign in'
                        )}
                      </span>
                    </DropdownMenuItem>
                  ))}
                  <DropdownMenuSeparator />
                  {!currentUser?.organization_scoped && (
                    <DropdownMenuItem
                      onClick={() =>
                        CONFIG.IS_SANDBOX
                          ? router.push('/onboarding/sandbox')
                          : router.push('/onboarding/business')
                      }
                    >
                      New Organization
                    </DropdownMenuItem>
                  )}
                  {!CONFIG.IS_SANDBOX && (
                    <DropdownMenuItem
                      onClick={() =>
                        router.push('https://sandbox.repalis.com/start')
                      }
                    >
                      Go to Sandbox
                    </DropdownMenuItem>
                  )}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={logout}>Logout</DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </SidebarMenuItem>
          </SidebarMenu>
        )}
      </SidebarFooter>
    </Sidebar>
  )
}
