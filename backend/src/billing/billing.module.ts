import { Module } from '@nestjs/common';
import { AuthModule } from '../auth/auth.module.js';
import { PrismaModule } from '../prisma.module.js';
import { BillingController } from './billing.controller.js';

@Module({
  imports: [PrismaModule, AuthModule],
  controllers: [BillingController],
})
export class BillingModule {}
