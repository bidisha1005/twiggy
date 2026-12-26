import React, { useState } from 'react';
import {
  ArrowRight,
  Crosshair,
  Loader2,
  MapPin,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { AllergenPicker } from '../components/AllergenPicker';
import { PersonaPicker } from '../components/PersonaPicker';
import { api } from '../lib/api';
import {
  CITIES,
  CITY_CENTROIDS,
  DIETS,
  type PersonaDef,
} from '../lib/constants';
import type { City, Diet, PersonaId, UserProfile } from '../lib/types';

interface WelcomeProps {
  onAuthenticated: (user: UserProfile, starterMessage?: string | null) => void;
}

type AuthTab = 'guest' | 'login' | 'signup';

export const Welcome: React.FC<WelcomeProps> = ({ onAuthenticated }) => {
  const [tab, setTab] = useState<AuthTab>('guest');
  const [pendingPersona, setPendingPersona] = useState<PersonaId | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Guest / Signup shared preference fields
  const [city, setCity] = useState<City>('Bengaluru');
  const [diet, setDiet] = useState<Diet>('veg');
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budgetInput, setBudgetInput] = useState('500');
  const [address, setAddress] = useState('');
  const [coords, setCoords] = useState<{ lat: number; lng: number } | null>(null);
  const [geoStatus, setGeoStatus] = useState<string | null>(null);
  const [geoLoading, setGeoLoading] = useState(false);

  // Auth fields
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  const isEstimated = coords === null;

  const handleCityChange = (nextCity: City) => {
    setCity(nextCity);
    setCoords(null);
    setGeoStatus(`Using estimated ${nextCity} city centroid.`);
  };

  const handleUseLocation = () => {
    if (!navigator.geolocation) {
      setGeoStatus('Geolocation unavailable in this browser. Using estimated city centroid.');
      return;
    }
    setGeoLoading(true);
    setGeoStatus(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setCoords({
          lat: Number(pos.coords.latitude.toFixed(6)),
          lng: Number(pos.coords.longitude.toFixed(6)),
        });
        setGeoStatus('Confirmed browser location attached.');
        setGeoLoading(false);
      },
      () => {
        setCoords(null);
        setGeoStatus('Location access declined. Using estimated city centroid.');
        setGeoLoading(false);
      },
      { timeout: 8000 },
    );
  };

  const validateBudget = (): number | null => {
    const parsed = Number(budgetInput);
    if (!Number.isInteger(parsed) || parsed < 50 || parsed > 50000) {
      setError('Please enter a whole rupee budget between ₹50 and ₹50,000.');
      return null;
    }
    return parsed;
  };

  const handlePersonaSelect = async (persona: PersonaDef) => {
    setError(null);
    setPendingPersona(persona.id);
    try {
      const res = await api.guest({ persona: persona.id });
      onAuthenticated(res.user, res.starter_message || persona.starter);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start demo persona.');
    } finally {
      setPendingPersona(null);
    }
  };

  const handleGuestSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const budget = validateBudget();
    if (budget === null) return;

    setSubmitting(true);
    try {
      const res = await api.guest({
        city,
        diet,
        allergens,
        budget,
        address: address.trim() || `${city} (Estimated city centre)`,
        ...(coords ? { lat: coords.lat, lng: coords.lng } : {}),
      });
      onAuthenticated(res.user, null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not continue as guest.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!email.trim() || !email.includes('@')) {
      setError('Please enter a valid email address.');
      return;
    }
    if (!password) {
      setError('Please enter your password.');
      return;
    }
    setSubmitting(true);
    try {
      const res = await api.login({ email: email.trim(), password });
      onAuthenticated(res.user, null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid email or password.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSignupSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!name.trim()) {
      setError('Please enter your name.');
      return;
    }
    if (!email.trim() || !email.includes('@')) {
      setError('Please enter a valid email address.');
      return;
    }
    if (password.length < 8) {
      setError('Password must be at least 8 characters long.');
      return;
    }
    const budget = validateBudget();
    if (budget === null) return;

    setSubmitting(true);
    try {
      const res = await api.signup({
        name: name.trim(),
        email: email.trim(),
        password,
        city,
        diet,
        allergens,
        budget,
        address: address.trim() || `${city} (Estimated city centre)`,
        ...(coords ? { lat: coords.lat, lng: coords.lng } : {}),
      });
      onAuthenticated(res.user, null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create account.');
    } finally {
      setSubmitting(false);
    }
  };

  const centroid = CITY_CENTROIDS[city];

  return (
    <div className="min-h-screen bg-canvas">
      <a href="#welcome-main" className="sr-only sr-only-focusable">
        Skip to main content
      </a>

      <header className="border-b border-line bg-surface/90 backdrop-blur">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-2.5">
            <span
              aria-hidden="true"
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-brand-600 text-white shadow-sm"
            >
              <Sparkles className="h-5 w-5" />
            </span>
            <div>
              <p className="text-base font-bold tracking-tight text-ink">Twiggy Genie</p>
              <p className="text-[11px] text-ink-muted">Dietary-safe food concierge</p>
            </div>
          </div>
          <span className="hidden items-center gap-1.5 rounded-full border border-teal-200 bg-teal-50 px-3 py-1 text-xs font-medium text-teal-900 sm:inline-flex">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            Hard allergen &amp; approval guardrails
          </span>
        </div>
      </header>

      <main id="welcome-main" className="mx-auto max-w-5xl space-y-8 px-4 py-8 sm:px-6 sm:py-10">
        <section className="max-w-2xl">
          <h1 className="text-3xl font-bold tracking-tight text-ink sm:text-4xl">
            Order smarter, safer meals in seconds.
          </h1>
          <p className="mt-2.5 text-sm leading-relaxed text-ink-muted sm:text-base">
            Pick a demo persona for instant isolated access, or continue as a guest with your own
            city, diet, allergens, and budget. No signup wall required.
          </p>
        </section>

        <PersonaPicker
          onSelect={handlePersonaSelect}
          pendingPersona={pendingPersona}
          disabled={submitting}
        />

        <section
          aria-label="Entry options"
          className="overflow-hidden rounded-3xl border border-line bg-surface shadow-card"
        >
          <div
            role="tablist"
            aria-label="Choose how to enter Twiggy Genie"
            className="grid grid-cols-3 border-b border-line bg-canvas/60 p-1.5"
          >
            {(
              [
                { id: 'guest', label: 'Continue as guest' },
                { id: 'login', label: 'Log in' },
                { id: 'signup', label: 'Sign up' },
              ] as const
            ).map((item) => {
              const selected = tab === item.id;
              return (
                <button
                  key={item.id}
                  id={`tab-${item.id}`}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  aria-controls={`panel-${item.id}`}
                  onClick={() => {
                    setTab(item.id);
                    setError(null);
                  }}
                  className={`rounded-2xl px-2 py-2.5 text-xs font-semibold transition sm:text-sm ${
                    selected
                      ? 'bg-surface text-ink shadow-sm'
                      : 'text-ink-muted hover:text-ink'
                  }`}
                >
                  {item.label}
                </button>
              );
            })}
          </div>

          <div className="p-5 sm:p-6">
            {error && (
              <div
                role="alert"
                className="mb-5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-300 bg-red-50 px-3.5 py-2.5 text-sm text-red-900"
              >
                <span>{error}</span>
                {tab === 'login' && /register/i.test(error) && (
                  <button
                    type="button"
                    onClick={() => {
                      setTab('signup');
                      setError(null);
                    }}
                    className="rounded-lg bg-red-900 px-3 py-1 text-xs font-semibold text-white transition hover:bg-red-800"
                  >
                    Sign up
                  </button>
                )}
              </div>
            )}

            {(tab === 'guest' || tab === 'signup') && (
              <form
                id={`panel-${tab}`}
                role="tabpanel"
                aria-labelledby={`tab-${tab}`}
                onSubmit={tab === 'guest' ? handleGuestSubmit : handleSignupSubmit}
                className="space-y-5"
                noValidate
              >
                {tab === 'signup' && (
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                    <div>
                      <label htmlFor="signup-name" className="block text-sm font-medium text-ink">
                        Full name
                      </label>
                      <input
                        id="signup-name"
                        type="text"
                        required
                        autoComplete="name"
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        placeholder="Asha Rao"
                        className="mt-1 w-full rounded-xl border border-line bg-surface px-3 pr-8 py-2.5 text-sm text-ink"
                      />
                    </div>
                    <div>
                      <label htmlFor="signup-email" className="block text-sm font-medium text-ink">
                        Email
                      </label>
                      <input
                        id="signup-email"
                        type="email"
                        required
                        autoComplete="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="asha@example.com"
                        className="mt-1 w-full rounded-xl border border-line bg-surface px-3 pr-8 py-2.5 text-sm text-ink"
                      />
                    </div>
                    <div>
                      <label htmlFor="signup-password" className="block text-sm font-medium text-ink">
                        Password (min 8 chars)
                      </label>
                      <input
                        id="signup-password"
                        type="password"
                        required
                        minLength={8}
                        autoComplete="new-password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        className="mt-1 w-full rounded-xl border border-line bg-surface px-3 pr-8 py-2.5 text-sm text-ink"
                      />
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div>
                    <label htmlFor="pref-city" className="block text-sm font-medium text-ink">
                      City
                    </label>
                    <select
                      id="pref-city"
                      value={city}
                      onChange={(e) => handleCityChange(e.target.value as City)}
                      className="mt-1 w-full rounded-xl border border-line bg-surface px-3 pr-8 py-2.5 text-sm text-ink"
                    >
                      {CITIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="pref-budget" className="block text-sm font-medium text-ink">
                      Default budget (₹)
                    </label>
                    <input
                      id="pref-budget"
                      type="number"
                      inputMode="numeric"
                      step={1}
                      min={50}
                      max={50000}
                      value={budgetInput}
                      onChange={(e) => setBudgetInput(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-line bg-surface px-3 py-2.5 text-sm tabular-nums text-ink"
                    />
                  </div>
                  <div>
                    <label htmlFor="pref-address" className="block text-sm font-medium text-ink">
                      Address label (optional)
                    </label>
                    <input
                      id="pref-address"
                      type="text"
                      value={address}
                      onChange={(e) => setAddress(e.target.value)}
                      placeholder="e.g. Koramangala 4th Block"
                      className="mt-1 w-full rounded-xl border border-line bg-surface px-3 pr-8 py-2.5 text-sm text-ink"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-line bg-canvas/70 px-3.5 py-2.5 text-xs">
                  <button
                    type="button"
                    onClick={handleUseLocation}
                    disabled={geoLoading}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-1.5 font-medium text-ink hover:border-brand-500 disabled:opacity-60"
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
                    onClick={() => {
                      setCoords(null);
                      setGeoStatus(`Using estimated ${city} city centroid.`);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-1.5 font-medium text-ink hover:border-brand-500"
                  >
                    <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
                    Use estimated city centre
                  </button>
                  <span
                    className={`inline-flex items-center rounded-full px-2.5 py-0.5 font-semibold ${
                      isEstimated
                        ? 'bg-amber-100 text-amber-900'
                        : 'bg-emerald-100 text-emerald-900'
                    }`}
                  >
                    {isEstimated
                      ? `Estimated (${city} centroid ${centroid.lat.toFixed(2)}, ${centroid.lng.toFixed(2)})`
                      : 'Confirmed browser location'}
                  </span>
                  {geoStatus && <span className="w-full text-ink-muted">{geoStatus}</span>}
                </div>

                <fieldset>
                  <legend className="text-sm font-medium text-ink">Diet</legend>
                  <div className="mt-2 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    {DIETS.map((option) => {
                      const active = diet === option.value;
                      return (
                        <label
                          key={option.value}
                          className={`flex cursor-pointer flex-col rounded-xl border px-3 py-2.5 transition ${
                            active
                              ? 'border-brand-500 bg-brand-50'
                              : 'border-line bg-surface hover:border-ink-subtle'
                          }`}
                        >
                          <span className="flex items-center gap-2 text-sm font-semibold text-ink">
                            <input
                              type="radio"
                              name={`${tab}-diet`}
                              value={option.value}
                              checked={active}
                              onChange={() => setDiet(option.value)}
                              className="accent-brand-600"
                            />
                            {option.label}
                          </span>
                          <span className="mt-0.5 pl-6 text-[11px] text-ink-muted">
                            {option.description}
                          </span>
                        </label>
                      );
                    })}
                  </div>
                </fieldset>

                <AllergenPicker
                  allergens={allergens}
                  onChange={setAllergens}
                  idPrefix={tab}
                />

                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
                  <p className="text-xs text-ink-muted">
                    Simulated ordering only — no real payments or deliveries.
                  </p>
                  <button
                    type="submit"
                    disabled={submitting || pendingPersona !== null}
                    data-testid={tab === 'guest' ? 'continue-guest-btn' : 'signup-submit-btn'}
                    className="inline-flex w-full items-center justify-center gap-2 rounded-2xl bg-brand-600 px-6 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60 sm:w-auto"
                  >
                    {submitting ? (
                      <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    ) : (
                      <ArrowRight className="h-4 w-4" aria-hidden="true" />
                    )}
                    {tab === 'guest' ? 'Continue as guest' : 'Create account'}
                  </button>
                </div>
              </form>
            )}

            {tab === 'login' && (
              <form
                id="panel-login"
                role="tabpanel"
                aria-labelledby="tab-login"
                onSubmit={handleLoginSubmit}
                className="mx-auto max-w-md space-y-4"
                noValidate
              >
                <div>
                  <label htmlFor="login-email" className="block text-sm font-medium text-ink">
                    Email
                  </label>
                  <input
                    id="login-email"
                    type="email"
                    required
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="mt-1 w-full rounded-xl border border-line bg-surface px-3 py-2.5 text-sm text-ink"
                  />
                </div>
                <div>
                  <label htmlFor="login-password" className="block text-sm font-medium text-ink">
                    Password
                  </label>
                  <input
                    id="login-password"
                    type="password"
                    required
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-line bg-surface px-3 py-2.5 text-sm text-ink"
                  />
                </div>
                <button
                  type="submit"
                  disabled={submitting || pendingPersona !== null}
                  data-testid="login-submit-btn"
                  className="inline-flex w-full items-center justify-center gap-2 rounded-2xl bg-brand-600 px-6 py-3 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:opacity-60"
                >
                  {submitting && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                  Log in
                </button>
              </form>
            )}
          </div>
        </section>
      </main>
    </div>
  );
};
