/**
 * Configuration du paiement, lue dans l'environnement à chaque appel.
 * Aucune clé n'a de valeur par défaut : sans FEDAPAY_SECRET_KEY, le
 * paiement est simplement fermé.
 */
export interface PaymentConfig {
  secretKey: string;
  environment: 'sandbox' | 'live';
  webhookSecret: string;
  signatureHeader: string;
  apiPublicUrl: string;
  siteUrl: string;
}

export function paymentConfig(
  env: NodeJS.ProcessEnv = process.env,
): PaymentConfig {
  const environment = env.FEDAPAY_ENVIRONMENT === 'live' ? 'live' : 'sandbox';
  return {
    secretKey: (env.FEDAPAY_SECRET_KEY ?? '').trim(),
    environment,
    webhookSecret: (env.FEDAPAY_WEBHOOK_SECRET ?? '').trim(),
    signatureHeader: (env.FEDAPAY_SIGNATURE_HEADER ?? 'x-fedapay-signature')
      .trim()
      .toLowerCase(),
    apiPublicUrl: (env.API_PUBLIC_URL ?? '').trim().replace(/\/+$/, ''),
    siteUrl: (env.SITE_URL ?? '').trim().replace(/\/+$/, ''),
  };
}

/** Le paiement ne s'ouvre que si tout ce qui est nécessaire est présent. */
export function missingPaymentSettings(config: PaymentConfig): string[] {
  const missing: string[] = [];
  if (!config.secretKey) missing.push('FEDAPAY_SECRET_KEY');
  if (!config.apiPublicUrl) missing.push('API_PUBLIC_URL');
  if (!config.siteUrl) missing.push('SITE_URL');
  return missing;
}
