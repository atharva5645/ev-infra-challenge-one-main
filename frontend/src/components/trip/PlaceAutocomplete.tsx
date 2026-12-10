import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { LocateFixed, MapPin, X } from 'lucide-react'
import { geocodePlaces } from '../../services/chargerApi'
import type { GeocodeCandidate } from '../../types/trip'

export type SelectedPlace = {
  name: string
  lat: number
  lon: number
}

type PlaceAutocompleteProps = {
  label: string
  placeholder: string
  value: SelectedPlace | null
  inputText: string
  onInputTextChange: (text: string) => void
  onSelect: (place: SelectedPlace | null) => void
  error?: string
  allowCurrentLocation?: boolean
}

export default function PlaceAutocomplete({
  label,
  placeholder,
  value,
  inputText,
  onInputTextChange,
  onSelect,
  error,
  allowCurrentLocation = false,
}: PlaceAutocompleteProps) {
  const inputId = useId()
  const listboxId = useId()
  const wrapperRef = useRef<HTMLDivElement>(null)
  const [suggestions, setSuggestions] = useState<GeocodeCandidate[]>([])
  const [open, setOpen] = useState(false)
  const [searching, setSearching] = useState(false)
  const [notFound, setNotFound] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [activeIndex, setActiveIndex] = useState(-1)
  const [locating, setLocating] = useState(false)

  useEffect(() => {
    const trimmed = inputText.trim()
    // Do not search if the text already matches a selected coordinate or is < 3 chars.
    if (value && trimmed === value.name.trim()) {
      setSuggestions([])
      setOpen(false)
      setNotFound(false)
      setSearchError('')
      return
    }
    if (trimmed.length < 3) {
      setSuggestions([])
      setOpen(false)
      setNotFound(false)
      setSearchError('')
      return
    }

    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setSearching(true)
      setNotFound(false)
      setSearchError('')
      geocodePlaces(trimmed, controller.signal)
        .then((items) => {
          if (controller.signal.aborted) return
          setSuggestions(items)
          setActiveIndex(items.length > 0 ? 0 : -1)
          setOpen(true)
          setNotFound(items.length === 0)
        })
        .catch((err: unknown) => {
          if (controller.signal.aborted) return
          setSuggestions([])
          setOpen(true)
          setSearchError(err instanceof Error ? err.message : 'Location search unavailable.')
        })
        .finally(() => {
          if (!controller.signal.aborted) setSearching(false)
        })
    }, 400)

    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [inputText, value])

  useEffect(() => {
    function handleOutsideClick(event: MouseEvent) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutsideClick)
    return () => document.removeEventListener('mousedown', handleOutsideClick)
  }, [])

  function pickCandidate(item: GeocodeCandidate) {
    const chosen: SelectedPlace = {
      name: item.short_name || item.display_name,
      lat: item.latitude,
      lon: item.longitude,
    }
    onSelect(chosen)
    onInputTextChange(chosen.name)
    setOpen(false)
    setNotFound(false)
    setSearchError('')
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (!open || suggestions.length === 0) return
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActiveIndex((prev) => (prev + 1) % suggestions.length)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActiveIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1))
    } else if (event.key === 'Enter' && activeIndex >= 0 && suggestions[activeIndex]) {
      event.preventDefault()
      pickCandidate(suggestions[activeIndex])
    } else if (event.key === 'Escape') {
      setOpen(false)
    }
  }

  function useCurrentLocation() {
    if (!navigator.geolocation) {
      setSearchError('Geolocation is not supported by your browser.')
      return
    }
    setLocating(true)
    setSearchError('')
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(5))
        const lon = Number(pos.coords.longitude.toFixed(5))
        if (lat < 5 || lat > 39 || lon < 66 || lon > 99) {
          setSearchError('Detected GPS coordinates are outside India map bounds.')
          setLocating(false)
          return
        }
        const place: SelectedPlace = {
          name: `My Location (${lat.toFixed(3)}, ${lon.toFixed(3)})`,
          lat,
          lon,
        }
        onSelect(place)
        onInputTextChange(place.name)
        setOpen(false)
        setLocating(false)
      },
      () => {
        setSearchError('Could not access your GPS location. Please type a city or address.')
        setLocating(false)
      },
      { enableHighAccuracy: false, timeout: 7000 }
    )
  }

  return (
    <div className="trip-autocomplete" ref={wrapperRef}>
      <div className="trip-autocomplete-label-row">
        <label htmlFor={inputId}>{label}</label>
        {allowCurrentLocation && (
          <button
            type="button"
            className="trip-locate-btn"
            onClick={useCurrentLocation}
            disabled={locating}
            aria-label="Use my current location as origin"
          >
            <LocateFixed size={12} aria-hidden="true" />
            {locating ? 'Locating…' : 'Use my location'}
          </button>
        )}
      </div>

      <div className={`trip-autocomplete-input-wrap${error ? ' has-error' : ''}`}>
        <MapPin size={14} className="trip-input-icon" aria-hidden="true" />
        <input
          id={inputId}
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-activedescendant={open && activeIndex >= 0 ? `${listboxId}-opt-${activeIndex}` : undefined}
          placeholder={placeholder}
          value={inputText}
          autoComplete="off"
          onChange={(event) => {
            onInputTextChange(event.target.value)
            if (value) onSelect(null)
          }}
          onFocus={() => {
            if (suggestions.length > 0) setOpen(true)
          }}
          onKeyDown={handleKeyDown}
        />
        {inputText && (
          <button
            type="button"
            className="trip-clear-btn"
            aria-label={`Clear ${label}`}
            onClick={() => {
              onInputTextChange('')
              onSelect(null)
              setSuggestions([])
              setOpen(false)
              setNotFound(false)
              setSearchError('')
            }}
          >
            <X size={13} aria-hidden="true" />
          </button>
        )}
      </div>

      {searching && <small className="trip-field-hint">Searching locations in India…</small>}
      {error && <small className="trip-field-error" role="alert">{error}</small>}
      {!error && searchError && <small className="trip-field-error" role="alert">{searchError}</small>}
      {!error && !searchError && value && (
        <small className="trip-field-ok">
          Pinned {value.lat.toFixed(4)}, {value.lon.toFixed(4)}
        </small>
      )}
      {!error && !searchError && !value && inputText.trim().length >= 3 && !searching && !open && (
        <small className="trip-field-hint">Select a matching place from the dropdown.</small>
      )}

      {open && (
        <ul id={listboxId} role="listbox" className="trip-autocomplete-menu" aria-label={`${label} suggestions`}>
          {notFound && (
            <li className="trip-autocomplete-empty" role="option" aria-selected={false}>
              No Indian locations matched “{inputText.trim()}”. Try adding a city or state name.
            </li>
          )}
          {suggestions.map((item, index) => (
            <li
              key={item.place_id}
              id={`${listboxId}-opt-${index}`}
              role="option"
              aria-selected={index === activeIndex}
              className={index === activeIndex ? 'active' : ''}
              onMouseDown={(event) => {
                event.preventDefault()
                pickCandidate(item)
              }}
              onMouseEnter={() => setActiveIndex(index)}
            >
              <strong>{item.short_name}</strong>
              <span>{item.display_name}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
