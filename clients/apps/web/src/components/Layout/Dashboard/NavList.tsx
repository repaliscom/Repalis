'use client'

import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubItem,
  useSidebar,
} from '@repalis/ui/components/atoms/Sidebar'
import Link from 'next/link'
import { ReactNode, useState } from 'react'
import { twMerge } from 'tailwind-merge'
import { RouteWithActive, SubRouteWithActive } from '../../Dashboard/navigation'

export type NavType = 'organization' | 'account'

type NavStyle = {
  activeItem: string
  activeIcon: string
  subBase: string
  activeSub: string
}

const NAV_STYLES: Record<NavType, NavStyle> = {
  organization: {
    activeItem:
      'dark:!bg-repalis-900 dark:border-repalis-800 border-gray-200 bg-white! text-black shadow-xs dark:text-white',
    activeIcon: 'text-black dark:text-white',
    subBase:
      'dark:text-repalis-500 ml-4 inline-flex flex-row items-center gap-x-2 text-sm font-medium text-gray-500 transition-colors hover:text-black dark:hover:text-white',
    activeSub: 'text-black dark:text-white',
  },
  account: {
    activeItem:
      'dark:bg-repalis-900 dark:border-repalis-800 border-gray-200 bg-white text-black shadow-xs dark:text-white',
    activeIcon: 'text-blue-500 dark:text-white',
    subBase:
      'dark:text-repalis-500 ml-4 inline-flex flex-row items-center gap-x-2 text-sm font-medium text-gray-500',
    activeSub: 'text-blue-500 dark:text-white',
  },
}

export const NavList = ({
  routes,
  navType,
  header,
}: {
  routes: RouteWithActive[]
  navType: NavType
  header?: ReactNode
}) => {
  const { state, isMobile, setOpenMobile } = useSidebar()
  const isCollapsed = state === 'collapsed' && !isMobile
  const style = NAV_STYLES[navType]

  const [expandedRoute, setExpandedRoute] = useState<string | null>(
    () => routes.find((r) => r.isActive && r.subs)?.link ?? null,
  )

  const closeOnMobile = () => {
    if (isMobile) setOpenMobile(false)
  }

  return (
    <SidebarMenu>
      {header}
      {routes.map((route) => (
        <SidebarMenuItem key={route.link}>
          <SidebarMenuButton
            tooltip={route.title}
            asChild
            isActive={route.isActive}
          >
            <Link
              prefetch={true}
              className={twMerge(
                'flex flex-row items-center rounded-lg border border-transparent px-2 transition-[color,background-color,border-color,padding,gap] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] dark:border-transparent',
                isCollapsed && 'gap-0 px-2',
                route.isActive
                  ? style.activeItem
                  : 'dark:text-repalis-500 dark:hover:text-repalis-200 text-gray-500 hover:text-black',
              )}
              href={route.link}
              onClick={(e) => {
                if (!isMobile) return
                if (route.subs?.length) {
                  e.preventDefault()
                  setExpandedRoute((prev) =>
                    prev === route.link ? null : route.link,
                  )
                } else {
                  setOpenMobile(false)
                }
              }}
            >
              {'icon' in route && route.icon ? (
                <span
                  className={twMerge(
                    'flex shrink-0 flex-col items-center justify-center overflow-visible rounded-full bg-transparent text-[15px]',
                    route.isActive ? style.activeIcon : 'bg-transparent',
                  )}
                >
                  {route.icon}
                </span>
              ) : undefined}
              <span
                className={twMerge(
                  'relative text-sm font-medium whitespace-nowrap transition-[opacity,max-width,margin] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
                  isCollapsed
                    ? 'ml-0 max-w-0 overflow-hidden opacity-0'
                    : 'ml-2 max-w-[180px] overflow-visible! opacity-100',
                )}
              >
                {route.title}
                {route.extra && !isCollapsed && (
                  <span className="absolute -top-0.5 -right-2 flex">
                    {route.extra}
                  </span>
                )}
              </span>
              {route.trailing && (
                <span
                  className={twMerge(
                    'ml-auto flex shrink-0 overflow-hidden text-[15px] transition-[opacity,max-width] duration-200 ease-[cubic-bezier(0.22,1,0.36,1)]',
                    isCollapsed ? 'max-w-0 opacity-0' : 'max-w-8 opacity-100',
                  )}
                >
                  {route.trailing}
                </span>
              )}
            </Link>
          </SidebarMenuButton>
          {(isMobile ? expandedRoute === route.link : route.isActive) &&
            route.subs && (
              <div
                aria-hidden={isCollapsed}
                className={twMerge(
                  'grid transition-[grid-template-rows,opacity] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
                  isCollapsed
                    ? 'pointer-events-none grid-rows-[0fr] opacity-0'
                    : 'grid-rows-[1fr] opacity-100',
                )}
              >
                <div className="min-h-0 overflow-hidden">
                  <SidebarMenuSub className="my-2 gap-y-2">
                    {route.subs.map((subRoute: SubRouteWithActive) => (
                      <SidebarMenuSubItem key={subRoute.link}>
                        <Link
                          href={subRoute.link}
                          prefetch={true}
                          tabIndex={isCollapsed ? -1 : undefined}
                          className={twMerge(
                            style.subBase,
                            subRoute.isActive && style.activeSub,
                          )}
                          onClick={closeOnMobile}
                        >
                          <span className="relative whitespace-nowrap">
                            {subRoute.title}
                            {subRoute.extra && (
                              <span className="absolute -top-0.5 -right-2 flex">
                                {subRoute.extra}
                              </span>
                            )}
                          </span>
                        </Link>
                      </SidebarMenuSubItem>
                    ))}
                  </SidebarMenuSub>
                </div>
              </div>
            )}
        </SidebarMenuItem>
      ))}
    </SidebarMenu>
  )
}
