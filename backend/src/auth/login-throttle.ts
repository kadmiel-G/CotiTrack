/**
 * Limite les essais de connexion — miroir de accounts/throttle.py côté Django.
 * Même table et mêmes clés : les essais sur le site et sur l'API s'additionnent.
 */
import { createHash } from 'node:crypto';
import { Injectable } from '@nestjs/common';
import { PrismaService } from '../prisma.service.js';

export const WINDOW_MINUTES = 15;
const LIMIT_PAIR = 8;
const LIMIT_IDENTITY = 30;
const LIMIT_IP = 100;

interface RequestLike {
  headers: Record<string, string | string[] | undefined>;
  socket?: { remoteAddress?: string };
}

/** Render passe par Cloudflare, qui fixe lui-même CF-Connecting-IP. */
export function clientIp(request: RequestLike): string {
  const first = (value: string | string[] | undefined) =>
    (Array.isArray(value) ? value[0] : value)?.split(',')[0].trim();
  return (
    first(request.headers['cf-connecting-ip']) ||
    first(request.headers['x-forwarded-for']) ||
    request.socket?.remoteAddress ||
    ''
  );
}

function hash(key: string): string {
  return createHash('sha256').update(key).digest('hex');
}

export function throttleKeys(username: string, ip: string) {
  const identity = username.trim().toLowerCase();
  return {
    identity: { key: hash(`login|id|${identity}`), limit: LIMIT_IDENTITY },
    pair: { key: hash(`login|pair|${identity}|${ip}`), limit: LIMIT_PAIR },
    ip: { key: hash(`login|ip|${ip}`), limit: LIMIT_IP },
  };
}

@Injectable()
export class LoginThrottle {
  constructor(private readonly prisma: PrismaService) {}

  /** Compte un essai AVANT la vérification ; faux si une limite est dépassée. */
  async allow(username: string, ip: string): Promise<boolean> {
    await this.prisma
      .$executeRaw`DELETE FROM accounts_loginattempt WHERE started_at < now() - make_interval(mins => ${WINDOW_MINUTES}::int)`;
    let allowed = true;
    for (const { key, limit } of Object.values(throttleKeys(username, ip))) {
      const rows = await this.prisma.$queryRaw<{ count: number }[]>`
        INSERT INTO accounts_loginattempt (key, count, started_at)
        VALUES (${key}, 1, now())
        ON CONFLICT (key) DO UPDATE SET count = accounts_loginattempt.count + 1
        RETURNING count`;
      allowed = rows[0].count <= limit && allowed;
    }
    return allowed;
  }

  /** Un essai réussi remet à zéro les compteurs de cette personne. */
  async succeeded(username: string, ip: string): Promise<void> {
    const keys = throttleKeys(username, ip);
    await this.prisma.accounts_loginattempt.deleteMany({
      where: { key: { in: [keys.identity.key, keys.pair.key] } },
    });
    await this.prisma.accounts_loginattempt.updateMany({
      where: { key: keys.ip.key },
      data: { count: { decrement: 1 } },
    });
  }
}
