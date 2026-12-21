'use client'

import {
  useAuthSessionStart,
  useOrgAuthSessionStart,
  usePasskeyLoginOptions,
  usePasskeyLoginVerify,
} from '@/hooks'
import { extractApiErrorMessage } from '@/utils/api/errors'
import { getPublicServerURL } from '@/utils/api'
import { getOrgAuthenticationSessionCompleteURL } from '@/utils/auth'
import {
  getFriendlyPasskeyError,
  isLocalIpHostname,
  isWebAuthnSupported,
  startPasskeyAuthentication,
} from '@/utils/webauthn'
import { schemas } from '@repalis/client'
import { Button, Text } from '@repalis/orbit'
import { KeyRound } from '@repalis/orbit/icons'
import { useRef, useState } from 'react'

interface PasskeyLoginButtonProps {
  authenticationSession: schemas['AuthenticationSession'] | null
  email?: string
  returnTo?: string
  organizationSlug?: string
  onFallbackToEmail?: () => void
}

const PasskeyLoginButton = ({
  authenticationSession,
  email,
  returnTo,
  organizationSlug,
  onFallbackToEmail,
}: PasskeyLoginButtonProps) => {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const hasSessionRef = useRef(Boolean(authenticationSession))
  const authSessionStart = useAuthSessionStart()
  const orgAuthSessionStart = useOrgAuthSessionStart(organizationSlug ?? '')
  const loginOptions = usePasskeyLoginOptions()
  const loginVerify = usePasskeyLoginVerify()

  const handleClick = async () => {
    setError(null)

    if (!isWebAuthnSupported()) {
      setError(
        isLocalIpHostname()
          ? 'Passkeys require http://localhost:3000 instead of 127.0.0.1, or HTTPS.'
          : 'Passkeys are not supported in this browser. Sign in with Email OTP instead.',
      )
      return
    }

    setLoading(true)
    try {
      if (!authenticationSession && !hasSessionRef.current) {
        if (organizationSlug) {
          await orgAuthSessionStart.mutateAsync(returnTo)
        } else {
          await authSessionStart.mutateAsync(returnTo)
        }
        hasSessionRef.current = true
      }

      const trimmedEmail = email?.trim() || undefined
      const optionsResult = await loginOptions.mutateAsync({
        email: trimmedEmail ?? null,
      })

      if (optionsResult.error || !optionsResult.data) {
        if (optionsResult.response?.status === 401) {
          hasSessionRef.current = false
        }
        const errObj = optionsResult.error as
          | { error?: string; redirect_url?: string }
          | undefined
        if (errObj?.error === 'SSORequired' && errObj.redirect_url) {
          window.location.assign(errObj.redirect_url)
          return
        }
        setError(
          extractApiErrorMessage(
            optionsResult.error,
            'Could not start passkey sign-in. Try Email OTP instead.',
          ),
        )
        return
      }

      const credential = await startPasskeyAuthentication(
        optionsResult.data.options,
      )

      const verifyResult = await loginVerify.mutateAsync({
        challenge_token: optionsResult.data.challenge_token,
        credential,
      })

      if (verifyResult.error) {
        setError(
          extractApiErrorMessage(
            verifyResult.error,
            'Passkey verification failed. Try Email OTP instead.',
          ),
        )
        onFallbackToEmail?.()
        return
      }

      window.location.href = organizationSlug
        ? getOrgAuthenticationSessionCompleteURL(organizationSlug)
        : `${getPublicServerURL()}/v1/auth/complete`
    } catch (err) {
      setError(getFriendlyPasskeyError(err, 'login'))
      onFallbackToEmail?.()
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex flex-col gap-y-2">
      <Button
        type="button"
        variant="secondary"
        fullWidth
        loading={loading}
        disabled={loading}
        wrapperClassNames="space-x-2"
        onClick={handleClick}
      >
        <KeyRound fontSize="small" />
        <span>Sign in with Passkey</span>
      </Button>
      {error && (
        <Text variant="caption" color="muted">
          <span className="text-red-500 dark:text-red-400">{error}</span>
        </Text>
      )}
    </div>
  )
}

export default PasskeyLoginButton
