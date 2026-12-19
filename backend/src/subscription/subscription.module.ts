import { Module } from '@nestjs/common';
import { AuthModule } from '../auth/auth.module.js';
import { PrismaModule } from '../prisma.module.js';
import { SubscriptionController } from './subscription.controller.js';

@Module({
  imports: [PrismaModule, AuthModule],
  controllers: [SubscriptionController],
})
export class SubscriptionModule {}
