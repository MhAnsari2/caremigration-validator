import assert from 'node:assert/strict'
import { it } from 'node:test'
import { createIssueEditing } from './issueEditing.ts'
import type { IssuePage, IssueQuery } from '../api/client.ts'
import type { MigrationIssue, IssueFilters } from '../types.ts'

const issue = (id = 'a', runId = 'one'): MigrationIssue => ({ id, runId, phase: 'readiness', recordKey: id,
  checkId: 'check', checkName: 'Check', explanation: 'Synthetic', severity: 'high',
  resolution: 'unreviewed', note: '', field: 'name', sourceValue: '' })
const page = (...items: MigrationIssue[]): IssuePage => ({ items, total: items.length, limit: 100, offset: 0 })
const filters: IssueFilters = { search: '', phase: 'all', severity: 'all', resolution: 'all' }
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: Error) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}
const settle = async () => { for (let i = 0; i < 12; i++) await Promise.resolve() }
function setup() {
  const writes: { id: string; patch: { note?: string; resolution?: MigrationIssue['resolution'] }; result: ReturnType<typeof deferred<MigrationIssue>> }[] = []
  const reads: { run: string; query?: IssueQuery; result: ReturnType<typeof deferred<IssuePage>> }[] = []
  const editing = createIssueEditing({
    listIssues(run, query) { const result = deferred<IssuePage>(); reads.push({ run, query, result }); return result.promise },
    updateIssue(id, patch) { const result = deferred<MigrationIssue>(); writes.push({ id, patch, result }); return result.promise },
  })
  editing.setRun('one')
  reads[0].result.resolve(page(issue(), issue('b')))
  return { editing, reads, writes }
}

it('debounces each issue independently and coalesces only that issue', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { editing, writes } = setup(); await settle()
  editing.note('a', 'first'); editing.note('b', 'second'); editing.note('a', 'latest')
  t.mock.timers.tick(399); assert.equal(writes.length, 0)
  t.mock.timers.tick(1)
  assert.deepEqual(writes.map(w => [w.id, w.patch]), [['b', { note: 'second' }], ['a', { note: 'latest' }]])
  writes.forEach(w => w.result.resolve({ ...issue(w.id), ...w.patch })); await settle()
  assert.equal(editing.getSnapshot().hasUnsaved, false)
})

it('serializes writes and reconciles only acknowledged fields', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { editing, writes } = setup(); await settle()
  editing.resolution('a', 'accepted')
  editing.note('a', 'new note')
  editing.resolution('a', 'confirmed-defect')
  assert.equal(writes.length, 1)
  writes[0].result.resolve({ ...issue(), resolution: 'accepted', note: 'stale' }); await settle()
  assert.deepEqual(writes[1].patch, { note: 'new note', resolution: 'confirmed-defect' })
  assert.equal(editing.getSnapshot().runIssues[0].note, 'new note')
  assert.equal(editing.getSnapshot().runIssues[0].resolution, 'confirmed-defect')
  writes[1].result.resolve({ ...issue(), ...writes[1].patch }); await settle()
  assert.equal(editing.getSnapshot().hasUnsaved, false)
})

it('retains failed drafts through reload/navigation and retries without losing newer edits', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { editing, writes, reads } = setup(); await settle()
  editing.note('a', 'keep me'); t.mock.timers.tick(400)
  writes[0].result.reject(new Error('offline')); await settle()
  assert.match(editing.getSnapshot().saveError!, /offline/)
  editing.resolution('b', 'accepted'); writes[1].result.resolve({ ...issue('b'), resolution: 'accepted' }); await settle()
  assert.match(editing.getSnapshot().saveError!, /offline/) // Other successes cannot clear A's error.
  editing.setRun('two'); editing.setRun('one')
  reads.at(-1)!.result.resolve(page(issue())); await settle()
  assert.equal(editing.getSnapshot().runIssues[0].note, 'keep me')
  editing.retrySaves()
  editing.note('a', 'newer')
  writes[2].result.resolve({ ...issue(), note: 'keep me' }); await settle()
  assert.equal(editing.getSnapshot().runIssues[0].note, 'newer')
  t.mock.timers.tick(400)
  assert.deepEqual(writes[3].patch, { note: 'newer' })
  writes[3].result.resolve({ ...issue(), note: 'newer' }); await settle()
  assert.equal(editing.getSnapshot().saveError, null)
})

