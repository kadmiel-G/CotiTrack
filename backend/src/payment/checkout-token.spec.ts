import { UnauthorizedException } from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import { verifyCheckoutToken } from './checkout-token.js';

const jwt = new JwtService({
  secret: 'test-secret-test-secret-test-secret-1234',
});
const claims = {
  sub: '7',
  purpose: 'checkout',
  plan: 'STANDARD',
  kind: 'NEW',
  amount: 1500,
  currency: 'XOF',
  jti: '0123456789abcdef0123456789abcdef',
};

describe('verifyCheckoutToken', () => {
  it('accepte un jeton de paiement valide', async () => {
    const token = await jwt.signAsync(claims, { expiresIn: 600 });
    await expect(verifyCheckoutToken(jwt, token)).resolves.toMatchObject({
      plan: 'STANDARD',
      amount: 1500,
    });
  });

  it('refuse un jeton d’accès ordinaire (sans purpose)', async () => {
    const token = await jwt.signAsync({ sub: '7' });
    await expect(verifyCheckoutToken(jwt, token)).rejects.toBeInstanceOf(
      UnauthorizedException,
    );
  });

  it('refuse un montant invalide, un jeton expiré ou signé ailleurs', async () => {
    const zero = await jwt.signAsync({ ...claims, amount: 0 });
    await expect(verifyCheckoutToken(jwt, zero)).rejects.toBeInstanceOf(
      UnauthorizedException,
    );
    const expired = await jwt.signAsync({
      ...claims,
      exp: Math.floor(Date.now() / 1000) - 10,
    });
    await expect(verifyCheckoutToken(jwt, expired)).rejects.toBeInstanceOf(
      UnauthorizedException,
    );
    const other = await new JwtService({
      secret: 'une-autre-cle-une-autre-cle-une-autre',
    }).signAsync(claims);
    await expect(verifyCheckoutToken(jwt, other)).rejects.toBeInstanceOf(
      UnauthorizedException,
    );
    await expect(verifyCheckoutToken(jwt, undefined)).rejects.toBeInstanceOf(
      UnauthorizedException,
    );
  });
});
