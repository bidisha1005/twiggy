import React from 'react';
import { ArrowRight, Loader2 } from 'lucide-react';
import { PERSONAS, type PersonaDef } from '../lib/constants';
import type { PersonaId } from '../lib/types';

interface PersonaPickerProps {
  onSelect: (persona: PersonaDef) => void;
  pendingPersona?: PersonaId | null;
  disabled?: boolean;
}

export const PersonaPicker: React.FC<PersonaPickerProps> = ({
  onSelect,
  pendingPersona = null,
  disabled = false,
}) => {
  return (
    <section aria-labelledby="persona-heading" className="w-full">
      <div className="mb-3 flex items-baseline justify-between gap-2">
        <h2 id="persona-heading" className="text-sm font-semibold uppercase tracking-wide text-ink-muted">
          One-click demo personas
        </h2>
        <span className="text-xs text-ink-subtle">Fresh isolated session each click</span>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {PERSONAS.map((persona) => {
          const isLoading = pendingPersona === persona.id;
          return (
            <button
              key={persona.id}
              type="button"
              disabled={disabled || isLoading}
              onClick={() => onSelect(persona)}
              data-testid={`persona-${persona.id}`}
              className="group flex flex-col justify-between rounded-2xl border border-line bg-surface p-4 text-left shadow-card transition hover:border-brand-500 hover:shadow-elevated disabled:cursor-not-allowed disabled:opacity-60"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <span
                      aria-hidden="true"
                      className={`inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-sm font-bold ${persona.accent}`}
                    >
                      {persona.initials}
                    </span>
                    <span className="text-base font-semibold text-ink">{persona.name}</span>
                  </div>
                  {isLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin text-brand-600" aria-hidden="true" />
                  ) : (
                    <ArrowRight
                      className="h-4 w-4 text-ink-subtle transition-transform group-hover:translate-x-0.5 group-hover:text-brand-600"
                      aria-hidden="true"
                    />
                  )}
                </div>
                <p className="mt-2.5 text-xs font-medium text-ink-muted">{persona.summary}</p>
              </div>
              <p className="mt-3 rounded-lg bg-canvas px-2.5 py-1.5 text-xs text-ink-muted">
                Tries: <span className="font-medium text-ink">“{persona.starter}”</span>
              </p>
            </button>
          );
        })}
      </div>
    </section>
  );
};
