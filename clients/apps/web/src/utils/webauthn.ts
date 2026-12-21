const base64urlToBuffer = (value: string): ArrayBuffer => {
  const padded = value.replace(/-/g, '+').replace(/_/g, '/')
  const padLength = (4 - (padded.length % 4)) % 4
  const binary = atob(padded + '='.repeat(padLength))
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  return bytes.buffer
}

const bufferToBase64url = (buffer: ArrayBuffer): string => {
  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i])
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export const isLocalIpHostname = (): boolean => {
  if (typeof window === 'undefined') return false
  const host = window.location.hostname
  return host === '127.0.0.1' || host === '::1' || host === '[::1]'
}

export const isWebAuthnSupported = (): boolean => {
  if (typeof window === 'undefined') return false
  return (
    window.isSecureContext &&
    typeof window.PublicKeyCredential !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    typeof navigator.credentials?.create === 'function' &&
    typeof navigator.credentials?.get === 'function'
  )
}

interface RawDescriptor {
  type: PublicKeyCredentialType
  id: string
  transports?: AuthenticatorTransport[]
}

const parseDescriptors = (
  descriptors?: RawDescriptor[] | null,
): PublicKeyCredentialDescriptor[] | undefined => {
  if (!descriptors) return undefined
  return descriptors.map((item) => ({
    ...item,
    id: base64urlToBuffer(item.id),
  }))
}

export const startPasskeyRegistration = async (
  rawOptions: Record<string, unknown>,
): Promise<Record<string, unknown>> => {
  const options = rawOptions as {
    rp: PublicKeyCredentialRpEntity
    user: Omit<PublicKeyCredentialUserEntity, 'id'> & { id: string }
    challenge: string
    pubKeyCredParams: PublicKeyCredentialParameters[]
    timeout?: number
    excludeCredentials?: RawDescriptor[]
    authenticatorSelection?: AuthenticatorSelectionCriteria
    attestation?: AttestationConveyancePreference
  }

  const publicKey: PublicKeyCredentialCreationOptions = {
    ...options,
    challenge: base64urlToBuffer(options.challenge),
    user: {
      ...options.user,
      id: base64urlToBuffer(options.user.id),
    },
    excludeCredentials: parseDescriptors(options.excludeCredentials),
  }

  const credential = (await navigator.credentials.create({
    publicKey,
  })) as PublicKeyCredential | null

  if (!credential) {
    throw new DOMException('Passkey creation was canceled.', 'NotAllowedError')
  }

  const response = credential.response as AuthenticatorAttestationResponse
  const transports =
    typeof response.getTransports === 'function' ? response.getTransports() : []

  return {
    id: credential.id,
    rawId: bufferToBase64url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? null,
    response: {
      clientDataJSON: bufferToBase64url(response.clientDataJSON),
      attestationObject: bufferToBase64url(response.attestationObject),
      transports,
    },
  }
}

export const startPasskeyAuthentication = async (
  rawOptions: Record<string, unknown>,
): Promise<Record<string, unknown>> => {
  const options = rawOptions as {
    challenge: string
    rpId?: string
    timeout?: number
    allowCredentials?: RawDescriptor[]
    userVerification?: UserVerificationRequirement
  }

  const publicKey: PublicKeyCredentialRequestOptions = {
    ...options,
    challenge: base64urlToBuffer(options.challenge),
    allowCredentials: parseDescriptors(options.allowCredentials),
  }

  const credential = (await navigator.credentials.get({
    publicKey,
  })) as PublicKeyCredential | null

  if (!credential) {
    throw new DOMException('Passkey verification was canceled.', 'NotAllowedError')
  }

  const response = credential.response as AuthenticatorAssertionResponse

  return {
    id: credential.id,
    rawId: bufferToBase64url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? null,
    response: {
      clientDataJSON: bufferToBase64url(response.clientDataJSON),
      authenticatorData: bufferToBase64url(response.authenticatorData),
      signature: bufferToBase64url(response.signature),
      userHandle: response.userHandle
        ? bufferToBase64url(response.userHandle)
        : null,
    },
  }
}

export const getFriendlyPasskeyError = (
  err: unknown,
  context: 'login' | 'register',
): string => {
  if (err instanceof DOMException) {
    switch (err.name) {
      case 'NotAllowedError':
        if (/permissions policy|not enabled in this document/i.test(err.message)) {
          return 'Passkeys are disabled by browser permissions policy on this page.'
        }
        return context === 'login'
          ? 'No passkey was verified on this device. Keep Bluetooth on to sign in via QR code from your phone, or sign in with Email OTP.'
          : 'Passkey setup was canceled or timed out.'
      case 'AbortError':
        return context === 'login'
          ? 'No passkey was verified on this device. Keep Bluetooth on to sign in via QR code from your phone, or sign in with Email OTP.'
          : 'Passkey setup was canceled or timed out.'
      case 'InvalidStateError':
        return 'A passkey on this device is already saved to your account.'
      case 'SecurityError':
        return 'Passkeys require HTTPS or http://localhost.'
      case 'NotSupportedError':
        return 'This browser or device does not support passkeys.'
    }
  }
  return context === 'login'
    ? 'Could not verify passkey. You can sign in with Email OTP instead.'
    : 'Failed to register passkey. Please try again.'
}
