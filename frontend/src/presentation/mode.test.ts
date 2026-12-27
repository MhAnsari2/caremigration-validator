import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  PRESENTATION_STORAGE_KEY,
  adjacentPresentationMode,
  readPresentationMode,
  writePresentationMode,
} from './mode.ts'
import { WORKSPACE_DESTINATIONS } from './destinations.ts'

class MemoryStorage {
  readonly values = new Map<string, string>()
  failWrites = false
  failReads = false

  getItem(key: string): string | null {
    if (this.failReads) {
      throw new Error('storage blocked')
    }
    return this.values.get(key) ?? null
  }

  setItem(key: string, value: string): void {
    if (this.failWrites) {
      throw new Error('storage blocked')
    }
    this.values.set(key, value)
  }
}

describe('presentation preference', () => {
  it('uses Guided when nothing is stored', () => {
    assert.equal(readPresentationMode(new MemoryStorage()), 'guided')
    assert.equal(readPresentationMode(null), 'guided')
  })

  it('keeps an explicit Guided or Professional choice', () => {
    const storage = new MemoryStorage()
    assert.equal(writePresentationMode(storage, 'professional'), true)
    assert.equal(storage.values.get(PRESENTATION_STORAGE_KEY), 'professional')
    assert.equal(readPresentationMode(storage), 'professional')
    assert.equal(writePresentationMode(storage, 'guided'), true)
    assert.equal(readPresentationMode(storage), 'guided')
  })

  it('falls back to Guided for an invalid value or a failed read', () => {
    const storage = new MemoryStorage()
    storage.values.set(PRESENTATION_STORAGE_KEY, 'compact')
    assert.equal(readPresentationMode(storage), 'guided')
    storage.failReads = true
    assert.equal(readPresentationMode(storage), 'guided')
  })

  it('reports a failed write without throwing', () => {
    const storage = new MemoryStorage()
    storage.failWrites = true
    assert.equal(writePresentationMode(storage, 'professional'), false)
    assert.equal(storage.values.has(PRESENTATION_STORAGE_KEY), false)
    assert.equal(writePresentationMode(null, 'professional'), false)
  })

  it('stores only the mode string', () => {
    const storage = new MemoryStorage()
    writePresentationMode(storage, 'professional')
    assert.deepEqual([...storage.values.keys()], [PRESENTATION_STORAGE_KEY])
    assert.equal(storage.values.get(PRESENTATION_STORAGE_KEY), 'professional')
  })

  it('moves between the two modes with the arrow-key direction', () => {
    assert.equal(adjacentPresentationMode('guided', 1), 'professional')
    assert.equal(adjacentPresentationMode('professional', 1), 'guided')
    assert.equal(adjacentPresentationMode('guided', -1), 'professional')
    assert.equal(adjacentPresentationMode('professional', -1), 'guided')
  })
})

describe('workspace destinations', () => {
  it('uses one destination list for both presentations', () => {
    assert.deepEqual(
      WORKSPACE_DESTINATIONS.map((item) => item.id),
      ['runs', 'new-run', 'summary', 'issues'],
    )
    for (const item of WORKSPACE_DESTINATIONS) {
      assert.ok(item.guided.length > 0)
      assert.ok(item.professional.length > 0)
    }
    const runs = WORKSPACE_DESTINATIONS[0]
    const created = WORKSPACE_DESTINATIONS[1]
    const issues = WORKSPACE_DESTINATIONS[3]
    assert.equal(runs.guided, 'Migrations')
    assert.equal(runs.professional, 'Migration runs')
    assert.equal(created.guided, 'New migration')
    assert.equal(created.professional, 'New migration run')
    assert.equal(issues.guided, 'Review issues')
    assert.equal(issues.professional, 'Exception explorer')
  })
})
