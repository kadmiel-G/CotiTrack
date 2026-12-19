import { UnauthorizedException } from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import { AuthController } from './auth.controller.js';
import type { AuthService } from './auth.service.js';

const jwt = new JwtService({
  secret: 'test-secret-test-secret-test-secret-1234',
});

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
    const controller = new AuthController(auth, jwt);
    const result = await controller.login({ username: 'awa', password: 'x' });

    expect(() => JSON.stringify(result)).not.toThrow();
    expect(result.user.id).toBe(12);
    const payload = await jwt.verifyAsync<{ sub: string }>(result.access_token);
    expect(payload.sub).toBe('12');
  });

  it('refuse des identifiants invalides', async () => {
    const auth = {
      validateUser: vi.fn().mockResolvedValue(null),
    } as unknown as AuthService;
    const controller = new AuthController(auth, jwt);
    await expect(
      controller.login({ username: 'awa', password: 'bad' }),
    ).rejects.toThrow(UnauthorizedException);
  });
});
