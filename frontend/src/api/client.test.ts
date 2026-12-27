import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import { ApiError, createConfiguration, createRun, issueExportPath, listIssues, listRuns, updateIssue } from './client.ts'
import { IncompletePagesError } from './pages.ts'

const runPayload = {
  id: 'run-1043',
  name: 'Cutover rehearsal 3',
  status: 'migrated',
  created_at: '2026-09-04T14:12:00Z',
  source_file_name: 'legacy-patients-rehearsal-3.csv',
  profile_id: 'profile-patient-v1',
  profile_version: 'v1',
  engine_version: '0.1.0',
  metrics: {
    records_read: 420,
    readiness_rejected: 3,
    transformation_rejected: 2,
    blocked_at_load: 1,
    loaded: 414,
  },
  verification_status: 'issues-found',
  verification: null,
  verification_attempts: [],
  verification_available: true,
  verification_mode: 'demonstration',
  external_comparison: {
    latest_attempt: null,
    last_completed: null,
    attempts: [],
  },
}

const issuePayload = {
  id: 'iss-006',
  run_id: 'run-1043',
  phase: 'loading',
  record_key: 'PAT-1021',
  check_id: 'LOD-UK-01',
  check_name: 'Target unique constraint refused the record',
  explanation: 'The database refused a valid record.',
  severity: 'high',
  resolution: 'unreviewed',
  note: '',
  field: 'patient_ref',
  database_constraint: 'UNIQUE (patient_ref)',
  attempted_value: 'PAT-1021',
}

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