it('refreshes the current server filter after save and drops stale filter responses', async () => {
  const { editing, reads, writes } = setup(); await settle()
  editing.setFilters({ ...filters, resolution: 'unreviewed' })
  reads[1].result.resolve(page(issue())); await settle()
  editing.resolution('a', 'accepted')
  editing.setFilters({ ...filters, resolution: 'accepted' })
  writes[0].result.resolve({ ...issue(), resolution: 'accepted' }); await settle()
  assert.equal(reads.at(-1)!.query!.resolution, 'accepted')
  reads.at(-1)!.result.resolve(page({ ...issue(), resolution: 'accepted' })); await settle()
  reads[2].result.resolve(page()); await settle()
  assert.equal(editing.getSnapshot().filteredIssues[0].id, 'a')
  editing.setFilters({ ...filters, resolution: 'unreviewed' })
  reads.at(-1)!.result.resolve(page()); await settle()
  assert.deepEqual(editing.getSnapshot().filteredIssues, [])
})

it('guards recovery refreshes across run A → B → A and filter changes', async () => {
  const { editing, reads, writes } = setup(); await settle()
  editing.resolution('a', 'accepted'); writes[0].result.reject(new Error('offline')); await settle()
  editing.retrySaves(); writes[1].result.resolve({ ...issue(), resolution: 'accepted' }); await settle()
  const oldSummary = reads.at(-2)!, oldFilter = reads.at(-1)!
  editing.setRun('two'); editing.setRun('one')
  reads.at(-1)!.result.resolve(page(issue('new')))
  editing.setFilters({ ...filters, search: 'new' })
  reads.at(-1)!.result.resolve(page(issue('new'))); await settle()
  oldSummary.result.resolve(page(issue('stale'))); oldFilter.result.reject(new Error('stale error')); await settle()
  assert.equal(editing.getSnapshot().runIssues[0].id, 'new')
  assert.equal(editing.getSnapshot().filteredIssues[0].id, 'new')
  assert.equal(editing.getSnapshot().filterError, null)
})

it('flushes navigation notes and isolates late save failures from the new run data', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { editing, writes, reads } = setup(); await settle()
  editing.note('a', 'leaving'); editing.setRun('two')
  assert.deepEqual(writes[0].patch, { note: 'leaving' })
  reads.at(-1)!.result.resolve(page(issue('other', 'two'))); await settle()
  writes[0].result.reject(new Error('offline')); await settle()
  assert.equal(editing.getSnapshot().runIssues[0].id, 'other')
  assert.match(editing.getSnapshot().saveError!, /a: offline/)
  assert.equal(editing.getSnapshot().hasUnsaved, true)
})

it('retires saved overlays so fresh server state is authoritative after recovery', async () => {
  const { editing, reads, writes } = setup(); await settle()
  editing.resolution('a', 'accepted')
  writes[0].result.resolve({ ...issue(), resolution: 'accepted' }); await settle()
  reads.at(-2)!.result.resolve(page(issue())) // Restarted stub lost its saved resolution.
  reads.at(-1)!.result.resolve(page(issue())); await settle()
  assert.equal(editing.getSnapshot().runIssues[0].resolution, 'unreviewed')
  assert.equal(editing.getSnapshot().filteredIssues[0].resolution, 'unreviewed')
})

const many = (count: number, runId = 'one'): MigrationIssue[] =>
  Array.from({ length: count }, (_, index) => issue(`iss-${String(index).padStart(3, '0')}`, runId))

function slicePage(items: MigrationIssue[], query?: IssueQuery): IssuePage {
  const limit = query?.limit ?? 100
  const offset = query?.offset ?? 0
  const matched = items.filter((item) => {
    if (query?.phase && item.phase !== query.phase) return false
    if (query?.resolution && item.resolution !== query.resolution) return false
    return true
  })
  return { items: matched.slice(offset, offset + limit), total: matched.length, limit, offset }
}

it('keeps summary counts, filters, and edits correct past a 200-item page', async () => {
  const items = many(201)
  items[200] = {
    id: 'iss-200',
    runId: 'one',
    phase: 'loading',
    recordKey: 'iss-200',
    checkId: 'check',
    checkName: 'Check',
    explanation: 'Synthetic',
    severity: 'high',
    resolution: 'unreviewed',
    note: '',
    field: 'name',
    databaseConstraint: 'UNIQUE (patient_ref)',
    attemptedValue: 'iss-200',
  }
  const editing = createIssueEditing({
    listIssues(run, query) {
      return Promise.resolve(slicePage(items.filter((item) => item.runId === run), query))
    },
    updateIssue(id, patch) {
      const index = items.findIndex((item) => item.id === id)
      items[index] = { ...items[index], ...patch }
      return Promise.resolve(items[index])
    },
  })
  editing.setRun('one')
  await settle()
  assert.equal(editing.getSnapshot().runIssues.length, 201)
  assert.equal(editing.getSnapshot().runIssues.filter((item) => item.phase === 'loading').length, 1)
  assert.equal(editing.getSnapshot().runIssues[200]?.id, 'iss-200')
  editing.setFilters({ ...filters, phase: 'loading' })
  await settle()
  assert.deepEqual(editing.getSnapshot().filteredIssues.map((item) => item.id), ['iss-200'])
  editing.resolution('iss-200', 'accepted')
  await settle()
  assert.equal(editing.getSnapshot().runIssues[200]?.resolution, 'accepted')
  assert.equal(editing.getSnapshot().filteredIssues[0]?.resolution, 'accepted')
  assert.equal(editing.getSnapshot().saveError, null)
})

