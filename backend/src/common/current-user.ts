import { createParamDecorator, ExecutionContext } from '@nestjs/common';

/** Utilisateur authentifié, tel que chargé par le JwtAuthGuard. */
export interface AuthUser {
  id: bigint;
  username: string;
  role: string;
  is_superuser: boolean;
}

export const CurrentUser = createParamDecorator(
  (_data: unknown, ctx: ExecutionContext): AuthUser =>
    ctx.switchToHttp().getRequest<{ user: AuthUser }>().user,
);
