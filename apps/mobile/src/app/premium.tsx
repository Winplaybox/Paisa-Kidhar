import * as WebBrowser from 'expo-web-browser';
import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { Platform } from 'react-native';
import { useQueryClient } from '@tanstack/react-query';

import { Banner, Button, Card, LoadingList, Row, Screen, Text } from '@/design-system/components';
import { useTheme } from '@/design-system/ThemeProvider';
import { useI18n } from '@/i18n';
import { api } from '@/lib/api';
import { canUseExternalBilling } from '@/lib/billing';
import { buyPremium, restorePremium } from '@/lib/playBilling';
import { formatINR } from '@/lib/money';
import { errorMessage, usePlans } from '@/lib/queries';
import { useCurrentRegistry } from '@/lib/useCurrentRegistry';

export default function Premium() {
  const t = useTheme();
  const { t: tx } = useI18n();
  const plans = usePlans();
  const cur = useCurrentRegistry();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const qc = useQueryClient();
  const playProduct = Platform.OS === 'android' && plans.data?.play_billing?.enabled ? plans.data.play_billing.product_id : null;
  useEffect(() => { api.track('premium_viewed'); }, []);

  const buy = async () => {
    if (!cur.id) { router.push('/registry/setup'); return; }
    setBusy(true); setErr(null);
    try {
      const { checkout_url, order_id } = await api.checkout(cur.id);
      api.track('premium_checkout');
      if (Platform.OS === 'web') { window.location.href = checkout_url; return; }
      await WebBrowser.openBrowserAsync(checkout_url, { presentationStyle: WebBrowser.WebBrowserPresentationStyle.PAGE_SHEET });
      router.replace({ pathname: '/billing/return', params: { order: order_id } });
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };

  const buyPlay = async (restore: boolean) => {
    if (!cur.id || !playProduct) { router.push('/registry/setup'); return; }
    setBusy(true); setErr(null); setPending(false);
    try {
      api.track(restore ? 'premium_restore' : 'premium_checkout');
      const r = restore ? await restorePremium(cur.id, playProduct) : await buyPremium(cur.id, playProduct);
      if (r === 'pending') setPending(true);
      else if (r === 'premium') { await qc.invalidateQueries({ queryKey: ['registry'] }); await cur.refetch(); }
      else if (restore) setErr(tx('pm_nothing_to_restore'));
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };

  if (plans.isLoading || cur.isLoading) return <Screen><LoadingList rows={2} /></Screen>;
  const plan = plans.data?.plans[0];
  const isPremium = cur.registry?.plan === 'premium';
  return (
    <Screen>
      <Text variant="caption" color={t.colors.highlight} style={{ letterSpacing: 2 }}>{tx('pm_tag')}</Text>
      <Text variant="title">{tx('pm_title')}</Text>
      {isPremium ? <Banner tone="positive" title={tx('pm_is')} /> : null}
      {err ? <Banner tone="negative" title={err} /> : null}
      {plan ? (
        <Card style={{ gap: t.space.md }}>
          <Row style={{ alignItems: 'flex-end' }}>
            <Text variant="display">{formatINR(plan.price_paise)}</Text>
            <Text muted style={{ marginBottom: 6 }}>{tx('pm_billing')}</Text>
          </Row>
          {[1, 2, 3, 4, 5].map((n) => <Text key={n}>✓  {tx('pm_f' + n)}</Text>)}
        </Card>
      ) : null}
      {pending && !isPremium ? <Banner tone="info" title={tx('pm_pending_t')} body={tx('pm_pending_b')} /> : null}
      {!isPremium && playProduct ? (
        <>
          <Button title={tx('pm_upgrade')} kind="accent" icon="diamond-outline" loading={busy} onPress={() => buyPlay(false)} />
          <Button title={tx('pm_restore')} kind="secondary" disabled={busy} onPress={() => buyPlay(true)} />
        </>
      ) : null}
      {!isPremium && !playProduct ? (
        plans.data?.payments_enabled && canUseExternalBilling()
          ? <Button title={tx('pm_upgrade')} kind="accent" icon="diamond-outline" loading={busy} onPress={buy} />
          : <Banner tone="info" title={tx('pm_soon_t')} body={tx('pm_soon_b')} />
      ) : null}
      <Text variant="caption" muted>
        {tx(playProduct ? 'pm_foot_play' : 'pm_foot')}
      </Text>
    </Screen>
  );
}
