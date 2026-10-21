import { Module } from '@nestjs/common';
import { PrismaModule } from '../prisma.module.js';
import { AccountsService } from './accounts.service.js';

@Module({
  imports: [PrismaModule],
  providers: [AccountsService],
  exports: [AccountsService],
})
export class AccountsModule {}
