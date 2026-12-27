import { Icon } from '../presentation/icons'

interface FileSelectFieldProps {
  id: string
  label: string
  hint: string
  fileName: string | null
  invalid?: boolean
  disabled?: boolean
  onSelect: (file: File | null) => void
}

function UploadIcon() {
  return (
    <Icon>
      <path d="M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6" />
    </Icon>
  )
}

function CheckIcon() {
  return (
    <Icon>
      <path d="m5 12 4 4L19 6" />
    </Icon>
  )
}

/**
 * Styled selection area driven by a real file input. The native input stays
 * focusable. This component does not read or parse the file.
 */
function FileSelectField({
  id,
  label,
  hint,
  fileName,
  invalid = false,
  disabled = false,
  onSelect,
}: FileSelectFieldProps) {
  const labelId = `${id}-label`
  const hintId = `${id}-hint`

  return (
    <div className="nm-file">
      <span className="nm-label" id={labelId}>
        {label}
      </span>
      <input
        id={id}
        type="file"
        accept=".csv,text/csv"
        className="visually-hidden"
        aria-labelledby={labelId}
        aria-describedby={hintId}
        aria-invalid={invalid || undefined}
        disabled={disabled}
        onChange={(event) => onSelect(event.target.files?.[0] ?? null)}
      />
      <label
        className={`upload-drop${fileName ? ' is-selected' : ''}`}
        htmlFor={id}
      >
        <span className="icon-tile tone-teal">
          <UploadIcon />
        </span>
        <span className="upload-drop__copy">
          <strong className={fileName ? 'mono' : undefined}>
            {fileName ?? 'No file chosen'}
          </strong>
          <p className="hint" id={hintId}>
            {hint}
          </p>
        </span>
        <span className={`file-ready${fileName ? '' : ' is-empty'}`}>
          {fileName ? (
            <>
              <CheckIcon /> Selected
            </>
          ) : (
            'Choose CSV'
          )}
        </span>
      </label>
    </div>
  )
}

export default FileSelectField
