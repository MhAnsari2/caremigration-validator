import type { TargetFieldContract, TargetProfile } from '../types'
import { fieldGuide } from './mappingDraft.ts'

export interface ContractFieldLine {
  name: string
  title: string
  technicalName: string | null
  detail: string
}

export function contractFieldLines(
  profile: TargetProfile,
  mode: 'guided' | 'professional',
): ContractFieldLine[] {
  return profile.targetFields.map((field) => {
    const guide = fieldGuide(field.name)
    const guided = mode === 'guided'
    const title = guided ? guide.label : field.name
    return {
      name: field.name,
      title,
      technicalName: guided && guide.label !== field.name ? field.name : null,
      detail: contractDetail(field, field.name === profile.keyField, guided),
    }
  })
}

export function contractDetail(
  field: TargetFieldContract,
  businessKey: boolean,
  guided: boolean,
): string {
  const parts = [
    field.required ? (guided ? 'Required' : 'required') : (guided ? 'Optional' : 'optional'),
    guided ? plainType(field.typeName) : field.typeName,
  ]
  if (field.maxLength !== null) {
    parts.push(guided ? `maximum ${field.maxLength} characters` : `max ${field.maxLength}`)
  }
  if (field.allowedValues && field.allowedValues.length > 0) {
    parts.push(
      guided
        ? `allowed values ${field.allowedValues.join(', ')}`
        : `allowed ${field.allowedValues.join(', ')}`,
    )
  }
  if (businessKey) {
    parts.push(guided ? 'record ID' : 'business key')
  }
  return parts.join(' · ')
}

function plainType(typeName: string): string {
  if (typeName === 'date') {
    return 'date'
  }
  if (typeName === 'text') {
    return 'text'
  }
  return typeName
}
