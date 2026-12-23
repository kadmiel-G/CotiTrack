import {
  Body,
  Controller,
  HttpCode,
  HttpException,
  HttpStatus,
  Post,
  Req,
  UnauthorizedException,
} from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import type { Request } from 'express';
import { AuthService } from './auth.service.js';
import { clientIp, LoginThrottle, WINDOW_MINUTES } from './login-throttle.js';

@Controller('auth')
export class AuthController {
  constructor(
    private readonly authService: AuthService,
    private readonly jwtService: JwtService,
    private readonly throttle: LoginThrottle,
  ) {}

  @Post('login')
  @HttpCode(HttpStatus.OK)
  async login(
    @Body() body: { username: string; password: string },
    @Req() request: Request,
  ) {
    const username = body?.username?.trim();
    const password = body?.password;

    if (
      typeof username !== 'string' ||
      username.length === 0 ||
      typeof password !== 'string' ||
      password.length === 0
    ) {
      throw new UnauthorizedException('Identifiants invalides.');
    }

    const ip = clientIp(request);
    if (!(await this.throttle.allow(username, ip))) {
      throw new HttpException(
        `Trop d'essais. Attends ${WINDOW_MINUTES} minutes avant de réessayer.`,
        HttpStatus.TOO_MANY_REQUESTS,
      );
    }

    const user = await this.authService.validateUser(username, password);

    if (!user) {
      throw new UnauthorizedException('Identifiants invalides.');
    }

    await this.throttle.succeeded(username, ip);

    // BigInt n'est pas sérialisable en JSON : l'identifiant voyage en chaîne
    // dans le jeton, et en nombre dans la réponse.
    const accessToken = await this.jwtService.signAsync({
      sub: user.id.toString(),
      username: user.username,
      role: user.role,
    });

    return {
      access_token: accessToken,
      token_type: 'Bearer',
      expires_in: 900,
      user: {
        id: Number(user.id),
        username: user.username,
        first_name: user.first_name,
        last_name: user.last_name,
        email: user.email,
        role: user.role,
        is_staff: user.is_staff,
        is_superuser: user.is_superuser,
      },
    };
  }
}
