import assert from 'node:assert/strict'
import { it } from 'node:test'
import { createMappingReviewSession, type MappingReviewCall } from './mappingReviewSession.ts'
import type { MappingReview } from '../types.ts'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: Error) => void
  const promise = new Promise<T>((yes, no) => {
    resolve = yes
    reject = no
  })
  return { promise, resolve, reject }
}

const settle = async () => {
  for (let i = 0; i < 8; i += 1) {
    await Promise.resolve()
  }
}

function review(sourceColumn: string, accepted: boolean, errors: string[] = []): MappingReview {
  return {
    profileId: 'profile-patient-v1',
    profileVersion: '1',
    headers: [sourceColumn],
    originalHeaders: [sourceColumn],
    recordCount: 1,
    destinationFields: [],
    dateFormats: [],
    suggestions: [{
      destinationField: 'family_name',
      sourceColumn,
      reason: `Suggest ${sourceColumn}`,
    }],
    codeValues: [],
    validation: { accepted, errors },
  }
}

function call(sourceKey: string): MappingReviewCall {
  return {
    sourceKey,
    profileId: sourceKey.split(':')[1] ?? 'profile-patient-v1',
    file: new File(['Id\nA'], `${sourceKey}.csv`, { type: 'text/csv' }),
    columnMapping: null,
  }
}

function setup() {
  const calls: { sourceKey: string; result: ReturnType<typeof deferred<MappingReview>> }[] = []
  const session = createMappingReviewSession((input) => {
    const result = deferred<MappingReview>()
    calls.push({ sourceKey: input.file.name.replace(/\.csv$/, ''), result })
    return result.promise
  })
  return { session, calls }
}

it('drops a delayed review after the selected file changes', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { session, calls } = setup()
  session.schedule(call('file-a:profile-patient-v1'))
  t.mock.timers.tick(200)
  session.invalidate('source')
  session.schedule(null)
  calls[0].result.resolve(review('LAST', true))
  await settle()
  assert.equal(session.getSnapshot().review, null)
  assert.equal(session.getSnapshot().error, null)

  session.schedule(call('file-b:profile-patient-v1'))
  t.mock.timers.tick(200)
  calls[1].result.resolve(review('MRN', false, ['patient_ref is not mapped.']))
  await settle()
  assert.deepEqual(
    session.getSnapshot().review?.suggestions.map((item) => item.sourceColumn),
    ['MRN'],
  )
  assert.equal(session.getSnapshot().review?.validation.accepted, false)
})

it('drops a delayed review after the destination profile changes', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { session, calls } = setup()
  session.schedule(call('file-a:profile-patient-v1'))
  t.mock.timers.tick(200)
  session.invalidate('source')
  session.schedule(call('file-a:profile-other'))
  calls[0].result.resolve(review('LAST', true, ['stale approval']))
  await settle()
  assert.equal(session.getSnapshot().review, null)
  assert.equal(session.getSnapshot().error, null)

  t.mock.timers.tick(200)
  calls[1].result.resolve(review('MRN', true))
  await settle()
  assert.equal(session.getSnapshot().review?.validation.accepted, true)
  assert.deepEqual(
    session.getSnapshot().review?.suggestions.map((item) => item.sourceColumn),
    ['MRN'],
  )
})

it('clears approval immediately and ignores a delayed draft response', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { session, calls } = setup()
  const source = call('file-a:profile-patient-v1')
  session.schedule(source)
  t.mock.timers.tick(200)
  calls[0].result.resolve(review('LAST', true))
  await settle()

  session.invalidate('draft')
  assert.equal(session.getSnapshot().review?.validation.accepted, false)
  assert.deepEqual(session.getSnapshot().review?.validation.errors, [])
  assert.deepEqual(
    session.getSnapshot().review?.suggestions.map((item) => item.sourceColumn),
    ['LAST'],
  )

  session.schedule({ ...source, columnMapping: null })
  t.mock.timers.tick(200)
  session.invalidate('draft')
  session.schedule({ ...source, columnMapping: null })
  calls[1].result.resolve(review('SSN', true, ['stale approval']))
  await settle()
  assert.equal(session.getSnapshot().review?.validation.accepted, false)
  assert.deepEqual(
    session.getSnapshot().review?.suggestions.map((item) => item.sourceColumn),
    ['LAST'],
  )
  assert.equal(session.getSnapshot().error, null)

  t.mock.timers.tick(200)
  calls[2].result.resolve(review('LAST', true))
  await settle()
  assert.equal(session.getSnapshot().review?.validation.accepted, true)
  assert.deepEqual(
    session.getSnapshot().review?.suggestions.map((item) => item.sourceColumn),
    ['LAST'],
  )
})

it('does not restore an error from a request that was already invalidated', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { session, calls } = setup()
  session.schedule(call('file-a:profile-patient-v1'))
  t.mock.timers.tick(200)
  session.invalidate('source')
  session.schedule(null)
  calls[0].result.reject(new Error('stale mapping failure'))
  await settle()
  assert.equal(session.getSnapshot().error, null)
  assert.equal(session.getSnapshot().review, null)

  session.schedule(call('file-b:profile-patient-v1'))
  t.mock.timers.tick(200)
  calls[1].result.reject(new Error('current mapping failure'))
  await settle()
  assert.equal(session.getSnapshot().error, 'current mapping failure')
  assert.equal(session.getSnapshot().review, null)
})
