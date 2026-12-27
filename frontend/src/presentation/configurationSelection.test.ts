import assert from 'node:assert/strict'
import { it } from 'node:test'
import {
  configurationIdentityKey,
  createConfigurationSelection,
  type ConfigurationIdentity,
} from './configurationSelection.ts'

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((yes) => {
    resolve = yes
  })
  return { promise, resolve }
}

const settle = async () => {
  await new Promise((resolve) => setTimeout(resolve, 0))
  for (let i = 0; i < 8; i += 1) {
    await Promise.resolve()
  }
}

function identity(overrides: Partial<ConfigurationIdentity> = {}): ConfigurationIdentity {
  return {
    fileEpoch: 1,
    profileId: 'profile-patient-v1',
    revisionId: 'rev-1',
    mappingStamp: 'mapping-a',
    ...overrides,
  }
}

it('uses the file generation instead of identical file metadata', () => {
  const metadata = { name: 'roster.csv', size: 180, lastModified: 1_700_000_000_000 }
  const first = configurationIdentityKey(identity({ fileEpoch: 1 }))
  const second = configurationIdentityKey(identity({ fileEpoch: 2 }))
  assert.notEqual(first, second)
  assert.equal(metadata.name, 'roster.csv')
  assert.equal(metadata.size, 180)
  assert.equal(metadata.lastModified, 1_700_000_000_000)
  assert.equal(first.includes('roster.csv'), false)
  assert.equal(first.includes(String(metadata.size)), false)
})

it('drops a delayed compatibility result after the file generation changes', async () => {
  const session = createConfigurationSelection<{ compatible: boolean }>(0)
  const first = deferred<{ compatible: boolean }>()
  const second = deferred<{ compatible: boolean }>()
  session.observe(identity({ fileEpoch: 1 }), () => first.promise)
  await settle()
  session.observe(identity({ fileEpoch: 2 }), () => second.promise)
  assert.equal(session.getSnapshot().report, null)
  assert.equal(session.getSnapshot().confirmed, false)
  first.resolve({ compatible: true })
  await settle()
  assert.equal(session.getSnapshot().report, null)
  second.resolve({ compatible: false })
  await settle()
  assert.equal(session.getSnapshot().report?.compatible, false)
  assert.equal(session.getSnapshot().checking, false)
})

it('does not restore confirmation when an earlier revision is selected again', async () => {
  const session = createConfigurationSelection<{ compatible: boolean }>(0)
  const first = deferred<{ compatible: boolean }>()
  const second = deferred<{ compatible: boolean }>()
  const third = deferred<{ compatible: boolean }>()
  const original = identity()
  const other = identity({ revisionId: 'rev-2', mappingStamp: 'mapping-b' })
  session.observe(original, () => first.promise)
  await settle()
  first.resolve({ compatible: true })
  await settle()
  session.confirm(original)
  assert.equal(session.getSnapshot().confirmed, true)

  session.observe(other, () => second.promise)
  assert.equal(session.getSnapshot().confirmed, false)
  assert.equal(session.getSnapshot().report, null)
  await settle()
  second.resolve({ compatible: true })
  await settle()
  assert.equal(session.getSnapshot().confirmed, false)

  session.observe(original, () => third.promise)
  await settle()
  third.resolve({ compatible: true })
  await settle()
  assert.equal(session.getSnapshot().confirmed, false)
  assert.equal(session.getSnapshot().report?.compatible, true)
})

it('clears confirmation when the profile or mapping changes', async () => {
  const session = createConfigurationSelection<{ compatible: boolean }>(0)
  const ready = deferred<{ compatible: boolean }>()
  const current = identity()
  session.observe(current, () => ready.promise)
  await settle()
  ready.resolve({ compatible: true })
  await settle()
  session.confirm(current)
  assert.equal(session.getSnapshot().confirmed, true)

  const profile = deferred<{ compatible: boolean }>()
  session.observe(identity({ profileId: 'profile-other' }), () => profile.promise)
  assert.equal(session.getSnapshot().confirmed, false)
  assert.equal(session.getSnapshot().checking, true)
  await settle()
  profile.resolve({ compatible: true })
  await settle()

  session.confirm(identity({ profileId: 'profile-other' }))
  const mapping = deferred<{ compatible: boolean }>()
  session.observe(identity({ profileId: 'profile-other', mappingStamp: 'mapping-c' }), () => mapping.promise)
  assert.equal(session.getSnapshot().confirmed, false)
  assert.equal(session.getSnapshot().report, null)
})
