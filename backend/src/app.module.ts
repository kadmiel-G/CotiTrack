import { Module } from '@nestjs/common';
import { AppController } from './app.controller.js';
import { PrismaModule } from './prisma.module.js';
import { AccountsModule } from './accounts/accounts.module.js';
import { AuthModule } from './auth/auth.module.js';
import { TontinesModule } from './tontines/tontines.module.js';

@Module({
  imports: [PrismaModule, AccountsModule, AuthModule, TontinesModule],
  controllers: [AppController],
})
export class AppModule {}
