import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { IncompletePagesError, readAllPages } from './pages.ts'

interface Row {
  id: string
}

function rows(count: number): Row[] {
  return Array.from({ length: count }, (_, index) => ({ id: `row-${index}` }))
}

function serve(source: Row[], pageLimit = 200) {
  const seen: number[] = []
  return {
    seen,
    async fetchPage(offset: number, limit: number) {
      seen.push(offset)
      assert.equal(limit, pageLimit)
      return {
        items: source.slice(offset, offset + limit),
        total: source.length,
        limit,
        offset,
      }
    },
  }
}

describe('readAllPages', () => {
  it('collects a synthetic list larger than the 200-item maximum page', async () => {
    const source = rows(201)
    const api = serve(source)
    const items = await readAllPages(api.fetchPage, { key: (row) => row.id })

    assert.equal(items.length, 201)
    assert.equal(items[0]?.id, 'row-0')
    assert.equal(items[200]?.id, 'row-200')
    assert.deepEqual(api.seen, [0, 200])
  })

  it('keeps reading full pages until a longer synthetic list is complete', async () => {
    const source = rows(450)
    const api = serve(source, 200)
    const items = await readAllPages(api.fetchPage, { key: (row) => row.id })

    assert.equal(items.length, 450)
    assert.equal(items[449]?.id, 'row-449')
    assert.deepEqual(api.seen, [0, 200, 400])
  })

  it('follows a smaller echoed page size without skipping rows', async () => {
    const source = rows(250)
    const seen: number[] = []
    const items = await readAllPages(
      async (offset) => {
        seen.push(offset)
        const limit = 100
        return { items: source.slice(offset, offset + limit), total: source.length, limit, offset }
      },
      { key: (row) => row.id },
    )

    assert.equal(items.length, 250)
    assert.deepEqual(
      items.map((row) => row.id),
      source.map((row) => row.id),
    )
    assert.deepEqual(seen, [0, 100, 200])
  })

  it('returns an empty list when total is zero', async () => {
    const items = await readAllPages(async (offset, limit) => ({
      items: [],
      total: 0,
      limit,
      offset,
    }))
    assert.deepEqual(items, [])
  })

  it('rejects a failed later page without returning the earlier rows', async () => {
    const source = rows(201)
    let calls = 0
    await assert.rejects(
      readAllPages(async (offset, limit) => {
        calls += 1
        if (calls > 1) {
          throw new Error('The API could not be reached.')
        }
        return { items: source.slice(0, limit), total: source.length, limit, offset }
      }),
      (error: unknown) => {
        assert.ok(error instanceof Error)
        assert.equal(error.name, 'Error')
        assert.equal(error.message, 'The API could not be reached.')
        return true
      },
    )
    assert.equal(calls, 2)
  })

  it('rejects a short page before total is reached', async () => {
    const source = rows(250)
    await assert.rejects(
      readAllPages(async (offset, limit) => {
        const items = offset === 0 ? source.slice(0, limit) : source.slice(offset, offset + 1)
        return { items, total: source.length, limit, offset }
      }),
      IncompletePagesError,
    )
  })

  it('rejects an offset, total, or duplicate that would hide rows', async () => {
    await assert.rejects(
      readAllPages(async () => ({ items: rows(1), total: 2, limit: 200, offset: 0 })),
      IncompletePagesError,
    )
    await assert.rejects(
      readAllPages(async (offset, limit) => ({
        items: rows(1),
        total: 2,
        limit,
        offset: offset === 0 ? 5 : offset,
      })),
      IncompletePagesError,
    )
    await assert.rejects(
      readAllPages(async (offset, limit) => ({
        items: offset === 0 ? rows(200) : [{ id: 'row-0' }],
        total: offset === 0 ? 201 : 400,
        limit,
        offset,
      })),
      IncompletePagesError,
    )
    await assert.rejects(
      readAllPages(
        async (offset, limit) => ({
          items: offset === 0 ? rows(200) : [{ id: 'row-0' }],
          total: 201,
          limit,
          offset,
        }),
        { key: (row) => row.id },
      ),
      IncompletePagesError,
    )
  })
})
