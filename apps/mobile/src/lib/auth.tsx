import { createUserWithEmailAndPassword, onAuthStateChanged, sendEmailVerification, sendPasswordResetEmail, signInWithEmailAndPassword, signOut as fbSignOut, updateProfile } from 'firebase/auth';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

import { t as tr } from '@/i18n';
import { api, type Profile } from './api';
import { signInWithGoogle, signOutGoogle } from './google';
import { auth } from './firebaseAuth';

// Minimal session shape the rest of the app relies on (signed in or not, and who).
type Session = { user: { id: string } };

type AuthCtx = {
  ready: boolean;
  session: Session | null;
  profile: Profile | undefined;
  profileLoading: boolean;
  signInWithPassword: (email: string, password: string) => Promise<void>;
  signUp: (name: string, email: string, password: string) => Promise<'signed_in' | 'confirm_email'>;
  signInWithGoogle: () => Promise<'ok' | 'cancelled'>;
  resetPassword: (email: string) => Promise<void>;
  signOut: () => Promise<void>;
};

const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);
  const qc = useQueryClient();

  useEffect(() => onAuthStateChanged(auth, (u) => {
    // Anonymous users exist only for App Check bootstrap; they are not signed-in users of the app.
    setSession(u && !u.isAnonymous ? { user: { id: u.uid } } : null);
    setReady(true);
    if (!u) qc.clear();
  }), [qc]);

  const profileQ = useQuery({ queryKey: ['me', session?.user.id], queryFn: api.me, enabled: !!session, staleTime: 60_000 });

  const value = useMemo<AuthCtx>(() => ({
    ready,
    session,
    profile: profileQ.data,
    profileLoading: profileQ.isLoading,
    async signInWithPassword(email, password) {
      await signInWithEmailAndPassword(auth, email.trim().toLowerCase(), password);
    },
    async signUp(name, email, password) {
      const cred = await createUserWithEmailAndPassword(auth, email.trim().toLowerCase(), password);
      await updateProfile(cred.user, { displayName: name.trim() });
      await cred.user.getIdToken(true); // refresh so the API sees the display name in the token
      sendEmailVerification(cred.user).catch(() => undefined); // best effort; sign-in is not blocked on it
      api.track('signup_completed', { method: 'email' });
      return 'signed_in';
    },
    signInWithGoogle,
    async resetPassword(email) {
      await sendPasswordResetEmail(auth, email.trim().toLowerCase());
    },
    async signOut() {
      await signOutGoogle();
      await fbSignOut(auth);
      qc.clear();
    },
  }), [ready, session, profileQ.data, profileQ.isLoading, qc]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error('AuthProvider missing');
  return c;
}

export function friendlyAuthError(e: unknown): string {
  const code = (e as { code?: string })?.code ?? '';
  if (code === 'auth/email-already-in-use') return tr('auth_exists');
  if (code === 'auth/weak-password') return tr('auth_weak');
  if (code === 'auth/too-many-requests') return tr('auth_rate');
  if (code === 'auth/network-request-failed') return tr('cm_offline');
  if (['auth/invalid-credential', 'auth/wrong-password', 'auth/user-not-found', 'auth/invalid-email'].includes(code)) return tr('auth_bad');
  const msg = e instanceof Error ? e.message : String(e);
  return code ? tr('cm_error') : msg || tr('cm_error');
}
