import { Support as SupportIcon } from '@repalis/orbit/icons'
import { Tooltip, TooltipContent, TooltipTrigger } from '@repalis/orbit'
import { schemas } from '@repalis/client'
import { useSidebar } from '@repalis/ui/components/atoms/Sidebar'
import { twMerge } from 'tailwind-merge'

import { FeedbackModal } from './FeedbackModal'
import { useSupportModal } from './useSupportModal'

export const SupportButton = ({
  organization,
}: {
  organization: schemas['Organization']
}) => {
  const { state, isMobile } = useSidebar()
  const isCollapsed = state === 'collapsed' && !isMobile
  const { isShown, open, hide } = useSupportModal()

  return (
    <>
      <Tooltip delayDuration={150}>
        <TooltipTrigger asChild>
          <button
            type="button"
            onClick={open}
            aria-label="Support"
            className="dark:text-repalis-500 dark:hover:text-repalis-200 flex h-8 w-full cursor-pointer flex-row items-center overflow-hidden rounded-lg border border-transparent px-2 text-sm text-gray-500 transition-[color,padding] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] hover:text-black dark:border-transparent"
          >
            <SupportIcon className="shrink-0" fontSize="inherit" />
            <span
              className={twMerge(
                'overflow-hidden font-medium whitespace-nowrap transition-[opacity,max-width,margin] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]',
                isCollapsed
                  ? 'ml-0 max-w-0 opacity-0'
                  : 'ml-4 max-w-[160px] opacity-100',
              )}
            >
              Support
            </span>
          </button>
        </TooltipTrigger>
        {isCollapsed && (
          <TooltipContent side="right" align="center" sideOffset={8}>
            Support
          </TooltipContent>
        )}
      </Tooltip>
      <FeedbackModal
        isShown={isShown}
        hide={hide}
        organization={organization}
      />
    </>
  )
}
