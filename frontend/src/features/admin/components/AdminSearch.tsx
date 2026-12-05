import { Input } from 'antd'
import { useEffect, useState } from 'react'

type AdminSearchProps = {
  value: string
  placeholder: string
  onSearch: (value: string) => void
  onClear?: () => void
  ariaLabel?: string
}

/** Shared search control for admin list pages. Search is applied on button or Enter. */
export function AdminSearch({ value, placeholder, onSearch, onClear, ariaLabel = '\u641c\u7d22' }: AdminSearchProps) {
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])
  return <div className="admin-search-control">
    <Input.Search
      aria-label={ariaLabel}
      allowClear
      enterButton={'\u641c\u7d22'}
      value={draft}
      placeholder={placeholder}
      onChange={event => {
        const next = event.target.value
        setDraft(next)
        if (!next) { onClear?.(); onSearch('') }
      }}
      onSearch={value => onSearch(value.trim())}
      className="admin-search-input"
    />
  </div>
}
