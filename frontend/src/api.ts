export function apiPath(path: string): string {
  return `${import.meta.env.DEV ? '/api' : ''}${path}`
}