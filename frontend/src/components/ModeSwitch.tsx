import { useLayoutEffect, useRef, type KeyboardEvent } from 'react'
import { GuidedModeIcon, ProfessionalModeIcon } from '../presentation/icons'
import {
  PRESENTATION_MODES,
  adjacentPresentationMode,
  type PresentationMode,
} from '../presentation/mode'

interface ModeSwitchProps {
  mode: PresentationMode
  onChange: (mode: PresentationMode) => void
}

function ModeSwitch({ mode, onChange }: ModeSwitchProps) {
  const groupRef = useRef<HTMLDivElement>(null)
  const moveFocus = useRef(false)

  useLayoutEffect(() => {
    if (!moveFocus.current) {
      return
    }
    moveFocus.current = false
    groupRef.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus()
  }, [mode])

  function select(next: PresentationMode, fromKeyboard: boolean) {
    if (fromKeyboard) {
      moveFocus.current = true
    }
    onChange(next)
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      event.preventDefault()
      select(adjacentPresentationMode(mode, 1), true)
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      event.preventDefault()
      select(adjacentPresentationMode(mode, -1), true)
    }
  }

  return (
    <div
      ref={groupRef}
      className="mode-switch"
      role="radiogroup"
      aria-label="Presentation mode"
      onKeyDown={onKeyDown}
    >
      {PRESENTATION_MODES.map((item) => {
        const selected = item === mode
        return (
          <button
            key={item}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => select(item, false)}
          >
            {item === 'guided' ? <GuidedModeIcon /> : <ProfessionalModeIcon />}
            {item === 'guided' ? 'Guided' : 'Professional'}
          </button>
        )
      })}
    </div>
  )
}

export default ModeSwitch