describe('API client', () => {
  it('sends issue filters as query parameters and maps the page', async () => {
    const seen: string[] = []
    globalThis.fetch = async (input) => {
      seen.push(String(input))
      return jsonResponse({
        items: [issuePayload],
        total: 1,
        limit: 100,
        offset: 0,
      })
    }

    const page = await listIssues('run-1043', {
      phase: 'loading',
      severity: 'high',
      search: ' PAT-1021 ',
    })

    assert.equal(
      seen[0],
      '/api/runs/run-1043/issues?phase=loading&severity=high&search=PAT-1021',
    )
    assert.equal(page.total, 1)
    assert.equal(page.items[0]?.phase, 'loading')
    if (page.items[0]?.phase === 'loading') {
      assert.equal(page.items[0].databaseConstraint, 'UNIQUE (patient_ref)')
    }
  })

  it('posts a CSV as multipart form data', async () => {
    let body: FormData | undefined
    globalThis.fetch = async (_input, init) => {
      body = init?.body instanceof FormData ? init.body : undefined
      return jsonResponse({ ...runPayload, status: 'ready-to-migrate', id: 'run-1044' })
    }

    const file = new File(['patient_ref\nPAT-1\n'], 'legacy-patients.csv', {
      type: 'text/csv',
    })
    const run = await createRun({
      name: 'Cutover rehearsal 4',
      profileId: 'profile-patient-v1',
      file,
    })

    assert.equal(run.id, 'run-1044')
    assert.equal(run.status, 'ready-to-migrate')
    assert.ok(body)
    assert.equal(body?.get('name'), 'Cutover rehearsal 4')
    assert.equal(body?.get('profile_id'), 'profile-patient-v1')
    assert.equal(body?.get('source') instanceof File, true)
  })

  it('patches a resolution and surfaces string and list errors', async () => {
    globalThis.fetch = async (_input, init) => {
      assert.equal(init?.method, 'PATCH')
      assert.equal(init?.body, JSON.stringify({ resolution: 'accepted', note: 'Signed off.' }))
      return jsonResponse({ ...issuePayload, resolution: 'accepted', note: 'Signed off.' })
    }

    const issue = await updateIssue('iss-006', {
      resolution: 'accepted',
      note: 'Signed off.',
    })
    assert.equal(issue.resolution, 'accepted')
    assert.equal(issue.note, 'Signed off.')

    globalThis.fetch = async () =>
      jsonResponse({ detail: "Run 'missing' was not found." }, 404)
    await assert.rejects(listIssues('missing'), (error: unknown) => {
      assert.ok(error instanceof ApiError)
      assert.equal(error.status, 404)
      assert.match(error.message, /not found/)
      return true
    })

    globalThis.fetch = async () =>
      jsonResponse({ detail: [{ msg: 'Field required' }] }, 422)
    await assert.rejects(updateIssue('iss-006', {}), (error: unknown) => {
      assert.ok(error instanceof ApiError)
      assert.equal(error.status, 422)
      assert.equal(error.message, 'Field required')
      return true
    })
  })

  it('sends an issue page request with limit and offset', async () => {
    const seen: string[] = []
    globalThis.fetch = async (input) => {
      seen.push(String(input))
      return jsonResponse({
        items: [issuePayload],
        total: 201,
        limit: 200,
        offset: 200,
      })
    }

    const page = await listIssues('run-1043', { limit: 200, offset: 200 })
    assert.equal(seen[0], '/api/runs/run-1043/issues?limit=200&offset=200')
    assert.equal(page.total, 201)
    assert.equal(page.offset, 200)
    assert.equal(page.items.length, 1)
  })

  it('reads every run when the synthetic history is larger than one page', async () => {
    const seen: string[] = []
    globalThis.fetch = async (input) => {
      const url = new URL(String(input), 'http://localhost')
      seen.push(`${url.pathname}${url.search}`)
      const limit = Number(url.searchParams.get('limit'))
      const offset = Number(url.searchParams.get('offset'))
      return jsonResponse({
        items: Array.from({ length: Math.min(limit, 201 - offset) }, (_, index) => ({
          ...runPayload,
          id: `run-${offset + index}`,
          name: `Run ${offset + index}`,
        })),
        total: 201,
        limit,
        offset,
      })
    }

    const runs = await listRuns()
    assert.deepEqual(seen, ['/api/runs?limit=200&offset=0', '/api/runs?limit=200&offset=200'])
    assert.equal(runs.length, 201)
    assert.equal(runs[0]?.id, 'run-0')
    assert.equal(runs[200]?.id, 'run-200')
  })

  it('does not treat a partial run page as the full history', async () => {
    let calls = 0
    globalThis.fetch = async () => {
      calls += 1
      if (calls === 1) {
        return jsonResponse({
          items: Array.from({ length: 200 }, (_, index) => ({
            ...runPayload,
            id: `run-${index}`,
          })),
          total: 201,
          limit: 200,
          offset: 0,
        })
      }
      return new Response('', { status: 503 })
    }

    await assert.rejects(listRuns(), (error: unknown) => {
      assert.ok(error instanceof ApiError)
      assert.equal(error.status, 503)
      assert.equal(error.message, 'The API could not be reached.')
      return true
    })
    assert.equal(calls, 2)
  })

  it('rejects a short run page instead of stopping early', async () => {
    globalThis.fetch = async (input) => {
      const offset = Number(new URL(String(input), 'http://localhost').searchParams.get('offset'))
      const count = offset === 0 ? 200 : 1
      return jsonResponse({
        items: Array.from({ length: count }, (_, index) => ({
          ...runPayload,
          id: `run-${offset + index}`,
        })),
        total: 250,
        limit: 200,
        offset,
      })
    }

    await assert.rejects(listRuns(), (error: unknown) => {
      assert.ok(error instanceof IncompletePagesError)
      assert.equal(error.message, 'The list could not be loaded completely.')
      return true
    })
  })

  it('builds an export path from the active filters and ignores paging', () => {
    assert.equal(
      issueExportPath('run-1043', {
        phase: 'verification',
        resolution: 'accepted',
        search: ' PAT-1 ',
        limit: 100,
        offset: 200,
      }),
      '/api/runs/run-1043/export?phase=verification&resolution=accepted&search=PAT-1',
    )
    assert.equal(issueExportPath('run/1'), '/api/runs/run%2F1/export')
  })

  it('treats a gateway failure as an unreachable API', async () => {
    globalThis.fetch = async () => new Response('', { status: 502 })

    await assert.rejects(listIssues('run-1043'), (error: unknown) => {
      assert.ok(error instanceof ApiError)
      assert.equal(error.status, 502)
      assert.equal(error.message, 'The API could not be reached.')
      return true
    })
  })

  it('saves a configuration and confirms that revision on a later run', async () => {
    const seen: { path: string; body: BodyInit | null | undefined }[] = []
    const configuration = {
      id: 'cfg-1001',
      created_at: '2026-12-09T05:00:00Z',
      revisions: [{
        id: 'rev-1001',
        configuration_id: 'cfg-1001',
        revision_number: 1,
        name: 'Clinic roster',
        created_at: '2026-12-09T05:00:00Z',
        content_hash: 'a'.repeat(64),
        profile_id: 'profile-patient-v1',
        profile_version: 'v1',
        source_headers: ['MRN'],
        original_headers: ['MRN'],
        column_mapping: {
          profile_id: 'profile-patient-v1',
          profile_version: 'v1',
          ignored_columns: [],
          fields: [{
            destination_field: 'patient_ref',
            source_column: 'MRN',
            absent: false,
            date_format: null,
            codes_reviewed: false,
            code_values: [],
          }],
        },
        parent_revision_id: null,
        copied_from_revision_id: null,
        difference_from_previous: {
          previous_revision_id: null,
          name_changed: false,
          content_changed: false,
          headers_added: [],
          headers_removed: [],
          header_order_changed: false,
          original_headers_changed: false,
          ignored_added: [],
          ignored_removed: [],
          field_changes: [],
        },
      }],
    }
    globalThis.fetch = async (input, init) => {
      seen.push({ path: String(input), body: init?.body })
      if (String(input) === '/api/configurations') {
        return jsonResponse(configuration, 201)
      }
      return jsonResponse({
        ...runPayload,
        id: 'run-1044',
        status: 'ready-to-migrate',
        configuration_id: 'cfg-1001',
        configuration_revision_id: 'rev-1001',
        configuration_revision_number: 1,
        configuration_content_hash: 'a'.repeat(64),
      })
    }
    const columnMapping = {
      profileId: 'profile-patient-v1',
      profileVersion: 'v1',
      ignoredColumns: [] as string[],
      fields: [{
        destinationField: 'patient_ref',
        sourceColumn: 'MRN',
        absent: false,
        dateFormat: null,
        codesReviewed: false,
        codeValues: [],
      }],
    }
    const saved = await createConfiguration({
      name: 'Clinic roster',
      sourceHeaders: ['MRN'],
      originalHeaders: [' MRN'],
      columnMapping,
    })
    assert.equal(saved.revisions[0]?.contentHash, 'a'.repeat(64))
    const savedBody = JSON.parse(String(seen[0]?.body))
    assert.equal(savedBody.original_headers[0], ' MRN')
    assert.equal(savedBody.column_mapping.fields[0].source_column, 'MRN')

    const file = new File(['MRN\nCL-1\n'], 'follow-up.csv', { type: 'text/csv' })
    const run = await createRun({
      name: 'Follow-up',
      profileId: 'profile-patient-v1',
      file,
      columnMapping,
      configurationRevisionId: 'rev-1001',
      configurationConfirmed: true,
    })
    assert.equal(run.configurationRevisionId, 'rev-1001')
    const form = seen[1]?.body
    assert.ok(form instanceof FormData)
    assert.equal(form.get('configuration_revision_id'), 'rev-1001')
    assert.equal(form.get('configuration_confirmed'), 'true')
  })

  it('reports a network failure separately from an HTTP error', async () => {
    globalThis.fetch = async () => {
      throw new Error('connect ECONNREFUSED')
    }

    await assert.rejects(listIssues('run-1043'), (error: unknown) => {
      assert.ok(error instanceof ApiError)
      assert.equal(error.status, 0)
      assert.equal(error.message, 'The API could not be reached.')
      return true
    })
  })
})

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}
