/** Open modal dialogs. The issue drawer uses role="dialog" and aria-modal. */
export const ACTIVE_DIALOG_SELECTOR =
  '[role="dialog"][aria-modal="true"], dialog[open], [aria-modal="true"]'

export function hasActiveDialog(root: { querySelector(selector: string): unknown }): boolean {
  return root.querySelector(ACTIVE_DIALOG_SELECTOR) != null
}

/**
 * Escape closes the mobile menu only when that menu is the top layer.
 * An open dialog, including the issue drawer, keeps the key and its focus.
 */
export function escapeDismissesMobileMenu(menuOpen: boolean, dialogOpen: boolean): boolean {
  return menuOpen && !dialogOpen
}
