// The ONE Firebase Auth instance for this runtime. Auth only — app data goes through the API with the ID token.
import AsyncStorage from '@react-native-async-storage/async-storage';
import { getApp, getApps, initializeApp } from 'firebase/app';
// @ts-ignore - getReactNativePersistence exists in the react-native build of firebase/auth (Metro) but not in the default types
import { getAuth, getReactNativePersistence, initializeAuth, type Auth } from 'firebase/auth';
import { Platform } from 'react-native';

import { config } from './config';

const app = getApps().length ? getApp() : initializeApp(config.firebase);

function createAuth(): Auth {
  if (Platform.OS === 'web') return getAuth(app);
  try {
    return initializeAuth(app, { persistence: getReactNativePersistence(AsyncStorage) });
  } catch {
    return getAuth(app); // already initialised (fast refresh)
  }
}

export const auth = createAuth();
