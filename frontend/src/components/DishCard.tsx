import React, { useState } from 'react';
import { Clock, Flame, Plus, ShieldCheck, Star, Store } from 'lucide-react';
import { SPICE_LABELS, allergenLabel, dietLabel, formatRupees } from '../lib/constants';
import type { DishRecommendation } from '../lib/types';

interface DishCardProps {
  dish: DishRecommendation;
  onAdd: (dish: DishRecommendation) => void;
  disabled?: boolean;
  adding?: boolean;
}

function dietBadgeClasses(vegType: string): string {
  switch (vegType) {
    case 'veg':
      return 'border-emerald-300 bg-emerald-50 text-emerald-900';
    case 'egg':
      return 'border-amber-300 bg-amber-50 text-amber-900';
    default:
      return 'border-rose-300 bg-rose-50 text-rose-900';
  }
}

export const DishCard: React.FC<DishCardProps> = ({
  dish,
  onAdd,
  disabled = false,
  adding = false,
}) => {
  const closed = dish.is_open === false;
  const spice = Math.max(0, Math.min(5, Math.round(dish.spice_level)));
  const spiceText = SPICE_LABELS[spice] ?? `Level ${spice}`;
  const hasAllergens = dish.allergens && dish.allergens.length > 0;

  return (
    <article
      className="flex flex-col justify-between rounded-2xl border border-line bg-surface p-3.5 shadow-card transition hover:border-brand-100"
      data-testid={`dish-card-${dish.dish_id}`}
    >
      <div>
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-ink">{dish.dish_name}</h3>
            <p className="mt-0.5 flex items-center gap-1 truncate text-xs text-ink-muted">
              <Store className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="truncate">{dish.restaurant_name}</span>
              {closed && (
                <span className="ml-1 shrink-0 rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-semibold text-red-900">
                  Closed
                </span>
              )}
            </p>
          </div>
          <span className="shrink-0 text-sm font-bold tabular-nums text-ink">
            {formatRupees(dish.price)}
          </span>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[11px] font-medium">
          <span className={`inline-flex items-center rounded-md border px-1.5 py-0.5 ${dietBadgeClasses(dish.veg_type)}`}>
            {dietLabel(dish.veg_type)}
          </span>
          {dish.jain_friendly && (
            <span className="inline-flex items-center rounded-md border border-purple-300 bg-purple-50 px-1.5 py-0.5 text-purple-900">
              Jain
            </span>
          )}
          <span
            className="inline-flex items-center gap-1 rounded-md border border-line bg-canvas px-1.5 py-0.5 text-ink"
            aria-label={`Spice ${spice} out of 5, ${spiceText}`}
          >
            <Flame className="h-3 w-3 text-brand-600" aria-hidden="true" />
            <span>
              Spice {spice}/5 ({spiceText})
            </span>
          </span>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-ink-muted">
          <span className="inline-flex items-center gap-1 tabular-nums">
            <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-500" aria-hidden="true" />
            <span className="sr-only">Rating </span>
            {dish.rating.toFixed(1)}
          </span>
          <span className="inline-flex items-center gap-1 tabular-nums">
            <Clock className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="sr-only">Estimated delivery </span>
            {dish.eta_minutes} min
          </span>
          {dish.cuisine && <span className="truncate">{dish.cuisine}</span>}
        </div>

        <div className="mt-2 text-xs">
          {hasAllergens ? (
            <p className="text-amber-900">
              <span className="font-semibold">Listed allergens:</span>{' '}
              {dish.allergens.map(allergenLabel).join(', ')}
            </p>
          ) : (
            <p className="inline-flex items-center gap-1 text-teal-800">
              <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              No matching allergens listed
            </p>
          )}
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between gap-2 border-t border-line/70 pt-2.5">
        <span className="text-[11px] font-mono text-ink-subtle">{dish.dish_id}</span>
        <button
          type="button"
          disabled={disabled || adding || closed}
          onClick={() => onAdd(dish)}
          data-testid={`add-dish-${dish.dish_id}`}
          className="inline-flex items-center gap-1 rounded-xl bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          {adding ? 'Adding…' : closed ? 'Closed' : 'Add'}
        </button>
      </div>
    </article>
  );
};

interface DishGridProps {
  dishes: DishRecommendation[];
  onAdd: (dish: DishRecommendation) => void;
  disabled?: boolean;
  addingDishId?: string | null;
}

export const DishGrid: React.FC<DishGridProps> = ({
  dishes,
  onAdd,
  disabled = false,
  addingDishId = null,
}) => {
  const [expanded, setExpanded] = useState(false);
  if (!dishes.length) return null;
  const visible = expanded ? dishes : dishes.slice(0, 3);
  const hiddenCount = dishes.length - visible.length;

  return (
    <div className="mt-2.5 space-y-2.5">
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
        {visible.map((dish) => (
          <DishCard
            key={dish.dish_id}
            dish={dish}
            onAdd={onAdd}
            disabled={disabled}
            adding={addingDishId === dish.dish_id}
          />
        ))}
      </div>
      {hiddenCount > 0 && (
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="rounded-xl border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:border-brand-500"
        >
          Show {hiddenCount} more {hiddenCount === 1 ? 'option' : 'options'}
        </button>
      )}
    </div>
  );
};
