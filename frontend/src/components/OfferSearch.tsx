import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { errorMessage, type Offer, offerLabel, searchOffers } from "../api";

const DEBOUNCE_MS = 300;

interface OfferSearchProps {
  /** id of the input, for an external `<label htmlFor>`. */
  id?: string;
  /** Accessible name when there is no external label. */
  label?: string;
  invalid?: boolean;
  describedBy?: string;
  /** Called with the selected offer id, or null when the text is edited after a selection. */
  onChange: (offerId: number | null) => void;
}

/** Autocomplete over GET /api/offers: an ARIA combobox with a listbox popup. */
export function OfferSearch({ id, label, invalid, describedBy, onChange }: OfferSearchProps) {
  const listboxId = useId();
  const [text, setText] = useState("");
  const [results, setResults] = useState<Offer[]>([]);
  const [resultsFor, setResultsFor] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const lastRequest = useRef(0);
  const hasSelection = useRef(false);

  useEffect(() => () => clearTimeout(timer.current), []);

  function search(query: string) {
    const requestNo = ++lastRequest.current;
    searchOffers(query).then(
      (offers) => {
        if (requestNo !== lastRequest.current) return;
        setResults(offers);
        setResultsFor(query);
        setActive(-1);
        setError(null);
      },
      (err: unknown) => {
        if (requestNo !== lastRequest.current) return;
        setResults([]);
        setResultsFor(null);
        setError(`Offer search failed: ${errorMessage(err)}`);
      },
    );
  }

  function handleInput(value: string) {
    setText(value);
    setOpen(true);
    if (hasSelection.current) {
      hasSelection.current = false;
      onChange(null);
    }
    clearTimeout(timer.current);
    timer.current = setTimeout(() => search(value.trim()), DEBOUNCE_MS);
  }

  function select(offer: Offer) {
    clearTimeout(timer.current);
    setText(offerLabel(offer));
    setOpen(false);
    setActive(-1);
    hasSelection.current = true;
    onChange(offer.id);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        if (!open) {
          setOpen(true);
          if (resultsFor === null) search(text.trim());
        } else {
          setActive((index) => Math.min(index + 1, results.length - 1));
        }
        break;
      case "ArrowUp":
        event.preventDefault();
        setActive((index) => Math.max(index - 1, 0));
        break;
      case "Enter":
        if (open) {
          event.preventDefault();
          const offer = results[active];
          if (offer) select(offer);
        }
        break;
      case "Escape":
        if (open) {
          event.preventDefault();
          setOpen(false);
          setActive(-1);
        }
        break;
    }
  }

  const showList = open && results.length > 0;
  const showEmpty = open && error === null && resultsFor === text.trim() && results.length === 0;
  const optionId = (index: number) => `${listboxId}-option-${index}`;
  const activeId = showList && active >= 0 ? optionId(active) : undefined;

  // The list scrolls (max-height in styles.css): keep the keyboard highlight visible.
  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView({ block: "nearest" });
  }, [activeId]);

  return (
    <div className="combo">
      <input
        id={id}
        type="text"
        role="combobox"
        aria-label={label}
        aria-expanded={showList}
        aria-controls={listboxId}
        aria-autocomplete="list"
        aria-activedescendant={activeId}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        autoComplete="off"
        placeholder="Search offers by name or ID"
        value={text}
        onChange={(event) => handleInput(event.target.value)}
        onKeyDown={handleKeyDown}
        onBlur={() => setOpen(false)}
      />
      {showList && (
        <div id={listboxId} role="listbox" className="combo-list">
          {results.map((offer, index) => (
            // Options stay out of the tab order: the input drives them via aria-activedescendant.
            // Selecting on mousedown keeps the focus in the input.
            <div
              key={offer.id}
              id={optionId(index)}
              role="option"
              tabIndex={-1}
              aria-selected={index === active}
              onMouseDown={(event) => {
                event.preventDefault();
                select(offer);
              }}
            >
              {offerLabel(offer)}
            </div>
          ))}
        </div>
      )}
      {showEmpty && <div className="combo-empty">No offers found</div>}
      {error !== null && (
        <div className="combo-error" role="alert">
          {error}
        </div>
      )}
    </div>
  );
}
