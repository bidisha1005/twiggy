import React, { useEffect, useState } from 'react';
import { AlertTriangle, Crosshair, Loader2, MapPin, X } from 'lucide-react';
import { AllergenPicker } from './AllergenPicker';
import { CITIES, CITY_CENTROIDS, DIETS } from '../lib/constants';
import type { City, Diet, ProfilePatchPayload, UserProfile } from '../lib/types';

interface ProfileProps {
  profile: UserProfile;
  open: boolean;
  onClose: () => void;
  onSave: (patch: ProfilePatchPayload) => Promise<void>;
  hasActiveCartOrPreview?: boolean;
}

export const Profile: React.FC<ProfileProps> = ({
  profile,
  open,
  onClose,
  onSave,
  hasActiveCartOrPreview = false,
}) => {
  const [name, setName] = useState(profile.name);
  const [city, setCity] = useState<City>(profile.city);
  const [address, setAddress] = useState(profile.address || '');
  const [diet, setDiet] = useState<Diet>(profile.diet);
  const [allergens, setAllergens] = useState<string[]>(profile.allergens);
  const [budgetInput, setBudgetInput] = useState(String(profile.budget));
  const [lat, setLat] = useState(profile.lat);
  const [lng, setLng] = useState(profile.lng);
  const [isEstimated, setIsEstimated] = useState(profile.location_is_estimated);
  const [geoStatus, setGeoStatus] = useState<string | null>(null);
  const [geoLoading, setGeoLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(profile.name);
      setCity(profile.city);
      setAddress(profile.address || '');
      setDiet(profile.diet);
      setAllergens(profile.allergens);
      setBudgetInput(String(profile.budget));
      setLat(profile.lat);
      setLng(profile.lng);
      setIsEstimated(profile.location_is_estimated);
      setGeoStatus(null);
      setError(null);
    }
  }, [open, profile]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleCityChange = (nextCity: City) => {
    setCity(nextCity);
    const centroid = CITY_CENTROIDS[nextCity];
    setLat(centroid.lat);
    setLng(centroid.lng);
    setIsEstimated(true);
    setGeoStatus(`Using estimated ${nextCity} city centroid.`);
  };

  const handleUseGeolocation = () => {
    if (!navigator.geolocation) {
      setGeoStatus('Browser geolocation is unavailable. Keeping estimated city centroid.');
      return;
    }
    setGeoLoading(true);
    setGeoStatus(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLat(Number(pos.coords.latitude.toFixed(6)));
        setLng(Number(pos.coords.longitude.toFixed(6)));
        setIsEstimated(false);
        setGeoStatus('Confirmed browser location captured.');
        setGeoLoading(false);
      },
      () => {
        setGeoStatus('Location permission declined. Using estimated city centroid.');
        setIsEstimated(true);
        setGeoLoading(false);
      },
      { timeout: 8000 },
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const parsedBudget = Number(budgetInput);
    if (!Number.isInteger(parsedBudget) || parsedBudget < 50 || parsedBudget > 50000) {
      setError('Enter a whole rupee budget between ₹50 and ₹50,000.');
      return;
    }
    setSaving(true);
    try {
      await onSave({
        name: name.trim() || profile.name,
        city,
        address: address.trim() || `${city} (${isEstimated ? 'Estimated city centre' : 'Pinned location'})`,
        ...(isEstimated ? {} : { lat, lng }),
        diet,
        allergens,
        budget: parsedBudget,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update profile.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-end bg-ink/40 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="profile-modal-title"
    >
      <div className="flex h-full w-full max-w-md flex-col bg-surface shadow-elevated">
        <div className="flex items-center justify-between border-b border-line px-5 py-4">
          <div>
            <h2 id="profile-modal-title" className="text-lg font-semibold text-ink">
              Preferences &amp; delivery
            </h2>
            <p className="text-xs text-ink-muted">Dietary and allergen rules are strictly enforced server-side.</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close profile editor"
            className="rounded-lg p-2 text-ink-muted hover:bg-canvas hover:text-ink"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="nice-scroll flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {hasActiveCartOrPreview && (
            <div
              role="note"
              className="flex gap-2.5 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                Saving changes rechecks items in your cart and invalidates any open order preview.
              </span>
            </div>
          )}

          <div>
            <label htmlFor="profile-name" className="block text-sm font-medium text-ink">
              Display name
            </label>
            <input
              id="profile-name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-ink"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="profile-city" className="block text-sm font-medium text-ink">
                City
              </label>
              <select
                id="profile-city"
                value={city}
                onChange={(e) => handleCityChange(e.target.value as City)}
                className="mt-1 w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-ink"
              >
                {CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="profile-budget" className="block text-sm font-medium text-ink">
                Budget (₹)
              </label>
              <input
                id="profile-budget"
                type="number"
                inputMode="numeric"
                step={1}
                min={50}
                max={50000}
                value={budgetInput}
                onChange={(e) => setBudgetInput(e.target.value)}
                className="mt-1 w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm tabular-nums text-ink"
              />
            </div>
          </div>

          <div>
            <label htmlFor="profile-address" className="block text-sm font-medium text-ink">
              Delivery address / landmark
            </label>
            <input
              id="profile-address"
              type="text"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="e.g. Indiranagar 100ft Rd"
              className="mt-1 w-full rounded-xl border border-line bg-surface px-3 py-2 text-sm text-ink"
            />
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleUseGeolocation}
                disabled={geoLoading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink hover:border-brand-500 disabled:opacity-60"
              >
                {geoLoading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Crosshair className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                Use browser location
              </button>
              <button
                type="button"
                onClick={() => handleCityChange(city)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink hover:border-brand-500"
              >
                <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
                Use estimated centroid
              </button>
              <span
                className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  isEstimated
                    ? 'bg-amber-100 text-amber-900'
                    : 'bg-emerald-100 text-emerald-900'
                }`}
              >
                {isEstimated ? 'Estimated location' : 'Confirmed location'}
              </span>
            </div>
            {geoStatus && <p className="mt-1 text-xs text-ink-muted">{geoStatus}</p>}
          </div>

          <fieldset>
            <legend className="text-sm font-medium text-ink">Diet preference</legend>
            <div className="mt-2 grid grid-cols-2 gap-2">
              {DIETS.map((option) => {
                const selected = diet === option.value;
                return (
                  <label
                    key={option.value}
                    className={`flex cursor-pointer flex-col rounded-xl border px-3 py-2 text-xs transition ${
                      selected
                        ? 'border-brand-500 bg-brand-50 text-ink'
                        : 'border-line bg-surface text-ink-muted hover:border-ink-subtle'
                    }`}
                  >
                    <span className="flex items-center gap-2 font-semibold text-ink">
                      <input
                        type="radio"
                        name="profile-diet"
                        value={option.value}
                        checked={selected}
                        onChange={() => setDiet(option.value)}
                        className="accent-brand-600"
                      />
                      {option.label}
                    </span>
                    <span className="mt-0.5 pl-5 text-[11px] text-ink-muted">{option.description}</span>
                  </label>
                );
              })}
            </div>
          </fieldset>

          <AllergenPicker
            allergens={allergens}
            onChange={setAllergens}
            idPrefix="profile"
            compact
          />

          {error && (
            <p role="alert" className="rounded-xl border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900">
              {error}
            </p>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-line pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-line bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-canvas"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-2 rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
            >
              {saving && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
              Save preferences
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
