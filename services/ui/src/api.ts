declare global {
  interface Window {
    API_BASE_URL?: string
  }
}

type GatewayError = {
  error?: {
    message?: string
    details?: { errors?: { loc: (string | number)[]; msg: string }[] }
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

export async function apiResponse(path: string, options: RequestInit = {}, token?: string): Promise<Response> {
  const baseUrl = (window.API_BASE_URL ?? '/api').replace(/\/+$/, '')
  const headers = new Headers(options.headers)
  if (options.body) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)

  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, { ...options, headers })
  } catch (error) {
    if (options.signal?.aborted) throw error
    throw new Error('Could not reach the gateway. Try again.')
  }

  if (!response.ok) {
    const payload: GatewayError | null = await response.json().catch(() => null)
    const fields = payload?.error?.details?.errors?.map(({ loc, msg }) =>
      `${String(loc.at(-1) ?? 'Field').replaceAll('_', ' ')}: ${msg}`,
    )
    const retry = response.status === 429 && response.headers.get('Retry-After')
    const message = fields?.length
      ? fields.join('. ')
      : payload?.error?.message ?? `The gateway returned HTTP ${response.status}.`
    throw new ApiError(response.status, retry ? `${message} Try again in ${retry} seconds.` : message)
  }
  return response
}

export async function api<T>(path: string, options?: RequestInit, token?: string): Promise<T> {
  const response = await apiResponse(path, options, token)
  return response.json() as Promise<T>
}
