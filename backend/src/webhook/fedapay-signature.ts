import { createHmac, timingSafeEqual } from 'node:crypto';

/**
 * Vérifie l'en-tête de signature d'un webhook FedaPay, comme le SDK officiel
 * (Webhook.constructEvent) : « t=<horodatage>,s=<signature hex> », signature
 * = HMAC-SHA256(secret du webhook, "<horodatage>.<corps brut>").
 * Comparaison en temps constant, horodatage refusé au-delà de la tolérance.
 */
export function verifyFedapaySignature(
  rawBody: Buffer | string,
  header: string | undefined,
  secret: string,
  {
    toleranceSeconds = 300,
    now = Date.now(),
  }: { toleranceSeconds?: number; now?: number } = {},
): boolean {
  if (!header || !secret) return false;
  let timestamp: number | undefined;
  const signatures: string[] = [];
  for (const part of header.split(',')) {
    const [key, value] = part.split('=', 2).map((s) => s?.trim());
    if (key === 't' && value && /^\d+$/.test(value)) timestamp = Number(value);
    if (key === 's' && value && /^[0-9a-f]+$/i.test(value))
      signatures.push(value.toLowerCase());
  }
  if (timestamp === undefined || signatures.length === 0) return false;
  if (Math.abs(now / 1000 - timestamp) > toleranceSeconds) return false;

  const payload =
    typeof rawBody === 'string' ? rawBody : rawBody.toString('utf8');
  const expected = createHmac('sha256', secret)
    .update(`${timestamp}.${payload}`)
    .digest();
  return signatures.some((candidate) => {
    const given = Buffer.from(candidate, 'hex');
    return given.length === expected.length && timingSafeEqual(given, expected);
  });
}
