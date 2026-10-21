
import { Injectable } from '@nestjs/common';
import * as argon2 from 'argon2';
import { PrismaService } from '../prisma.service.js';
import { verifyDjangoPassword } from './utils/django-password.js';

@Injectable()
export class AuthService {
  constructor(private readonly prisma: PrismaService) {}

  async validateUser(username: string, password: string) {
    const user = await this.prisma.accounts_user.findUnique({
      where: { username },
      select: {
        id: true,
        username: true,
        first_name: true,
        last_name: true,
        email: true,
        role: true,
        is_active: true,
        is_staff: true,
        is_superuser: true,
        password: true,
      },
    });

    if (!user || !user.is_active) {
      return null;
    }

    let passwordIsValid = false;

    try {
      if (user.password.startsWith('pbkdf2_sha256$')) {
        passwordIsValid = await verifyDjangoPassword(
          password,
          user.password,
        );
      } else if (
        user.password.startsWith('$argon2id$') ||
        user.password.startsWith('$argon2i$') ||
        user.password.startsWith('$argon2d$')
      ) {
        passwordIsValid = await argon2.verify(
          user.password,
          password,
        );
      }
    } catch {
      passwordIsValid = false;
    }

    if (!passwordIsValid) {
      return null;
    }

    const { password: _passwordHash, ...safeUser } = user;

    return safeUser;
  }
}


