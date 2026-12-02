// Web: Firebase popup sign-in with Google.
import { GoogleAuthProvider, signInWithPopup } from 'firebase/auth';

import { auth } from './firebaseAuth';

export async function signInWithGoogle(): Promise<'ok' | 'cancelled'> {
  try {
    await signInWithPopup(auth, new GoogleAuthProvider());
    return 'ok';
  } catch (e) {
    const code = (e as { code?: string })?.code;
    if (code === 'auth/popup-closed-by-user' || code === 'auth/cancelled-popup-request') return 'cancelled';
    throw e;
  }
}

export async function signOutGoogle() {}
