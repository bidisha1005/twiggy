import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { ApiError, api } from './lib/api';
import type { UserProfile } from './lib/types';
import { Genie } from './pages/Genie';
import { Welcome } from './pages/Welcome';

export function App() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [starterMessage, setStarterMessage] = useState<string | null>(null);
  const [checkingSession, setCheckingSession] = useState(true);

  useEffect(() => {
    let active = true;
    api
      .getProfile()
      .then((profile) => {
        if (active) setUser(profile);
      })
      .catch((err) => {
        if (active && !(err instanceof ApiError && err.status === 401)) {
          // Stay on Welcome screen without blocking guest entry
        }
      })
      .finally(() => {
        if (active) setCheckingSession(false);
      });
    return () => {
      active = false;
    };
  }, []);

  if (checkingSession) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-canvas px-4 text-center">
        <Loader2 className="h-7 w-7 animate-spin text-brand-600" aria-hidden="true" />
        <p className="mt-3 text-sm font-medium text-ink-muted">Loading Twiggy Genie…</p>
      </div>
    );
  }

  if (!user) {
    return (
      <Welcome
        onAuthenticated={(profile, starter) => {
          setStarterMessage(starter ?? null);
          setUser(profile);
        }}
      />
    );
  }

  return (
    <Genie
      key={user.id}
      initialUser={user}
      initialStarter={starterMessage}
      onUserUpdated={(updated) => setUser(updated)}
      onLogout={() => {
        setStarterMessage(null);
        setUser(null);
      }}
    />
  );
}

export default App;
