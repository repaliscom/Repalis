'use client'

import { ConfirmModal } from '@/components/Modal/ConfirmModal'
import { useModal } from '@/components/Modal/useModal'
import { toast } from '@/components/Toast/use-toast'
import {
  usePasskeyDelete,
  usePasskeyRegisterOptions,
  usePasskeyRegisterVerify,
  usePasskeyRename,
  usePasskeys,
} from '@/hooks'
import {
  extractApiErrorMessage,
  isSessionNotFreshError,
} from '@/utils/api/errors'
import {
  getFriendlyPasskeyError,
  isLocalIpHostname,
  isWebAuthnSupported,
  startPasskeyRegistration,
} from '@/utils/webauthn'
import { schemas } from '@repalis/client'
import { Button, Input, Modal, Pill, Text } from '@repalis/orbit'
import { Box } from '@repalis/orbit/Box'
import { KeyRound } from '@repalis/orbit/icons'
import FormattedDateTime from '@repalis/ui/components/atoms/FormattedDateTime'
import { useState } from 'react'
import { SettingsGroup, SettingsGroupRow } from './SettingsGroup'

const PasskeySettings = () => {
  const passkeysQuery = usePasskeys()
  const registerOptions = usePasskeyRegisterOptions()
  const registerVerify = usePasskeyRegisterVerify()
  const renamePasskey = usePasskeyRename()
  const deletePasskey = usePasskeyDelete()

  const [isRegistering, setIsRegistering] = useState(false)
  const [selectedToDelete, setSelectedToDelete] = useState<
    schemas['PasskeyRead'] | null
  >(null)
  const [selectedToRename, setSelectedToRename] = useState<
    schemas['PasskeyRead'] | null
  >(null)
  const [renameValue, setRenameValue] = useState('')

  const {
    isShown: isDeleteShown,
    show: showDelete,
    hide: hideDelete,
  } = useModal()
  const {
    isShown: isRenameShown,
    show: showRename,
    hide: hideRename,
  } = useModal()

  const passkeys = passkeysQuery.data?.items ?? []

  const handleAddPasskey = async () => {
    if (!isWebAuthnSupported()) {
      toast({
        title: 'Passkeys unavailable',
        description: isLocalIpHostname()
          ? 'Open http://localhost:3000 instead of 127.0.0.1 to add a passkey locally.'
          : 'This browser does not support WebAuthn passkeys.',
        variant: 'error',
      })
      return
    }

    setIsRegistering(true)
    try {
      const optionsRes = await registerOptions.mutateAsync()
      if (optionsRes.error || !optionsRes.data) {
        if (!isSessionNotFreshError(optionsRes.error)) {
          toast({
            title: 'Could not start passkey setup',
            description: extractApiErrorMessage(optionsRes.error),
            variant: 'error',
          })
        }
        return
      }

      const credential = await startPasskeyRegistration(optionsRes.data.options)
      const verifyRes = await registerVerify.mutateAsync({
        challenge_token: optionsRes.data.challenge_token,
        credential,
      })
      if (verifyRes.error || !verifyRes.data) {
        if (!isSessionNotFreshError(verifyRes.error)) {
          toast({
            title: 'Could not save passkey',
            description: extractApiErrorMessage(verifyRes.error),
            variant: 'error',
          })
        }
        return
      }

      toast({
        title: 'Passkey added',
        description: `${verifyRes.data.device_name} is now ready for one-tap sign-in.`,
      })
    } catch (err) {
      toast({
        title: 'Passkey setup canceled',
        description: getFriendlyPasskeyError(err, 'register'),
        variant: 'error',
      })
    } finally {
      setIsRegistering(false)
    }
  }

  const handleRenameSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedToRename) return
    const trimmed = renameValue.trim()
    if (!trimmed) return

    const res = await renamePasskey.mutateAsync({
      passkeyId: selectedToRename.id,
      deviceName: trimmed,
    })
    if (res.error) {
      if (!isSessionNotFreshError(res.error)) {
        toast({
          title: 'Could not rename passkey',
          description: extractApiErrorMessage(res.error),
          variant: 'error',
        })
      }
      return
    }
    hideRename()
    setSelectedToRename(null)
    toast({ title: 'Passkey renamed' })
  }

  const handleConfirmDelete = async () => {
    if (!selectedToDelete) return
    const res = await deletePasskey.mutateAsync(selectedToDelete.id)
    if (res.error) {
      if (!isSessionNotFreshError(res.error)) {
        toast({
          title: 'Could not remove passkey',
          description: extractApiErrorMessage(res.error),
          variant: 'error',
        })
      }
      return
    }
    hideDelete()
    setSelectedToDelete(null)
    toast({ title: 'Passkey removed' })
  }

  return (
    <>
      <SettingsGroup>
        <SettingsGroupRow>
          <Box
            flexDirection={{ base: 'column', md: 'row' }}
            alignItems={{ md: 'center' }}
            justifyContent="between"
            gap="l"
          >
            <Box flexDirection="row" alignItems="center" columnGap="l">
              <KeyRound />
              <Box flexDirection="column" rowGap="xs">
                <Text variant="title">Passkeys</Text>
                <Text color="muted">
                  Sign in securely with Face ID, Touch ID, Windows Hello, or
                  another phone via QR code.
                </Text>
              </Box>
            </Box>
            <Button
              size="sm"
              loading={isRegistering}
              disabled={isRegistering}
              onClick={handleAddPasskey}
            >
              Add Passkey
            </Button>
          </Box>
        </SettingsGroupRow>

        {passkeys.map((passkey) => (
          <SettingsGroupRow key={passkey.id}>
            <Box
              flexDirection={{ base: 'column', md: 'row' }}
              alignItems={{ md: 'center' }}
              justifyContent="between"
              gap="m"
            >
              <Box flexDirection="column" rowGap="xs">
                <Box alignItems="center" columnGap="s" flexWrap="wrap">
                  <Text variant="body">{passkey.device_name}</Text>
                  {passkey.backed_up && <Pill color="green">Synced</Pill>}
                </Box>
                <Text variant="caption" color="muted">
                  Added <FormattedDateTime datetime={passkey.created_at} />
                  {' · '}
                  {passkey.last_used_at ? (
                    <>
                      Last used{' '}
                      <FormattedDateTime datetime={passkey.last_used_at} />
                    </>
                  ) : (
                    'Never used'
                  )}
                </Text>
              </Box>

              <Box flexDirection="row" alignItems="center" columnGap="s">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setSelectedToRename(passkey)
                    setRenameValue(passkey.device_name)
                    showRename()
                  }}
                >
                  Rename
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  loading={
                    deletePasskey.isPending &&
                    selectedToDelete?.id === passkey.id
                  }
                  onClick={() => {
                    setSelectedToDelete(passkey)
                    showDelete()
                  }}
                >
                  Remove
                </Button>
              </Box>
            </Box>
          </SettingsGroupRow>
        ))}
      </SettingsGroup>

      <Modal
        title="Rename Passkey"
        isShown={isRenameShown}
        hide={hideRename}
        modalContent={
          <Box
            as="form"
            onSubmit={handleRenameSubmit}
            flexDirection="column"
            rowGap="xl"
            padding="2xl"
          >
            <Input
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              placeholder="e.g. Rahul's iPhone"
              maxLength={120}
              required
            />
            <Box flexDirection="row" justifyContent="end" columnGap="s">
              <Button type="button" variant="ghost" onClick={hideRename}>
                Cancel
              </Button>
              <Button
                type="submit"
                loading={renamePasskey.isPending}
                disabled={!renameValue.trim() || renamePasskey.isPending}
              >
                Save
              </Button>
            </Box>
          </Box>
        }
      />

      <ConfirmModal
        isShown={isDeleteShown}
        hide={hideDelete}
        title="Remove Passkey?"
        description={`"${selectedToDelete?.device_name ?? 'This passkey'}" will no longer be able to sign in to your Repalis account.`}
        destructive
        destructiveText="Remove"
        onConfirm={handleConfirmDelete}
      />
    </>
  )
}

export default PasskeySettings
