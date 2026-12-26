import React, { useState } from 'react';
import { Plus } from 'lucide-react';
import { ALLERGENS } from '../lib/constants';

interface AllergenPickerProps {
  allergens: string[];
  onChange: (next: string[]) => void;
  idPrefix: string;
  compact?: boolean;
}

const CANONICAL_SET = new Set<string>(ALLERGENS.map((a) => a.value));
const CUSTOM_ALLERGEN_PATTERN = /^[a-z0-9][a-z0-9 _-]{0,39}$/i;
const MAX_ALLERGENS = 20;

export const AllergenPicker: React.FC<AllergenPickerProps> = ({
  allergens,
  onChange,
  idPrefix,
  compact = false,
}) => {
  const [customInput, setCustomInput] = useState('');
  const [inputError, setInputError] = useState<string | null>(null);

  const customAllergens = allergens.filter((a) => !CANONICAL_SET.has(a));
  const pillPadding = compact ? 'px-3 py-1.5 text-xs font-medium' : 'px-3.5 py-1.5 text-xs font-semibold';

  const toggleAllergen = (value: string) => {
    setInputError(null);
    const next = allergens.includes(value)
      ? allergens.filter((a) => a !== value)
      : [...allergens, value].sort();
    onChange(next);
  };

  const handleAddCustom = () => {
    const cleaned = customInput.replace(/\s+/g, ' ').trim().toLowerCase();
    if (!cleaned || cleaned === 'none') {
      setInputError('Enter an allergy name to add.');
      return;
    }
    if (!CUSTOM_ALLERGEN_PATTERN.test(cleaned)) {
      setInputError('Use 1–40 letters, numbers, spaces, hyphens, or underscores.');
      return;
    }
    if (allergens.includes(cleaned)) {
      setCustomInput('');
      setInputError(null);
      return;
    }
    if (allergens.length >= MAX_ALLERGENS) {
      setInputError(`You can list at most ${MAX_ALLERGENS} allergens.`);
      return;
    }
    setInputError(null);
    setCustomInput('');
    onChange([...allergens, cleaned].sort());
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      handleAddCustom();
    }
  };

  return (
    <fieldset>
      <legend className="text-sm font-medium text-ink">Allergens to exclude</legend>
      <div className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          aria-pressed={allergens.length === 0}
          onClick={() => {
            setInputError(null);
            onChange([]);
          }}
          className={`rounded-full border transition ${pillPadding} ${
            allergens.length === 0
              ? 'border-ink bg-ink text-white'
              : 'border-line bg-surface text-ink-muted hover:border-ink-subtle'
          }`}
        >
          None
        </button>
        {ALLERGENS.map((item) => {
          const active = allergens.includes(item.value);
          return (
            <button
              key={item.value}
              type="button"
              aria-pressed={active}
              onClick={() => toggleAllergen(item.value)}
              className={`rounded-full border transition ${pillPadding} ${
                active
                  ? 'border-red-600 bg-red-50 text-red-900'
                  : 'border-line bg-surface text-ink-muted hover:border-ink-subtle'
              }`}
            >
              {active ? '✕ ' : ''}
              {item.label}
            </button>
          );
        })}
        {customAllergens.map((item) => (
          <button
            key={item}
            type="button"
            aria-label={`Remove custom allergy ${item}`}
            aria-pressed={true}
            onClick={() => toggleAllergen(item)}
            className={`rounded-full border border-amber-600 bg-amber-50 text-amber-950 transition ${pillPadding}`}
          >
            ✕ {item}
          </button>
        ))}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <label htmlFor={`${idPrefix}-custom-allergen`} className="sr-only">
          Add another allergy not listed
        </label>
        <input
          id={`${idPrefix}-custom-allergen`}
          type="text"
          value={customInput}
          onChange={(e) => {
            setCustomInput(e.target.value);
            if (inputError) setInputError(null);
          }}
          onKeyDown={handleKeyDown}
          maxLength={40}
          placeholder="Other allergy (e.g. sesame, mustard, mushroom)"
          className="min-w-[200px] flex-1 rounded-xl border border-line bg-surface px-3 py-2 text-xs text-ink placeholder:text-ink-subtle"
        />
        <button
          type="button"
          onClick={handleAddCustom}
          className="inline-flex items-center gap-1 rounded-xl border border-line bg-canvas px-3 py-2 text-xs font-semibold text-ink transition hover:border-brand-500 hover:bg-surface"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          Add
        </button>
      </div>

      {inputError && (
        <p role="alert" className="mt-1.5 text-xs text-red-700">
          {inputError}
        </p>
      )}

      {customAllergens.length > 0 && (
        <p className="mt-1.5 text-[11px] leading-relaxed text-amber-900">
          Note: The catalogue only tags the 7 standard allergens. Custom allergies are matched by
          dish name where listed — always verify with the restaurant before ordering.
        </p>
      )}
    </fieldset>
  );
};
