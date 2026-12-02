// Public runtime config (EXPO_PUBLIC_* are inlined at build time). No secrets here.
function req(name: string, value: string | undefined, fallback?: string): string {
  const v = value || fallback;
  if (!v) throw new Error(`Missing ${name}. Copy apps/mobile/.env.example to .env`);
  return v.replace(/\/$/, '');
}

export const config = {
  apiUrl: req('EXPO_PUBLIC_API_URL', process.env.EXPO_PUBLIC_API_URL, 'https://paisa-api.winplaybox.in'),
  webUrl: req('EXPO_PUBLIC_WEB_URL', process.env.EXPO_PUBLIC_WEB_URL, 'https://paisa.winplaybox.in'),
  // Firebase web config: public client identifiers (not secrets); access is enforced by Firebase Auth rules + our API.
  firebase: {
    apiKey: req('EXPO_PUBLIC_FIREBASE_API_KEY', process.env.EXPO_PUBLIC_FIREBASE_API_KEY, 'AIzaSyC8PM2WGCIz2mCOAXAxSpvbadp-vyIuUS0'),
    authDomain: process.env.EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN ?? 'paisa-kidhar.firebaseapp.com',
    projectId: process.env.EXPO_PUBLIC_FIREBASE_PROJECT_ID ?? 'paisa-kidhar',
    appId: req('EXPO_PUBLIC_FIREBASE_APP_ID', process.env.EXPO_PUBLIC_FIREBASE_APP_ID, '1:139598541085:web:4682ac4f404cf9ad93f1f4'),
  },
  googleWebClientId: process.env.EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID ?? '',
  adsEnabled: process.env.EXPO_PUBLIC_ADS_ENABLED === 'true',
  admob: {
    banner: process.env.EXPO_PUBLIC_ADMOB_BANNER_ID ?? '',
    interstitial: process.env.EXPO_PUBLIC_ADMOB_INTERSTITIAL_ID ?? '',
    appOpen: process.env.EXPO_PUBLIC_ADMOB_APP_OPEN_ID ?? '',
    rewarded: process.env.EXPO_PUBLIC_ADMOB_REWARDED_ID ?? '',
  },
  adsenseRegistrySlot: process.env.EXPO_PUBLIC_ADSENSE_REGISTRY_SLOT_ID?.trim() ?? '',
  // Play policy: only enable after enrolling in Google Play user-choice/alternative billing for India.
  androidExternalBilling: process.env.EXPO_PUBLIC_ANDROID_EXTERNAL_BILLING === 'true',
  supportEmail: 'support@winplaybox.in',
  playPackage: 'com.winplaybox.paisakidhar',
  playUrl: 'https://play.google.com/store/apps/details?id=com.winplaybox.paisakidhar',
};
