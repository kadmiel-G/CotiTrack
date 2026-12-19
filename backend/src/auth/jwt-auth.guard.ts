import {
  CanActivate,
  ExecutionContext,
  Injectable,
  UnauthorizedException,
} from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import { PrismaService } from '../prisma.service.js';
import type { AuthUser } from '../common/current-user.js';

interface JwtPayload {
  sub: string | number;
  purpose?: string;
}

/**
 * Vérifie le jeton « Authorization: Bearer … » et recharge l'utilisateur
 * depuis la base : un compte désactivé perd l'accès immédiatement.
 */
@Injectable()
export class JwtAuthGuard implements CanActivate {
  constructor(
    private readonly jwtService: JwtService,
    private readonly prisma: PrismaService,
  ) {}

  async canActivate(context: ExecutionContext): Promise<boolean> {
    const request = context.switchToHttp().getRequest<{
      headers: Record<string, string | undefined>;
      user?: AuthUser;
    }>();
    const header = request.headers.authorization ?? '';
    const [scheme, token] = header.split(' ');
    if (scheme !== 'Bearer' || !token) {
      throw new UnauthorizedException('Jeton d’accès manquant.');
    }

    let payload: JwtPayload;
    try {
      payload = await this.jwtService.verifyAsync<JwtPayload>(token);
    } catch {
      throw new UnauthorizedException('Jeton d’accès invalide ou expiré.');
    }

    // Un jeton à usage spécial (paiement) n'ouvre jamais l'accès à l'API.
    if (payload.purpose !== undefined) {
      throw new UnauthorizedException('Jeton d’accès invalide.');
    }

    let userId: bigint;
    try {
      userId = BigInt(payload.sub);
    } catch {
      throw new UnauthorizedException('Jeton d’accès invalide.');
    }

    const user = await this.prisma.accounts_user.findUnique({
      where: { id: userId },
      select: {
        id: true,
        username: true,
        role: true,
        is_superuser: true,
        is_active: true,
      },
    });
    if (!user || !user.is_active) {
      throw new UnauthorizedException('Compte inactif ou introuvable.');
    }

    request.user = {
      id: user.id,
      username: user.username,
      role: user.role,
      is_superuser: user.is_superuser,
    };
    return true;
  }
}
