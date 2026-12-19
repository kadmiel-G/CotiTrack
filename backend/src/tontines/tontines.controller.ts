import {
  Body,
  Controller,
  Get,
  HttpCode,
  HttpStatus,
  Param,
  Post,
  UseGuards,
} from '@nestjs/common';
import { JwtAuthGuard } from '../auth/jwt-auth.guard.js';
import { CurrentUser } from '../common/current-user.js';
import type { AuthUser } from '../common/current-user.js';
import { parseId } from '../common/parse.js';
import { TontinesService } from './tontines.service.js';
import type { RecordContributionInput } from './tontines.service.js';

@Controller()
@UseGuards(JwtAuthGuard)
export class TontinesController {
  constructor(private readonly tontines: TontinesService) {}

  @Get('me')
  me(@CurrentUser() user: AuthUser) {
    return { id: Number(user.id), username: user.username, role: user.role };
  }

  @Get('tontines')
  list(@CurrentUser() user: AuthUser) {
    return this.tontines.listTontines(user);
  }

  @Get('tontines/:id')
  detail(@Param('id') tontineId: string, @CurrentUser() user: AuthUser) {
    return this.tontines.getTontine(parseId(tontineId), user);
  }

  @Get('tontines/:id/rounds')
  rounds(@Param('id') tontineId: string, @CurrentUser() user: AuthUser) {
    return this.tontines.listRounds(parseId(tontineId), user);
  }

  @Get('rounds/:id')
  round(@Param('id') roundId: string, @CurrentUser() user: AuthUser) {
    return this.tontines.getRound(parseId(roundId), user);
  }

  @Post('rounds/:id/contributions')
  record(
    @Param('id') roundId: string,
    @Body() body: RecordContributionInput | undefined,
    @CurrentUser() user: AuthUser,
  ) {
    return this.tontines.recordContribution(parseId(roundId), user, body ?? {});
  }

  @Post('contributions/:id/confirm')
  @HttpCode(HttpStatus.OK)
  confirm(@Param('id') contributionId: string, @CurrentUser() user: AuthUser) {
    return this.tontines.reviewContribution(
      parseId(contributionId),
      user,
      true,
    );
  }

  @Post('contributions/:id/reject')
  @HttpCode(HttpStatus.OK)
  reject(
    @Param('id') contributionId: string,
    @Body() body: { reason?: string } | undefined,
    @CurrentUser() user: AuthUser,
  ) {
    return this.tontines.reviewContribution(
      parseId(contributionId),
      user,
      false,
      body?.reason,
    );
  }
}
