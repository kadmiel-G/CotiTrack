import { UnauthorizedException } from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import { AuthController } from './auth.controller.js';
import type { AuthService } from './auth.service.js';
import { clientIp, throttleKeys } from './login-throttle.js';
import type { LoginThrottle } from './login-throttle.js';

const jwt = new JwtService({
  secret: 'test-secret-test-secret-test-secret-1234',
});

const request = { headers: { 'x-forwarded-for': '10.0.0.1' } } as never;

function throttle(allowed = true) {
  return {
    allow: vi.fn().mockResolvedValue(allowed),
    succeeded: vi.fn().mockResolvedValue(undefined),
  } as unknown as LoginThrottle;
}

const dbUser = {
  id: 12n,
  username: 'awa',
  first_name: '',
  last_name: '',
  email: 'awa@demo.bj',
  role: 'MEMBER',
  is_active: true,
  is_staff: false,
  is_superuser: false,
};

describe('AuthController.login', () => {
  it('renvoie un jeton et une réponse sérialisable (identifiant BigInt)', async () => {
    const auth = {
      validateUser: vi.fn().mockResolvedValue(dbUser),
    } as unknown as AuthService;
    const controller = new AuthController(auth, jwt, throttle());
    const result = await controller.login(
      { username: 'awa', password: 'x' },
      request,
    );

    expect(() => JSON.stringify(result)).not.toThrow();
    expect(result.user.id).toBe(12);
    const payload = await jwt.verifyAsync<{ sub: string }>(result.access_token);
    expect(payload.sub).toBe('12');
  });

  it('refuse des identifiants invalides', async () => {
    const auth = {
      validateUser: vi.fn().mockResolvedValue(null),
    } as unknown as AuthService;
    const controller = new AuthController(auth, jwt, throttle());
    await expect(
      controller.login({ username: 'awa', password: 'bad' }, request),
    ).rejects.toThrow(UnauthorizedException);
  });

  it('ne vérifie plus le mot de passe après trop d’essais', async () => {
    const validateUser = vi.fn();
    const controller = new AuthController(
      { validateUser } as unknown as AuthService,
      jwt,
      throttle(false),
    );
    await expect(
      controller.login({ username: 'awa', password: 'x' }, request),
    ).rejects.toMatchObject({ status: 429 });
    expect(validateUser).not.toHaveBeenCalled();
  });
});

describe('Limite des essais', () => {
  it('préfère l’adresse fixée par le proxy à celle envoyée par le client', () => {
    expect(
      clientIp({
        headers: {
          'cf-connecting-ip': '1.1.1.1',
          'x-forwarded-for': '6.6.6.6',
        },
      }),
    ).toBe('1.1.1.1');
  });

  it('calcule les mêmes clés que Django', () => {
    // Valeur vérifiée aussi dans accounts/tests.py.
    expect(throttleKeys('Awa', '1.1.1.1').pair.key).toBe(
      '0f79d64c1f6c38b7d28cf53e1d9ff8a2d852b1dbf57e0033ae9d3ba294d1c056',
    );
  });
});