it('does not present a partial issue page when a later page fails', async () => {
  const items = many(201)
  const editing = createIssueEditing({
    listIssues(_run, query) {
      if ((query?.offset ?? 0) > 0) return Promise.reject(new Error('page failed'))
      return Promise.resolve(slicePage(items, query))
    },
    updateIssue(id, patch) { return Promise.resolve({ ...issue(id), ...patch }) },
  })
  editing.setRun('one')
  await settle()
  assert.equal(editing.getSnapshot().runIssues.length, 0)
  assert.match(editing.getSnapshot().summaryError ?? '', /page failed/)
  assert.equal(editing.getSnapshot().summaryLoading, false)
  editing.setFilters(filters)
  await settle()
  assert.deepEqual(editing.getSnapshot().filteredIssues, [])
  assert.match(editing.getSnapshot().filterError ?? '', /page failed/)
})

it('drops a stale later page after navigation and keeps the new run complete', async () => {
  const first = many(201)
  const reads: { run: string; query?: IssueQuery; result: ReturnType<typeof deferred<IssuePage>> }[] = []
  const editing = createIssueEditing({
    listIssues(run, query) {
      const result = deferred<IssuePage>()
      reads.push({ run, query, result })
      return result.promise
    },
    updateIssue(id, patch) { return Promise.resolve({ ...issue(id), ...patch }) },
  })
  editing.setRun('one')
  reads[0].result.resolve(slicePage(first, reads[0].query))
  await settle()
  assert.equal(reads.length, 2)
  assert.equal(editing.getSnapshot().runIssues.length, 0)
  editing.setRun('two')
  reads[1].result.resolve(slicePage(first, reads[1].query))
  await settle()
  assert.equal(editing.getSnapshot().runIssues.length, 0)
  const next = reads.at(-1)!
  next.result.resolve(slicePage([issue('new', 'two')], next.query))
  await settle()
  assert.deepEqual(editing.getSnapshot().runIssues.map((item) => item.id), ['new'])
  assert.equal(editing.getSnapshot().summaryError, null)
})

it('keeps a failed edit for an issue that is only present on a later page', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const items = many(201)
  const writes: { result: ReturnType<typeof deferred<MigrationIssue>> }[] = []
  const editing = createIssueEditing({
    listIssues(run, query) {
      return Promise.resolve(slicePage(items.filter((item) => item.runId === run), query))
    },
    updateIssue(id, patch) {
      const result = deferred<MigrationIssue>()
      writes.push({ result })
      return result.promise.then(() => ({ ...issue(id), ...patch }))
    },
  })
  editing.setRun('one')
  await settle()
  editing.note('iss-200', 'keep me')
  t.mock.timers.tick(400)
  assert.equal(writes.length, 1)
  writes[0].result.reject(new Error('offline'))
  await settle()
  assert.equal(editing.getSnapshot().runIssues[200]?.note, 'keep me')
  editing.setRun('two')
  editing.setRun('one')
  await settle()
  assert.equal(editing.getSnapshot().runIssues.length, 201)
  assert.equal(editing.getSnapshot().runIssues[200]?.note, 'keep me')
  assert.match(editing.getSnapshot().saveError ?? '', /offline/)
})

it('reloads the issue list and keeps an unsaved note', async () => {
  const { editing, reads } = setup()
  await settle()
  editing.note('a', 'keep me')
  const before = reads.length
  editing.reload()
  assert.equal(reads.length, before + 2)
  const added = issue('c')
  reads[before].result.resolve(page(issue(), issue('b'), added))
  reads[before + 1].result.resolve(page(issue(), issue('b'), added))
  await settle()
  assert.deepEqual(editing.getSnapshot().runIssues.map((item) => item.id), ['a', 'b', 'c'])
  assert.equal(editing.getSnapshot().runIssues[0]?.note, 'keep me')
})
