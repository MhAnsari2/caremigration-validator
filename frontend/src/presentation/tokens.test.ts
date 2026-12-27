import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { describe, it } from 'node:test'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const tokensCss = readFileSync(join(here, 'tokens.css'), 'utf8')
const indexCss = readFileSync(join(here, '../index.css'), 'utf8')

function withoutComments(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//g, '')
}

function blocks(css: string): Array<{ selector: string; body: string }> {
  const source = withoutComments(css)
  const found: Array<{ selector: string; body: string }> = []
  const rule = /([^{}]+)\{([^{}]*)\}/g
  for (const match of source.matchAll(rule)) {
    found.push({ selector: match[1].trim(), body: match[2] })
  }
  return found
}

const MODE_ALIASES = [
  '--surface-sunken: var(--canvas)',
  '--text: var(--ink)',
  '--text-muted: var(--ink-muted)',
  '--accent: var(--primary)',
  '--accent-hover: var(--primary-hover)',
]

describe('presentation token aliases', () => {
  it('redeclares legacy aliases on the selected mode', () => {
    const aliasRule = blocks(tokensCss).find((rule) =>
      rule.selector.includes("[data-mode='guided']")
      && rule.selector.includes("[data-mode='professional']"),
    )
    assert.ok(aliasRule, 'mode alias rule missing')
    const body = aliasRule.body.replace(/\s+/g, ' ')
    for (const declaration of MODE_ALIASES) {
      assert.ok(body.includes(declaration), declaration)
    }
  })

  it('keeps the approved mode canvases and does not retint them', () => {
    const rules = blocks(tokensCss)
    const guided = rules.find((rule) => rule.selector === "[data-mode='guided']")
    const professional = rules.find((rule) => rule.selector === "[data-mode='professional']")
    assert.ok(guided)
    assert.ok(professional)
    assert.match(guided.body, /--canvas:\s*#f8f7f4/)
    assert.match(guided.body, /--ink:\s*#16343b/)
    assert.match(professional.body, /--canvas:\s*#f4f6f8/)
    assert.match(professional.body, /--ink:\s*#182b3d/)
    assert.match(professional.body, /--ink-muted:\s*#405565/)
  })

  it('keeps Guided fallbacks on :root for the moment before a mode is set', () => {
    const root = blocks(indexCss).find((rule) => rule.selector === ':root')
    assert.ok(root)
    const body = root.body.replace(/\s+/g, ' ')
    for (const declaration of MODE_ALIASES) {
      assert.ok(body.includes(declaration), declaration)
    }
    assert.match(root.body, /--canvas:\s*#f8f7f4/)
  })
})
