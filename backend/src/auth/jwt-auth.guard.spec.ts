import { UnauthorizedException } from '@nestjs/common';
import type { ExecutionContext } from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import { JwtAuthGuard } from './jwt-auth.guard.js';
import type { PrismaService } from '../prisma.service.js';

const jwt = new JwtService({
  secret: 'test-secret-test-secret-test-secret-1234',
});

function context(authorization?: string) {
  const request: {
    headers: Record<string, string | undefined>;
    user?: unknown;
  } = {
    headers: { authorization },
  };
  const ctx = {
    switchToHttp: () => ({ getRequest: () => request }),
  } as unknown as ExecutionContext;
  return { ctx, request };
}

function prismaReturning(user: unknown) {
  return {
    accounts_user: { findUnique: vi.fn().mockResolvedValue(user) },
  } as unknown as PrismaService;
}

describe('JwtAuthGuard', () => {
  const activeUser = {
    id: 7n,
    username: 'awa',
    role: 'MEMBER',
    is_superuser: false,
    is_active: true,
  };

  it('accepte un jeton valide et attache l’utilisateur', async () => {
    const guard = new JwtAuthGuard(jwt, prismaReturning(activeUser));
    const token = await jwt.signAsync({ sub: '7' });
    const { ctx, request } = context(`Bearer ${token}`);
    await expect(guard.canActivate(ctx)).resolves.toBe(true);
    expect(request.user).toEqual({
      id: 7n,
      username: 'awa',
      role: 'MEMBER',
      is_superuser: false,
    });
  });

  it('refuse l’absence de jeton', async () => {
    const guard = new JwtAuthGuard(jwt, prismaReturning(activeUser));
    await expect(guard.canActivate(context().ctx)).rejects.toThrow(
      UnauthorizedException,
    );
  });

  it('refuse un jeton signé avec un autre secret', async () => {
    const other = new JwtService({
      secret: 'another-secret-another-secret-12345678',
    });
    const guard = new JwtAuthGuard(jwt, prismaReturning(activeUser));
    const token = await other.signAsync({ sub: '7' });
    await expect(
      guard.canActivate(context(`Bearer ${token}`).ctx),
    ).rejects.toThrow(UnauthorizedException);
  });

  it('refuse un compte désactivé', async () => {
    const guard = new JwtAuthGuard(
      jwt,
      prismaReturning({ ...activeUser, is_active: false }),
    );
    const token = await jwt.signAsync({ sub: '7' });
    await expect(
      guard.canActivate(context(`Bearer ${token}`).ctx),
    ).rejects.toThrow(UnauthorizedException);
  });

  it('refuse un jeton de paiement utilisé comme jeton d’accès', async () => {
    const guard = new JwtAuthGuard(jwt, prismaReturning(activeUser));
    const token = await jwt.signAsync({ sub: '7', purpose: 'checkout' });
    const { ctx } = context(`Bearer ${token}`);
    await expect(guard.canActivate(ctx)).rejects.toBeInstanceOf(
      UnauthorizedException,
    );
  });
});
