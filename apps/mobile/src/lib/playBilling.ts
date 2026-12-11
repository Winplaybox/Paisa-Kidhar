/**
 * Google Play Billing for the one-time Premium unlock (Android only).
 *
 * The store result is never trusted: the purchase token goes to our API, which re-fetches it from Google,
 * checks it belongs to this user + registry (obfuscated ids set below), acknowledges it and activates Premium.
 */
import {
  ErrorCode,
  endConnection,
  fetchProducts,
  finishTransaction,
  getAvailablePurchases,
  initConnection,
  purchaseErrorListener,
  purchaseUpdatedListener,
  requestPurchase,
  type Purchase,
} from 'expo-iap';

import { api } from './api';

export type PlayResult = 'premium' | 'pending' | 'cancelled';

async function verify(registryId: string, purchase: Purchase): Promise<PlayResult> {
  if (purchase.purchaseState === 'pending') return 'pending';
  if (!purchase.purchaseToken) throw new Error('Missing purchase token');
  const res = await api.playVerify(registryId, purchase.purchaseToken);
  if (res.status === 'pending') return 'pending';
  try { await finishTransaction({ purchase, isConsumable: false }); } catch { /* already acknowledged by the server */ }
  return 'premium';
}

/** Re-verify a Premium purchase Google already has for this account (reinstall, new phone, interrupted flow). */
export async function restorePremium(registryId: string, productId: string): Promise<PlayResult | null> {
  await initConnection();
  try {
    const owned = (await getAvailablePurchases()).find((p) => p.productId === productId);
    return owned ? await verify(registryId, owned) : null;
  } finally {
    await endConnection().catch(() => undefined);
  }
}

export async function buyPremium(registryId: string, productId: string): Promise<PlayResult> {
  const me = await api.me();
  await initConnection();
  try {
    const products = await fetchProducts({ skus: [productId], type: 'in-app' });
    if (!products?.length) throw new Error('Premium is not available on Google Play right now.');
    return await new Promise<PlayResult>((resolve, reject) => {
      let settled = false;
      const subs: { remove: () => void }[] = [];
      const finish = (fn: () => void) => { if (!settled) { settled = true; subs.forEach((s) => s.remove()); fn(); } };
      subs.push(purchaseUpdatedListener((p) => {
        if (p.productId !== productId) return;
        verify(registryId, p).then((r) => finish(() => resolve(r)), (e) => finish(() => reject(e)));
      }));
      subs.push(purchaseErrorListener((e) => {
        if (e.code === ErrorCode.UserCancelled) return finish(() => resolve('cancelled'));
        if (e.code === ErrorCode.AlreadyOwned) {
          return void restorePremium(registryId, productId).then((r) => finish(() => resolve(r ?? 'cancelled')), (err) => finish(() => reject(err)));
        }
        finish(() => reject(new Error(e.message)));
      }));
      requestPurchase({
        type: 'in-app',
        request: { google: { skus: [productId], obfuscatedAccountId: me.user_id, obfuscatedProfileId: registryId } },
      }).catch((e) => finish(() => reject(e)));
    });
  } finally {
    await endConnection().catch(() => undefined);
  }
}
