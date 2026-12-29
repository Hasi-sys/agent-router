import { apiPath } from './api'
import type { CustomerIdentity } from './Login'

async function send(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers)
  headers.set('X-Agent-Router', 'workspace')
  return fetch(apiPath(path), {
    ...init,
    headers,
    credentials: 'same-origin',
    mode: 'same-origin',
    cache: 'no-store',
    redirect: 'error',
  })
}

async function identity(response: Response): Promise<CustomerIdentity> {
  if (response.status === 429) {
    throw new Error('Too many requests. Please try again later.')
  }

  if (!response.ok) {
    throw new Error('Unable to verify your session.')
  }

  const data = await response.json()

  if (
    typeof data?.customer_id !== 'string' || !data.customer_id ||
    typeof data.name !== 'string' ||
    !Number.isSafeInteger(data.monthly_limit)
  ) {
    throw new Error('Invalid account response.')
  }

  return {
    customer_id: data.customer_id,
    name: data.name,
    monthly_limit: data.monthly_limit,
  }
}

export async function login(apiKey: string) {
  const key = apiKey.trim()

  if (!key) {
    throw new Error('Please enter your customer API key.')
  }

  const response = await send('/auth/login', {
    method: 'POST',
    headers: { 'X-API-Key': key },
  })

  if (response.status === 401 || response.status === 403) {
    throw new Error('Sign-in failed. Check your customer API key.')
  }

  return identity(response)
}

export async function restoreSession(signal: AbortSignal) {
  const response = await send('/auth/session', { signal })

  if (response.status === 401) {
    return null
  }

  return identity(response)
}

export async function logout() {
  const response = await send('/auth/logout', {
    method: 'POST',
  })

  if (response.status !== 204) {
    throw new Error('Sign-out failed. Please retry.')
  }
}

type WorkspacePath =
  | '/usage'
  | '/stats'
  | '/enrich'
  | '/requests'
  | `/requests?${string}`
  | `/requests/${string}`

export async function workspaceFetch(
  customerId: string,
  path: WorkspacePath,
  init: RequestInit = {},
) {
  if (!customerId) {
    throw new Error('Missing workspace identity.')
  }

  const headers = new Headers(init.headers)

  headers.delete('X-API-Key')
  headers.set('X-Workspace-Customer', customerId)

  const response = await send(path, {
    ...init,
    headers,
  })

  if (
    !init.signal?.aborted &&
    [401, 409].includes(response.status)
  ) {
    window.dispatchEvent(
      new CustomEvent('workspace-invalid', {
        detail: {
          customerId,
          status: response.status,
        },
      }),
    )
  }

  return response
}
