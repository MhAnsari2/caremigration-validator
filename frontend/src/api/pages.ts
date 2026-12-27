export const MAX_PAGE_LIMIT = 200

export interface ItemPage<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export class IncompletePagesError extends Error {
  constructor() {
    super('The list could not be loaded completely.')
    this.name = 'IncompletePagesError'
  }
}

function whole(value: number): boolean {
  return Number.isInteger(value) && value >= 0
}

/**
 * Follows limit and offset until items cover total.
 * A failed, short, or inconsistent page rejects the whole read.
 */
export async function readAllPages<T>(
  fetchPage: (offset: number, limit: number) => Promise<ItemPage<T>>,
  options?: { limit?: number; key?: (item: T) => string },
): Promise<T[]> {
  const limit = options?.limit ?? MAX_PAGE_LIMIT
  if (!Number.isInteger(limit) || limit < 1 || limit > MAX_PAGE_LIMIT) {
    throw new IncompletePagesError()
  }

  const items: T[] = []
  const seen = new Set<string>()
  const key = options?.key
  let total: number | null = null
  let offset = 0

  for (;;) {
    const page = await fetchPage(offset, limit)
    if (
      !Array.isArray(page.items) ||
      !whole(page.total) ||
      !Number.isInteger(page.limit) ||
      page.limit < 1 ||
      page.limit > MAX_PAGE_LIMIT ||
      !whole(page.offset) ||
      page.offset !== offset ||
      page.items.length > page.limit
    ) {
      throw new IncompletePagesError()
    }
    if (total === null) {
      total = page.total
    } else if (page.total !== total) {
      throw new IncompletePagesError()
    }

    const remaining = total - offset
    if (page.items.length > remaining || page.items.length < Math.min(page.limit, remaining)) {
      throw new IncompletePagesError()
    }
    if (key) {
      for (const item of page.items) {
        const id = key(item)
        if (seen.has(id)) {
          throw new IncompletePagesError()
        }
        seen.add(id)
      }
    }

    items.push(...page.items)
    offset += page.items.length
    if (offset === total) {
      return items
    }
  }
}
