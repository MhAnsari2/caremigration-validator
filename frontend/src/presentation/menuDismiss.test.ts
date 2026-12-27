import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  ACTIVE_DIALOG_SELECTOR,
  escapeDismissesMobileMenu,
  hasActiveDialog,
} from './menuDismiss.ts'

describe('mobile menu Escape', () => {
  it('closes the menu only when no dialog is open', () => {
    assert.equal(escapeDismissesMobileMenu(true, false), true)
    assert.equal(escapeDismissesMobileMenu(true, true), false)
    assert.equal(escapeDismissesMobileMenu(false, false), false)
    assert.equal(escapeDismissesMobileMenu(false, true), false)
  })

  it('treats the issue drawer and any other modal as an active dialog', () => {
    const seen: string[] = []
    const root = {
      querySelector(selector: string) {
        seen.push(selector)
        return selector === ACTIVE_DIALOG_SELECTOR ? { role: 'dialog' } : null
      },
    }
    assert.equal(hasActiveDialog(root), true)
    assert.deepEqual(seen, [ACTIVE_DIALOG_SELECTOR])
    assert.match(ACTIVE_DIALOG_SELECTOR, /role="dialog"/)
    assert.match(ACTIVE_DIALOG_SELECTOR, /aria-modal="true"/)
    assert.match(ACTIVE_DIALOG_SELECTOR, /dialog\[open\]/)
  })

  it('leaves Escape to the page when nothing modal is open', () => {
    const root = { querySelector: () => null }
    assert.equal(hasActiveDialog(root), false)
    assert.equal(escapeDismissesMobileMenu(true, hasActiveDialog(root)), true)
  })
})
