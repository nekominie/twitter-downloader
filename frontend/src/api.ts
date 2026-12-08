export class ApiError extends Error {
  status: number
  needsCookies: boolean

  constructor(message: string, status: number, needsCookies = false) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.needsCookies = needsCookies
  }
}

let unauthorizedCallback: (() => void) | null = null

export function onUnauthorized(cb: () => void): void {
  unauthorizedCallback = cb
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  ignore401Handler = false,
): Promise<T> {
  const headers = new Headers(options.headers || {})
  headers.set('X-Requested-With', 'XMLHttpRequest')
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  const res = await fetch(path, {
    ...options,
    headers,
    credentials: 'same-origin',
  })

  if (!res.ok) {
    let detail = `Error HTTP ${res.status}`
    let needsCookies = false
    try {
      const data = await res.json()
      if (data?.detail) detail = String(data.detail)
      if (data?.needs_cookies) needsCookies = true
    } catch {
      // Ignorar si no es JSON
    }

    if (res.status === 401 && !ignore401Handler && unauthorizedCallback) {
      unauthorizedCallback()
    }

    throw new ApiError(detail, res.status, needsCookies)
  }

  return (await res.json()) as T
}
