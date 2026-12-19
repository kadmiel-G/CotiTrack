import { UnauthorizedException } from '@nestjs/common';
import type { JwtService } from '@nestjs/jwt';

/**
 * Jeton de paiement émis par Django (10 minutes, HS256, secret partagé).
 * Il fixe le compte, la formule, le type et le montant : l'API ne lit
 * aucun montant envoyé par le navigateur.
 */
export interface CheckoutClaims {
  sub: string;
  purpose: 'checkout';
  plan: string;
  kind: 'NEW' | 'RENEW' | 'UPGRADE';
  amount: number;
  currency: string;
  jti: string;
}

export async function verifyCheckoutToken(
  jwt: JwtService,
  token: unknown,
): Promise<CheckoutClaims> {
  if (typeof token !== 'string' || token.length > 2048) {
    throw new UnauthorizedException('Demande de paiement invalide.');
  }
  let claims: Record<string, unknown>;
  try {
    claims = await jwt.verifyAsync(token, { algorithms: ['HS256'] });
  } catch {
    throw new UnauthorizedException(
      'Demande de paiement expirée ou invalide. Recommence depuis CotiTrack.',
    );
  }
  const ok =
    claims.purpose === 'checkout' &&
    typeof claims.sub === 'string' &&
    /^\d+$/.test(claims.sub) &&
    typeof claims.plan === 'string' &&
    ['NEW', 'RENEW', 'UPGRADE'].includes(claims.kind as string) &&
    Number.isInteger(claims.amount) &&
    (claims.amount as number) > 0 &&
    typeof claims.currency === 'string' &&
    /^[A-Z]{3}$/.test(claims.currency) &&
    typeof claims.jti === 'string' &&
    /^[0-9a-f]{32}$/.test(claims.jti);
  if (!ok) throw new UnauthorizedException('Demande de paiement invalide.');
  return claims as unknown as CheckoutClaims;
}
