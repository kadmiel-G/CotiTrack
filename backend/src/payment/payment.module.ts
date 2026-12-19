import { Module } from '@nestjs/common';
import { AuthModule } from '../auth/auth.module.js';
import { PrismaModule } from '../prisma.module.js';
import { FedapayClient } from './fedapay.client.js';
import { PaymentController } from './payment.controller.js';
import { PaymentsService } from './payments.service.js';

@Module({
  imports: [PrismaModule, AuthModule],
  controllers: [PaymentController],
  providers: [
    PaymentsService,
    { provide: FedapayClient, useFactory: () => new FedapayClient() },
  ],
  exports: [PaymentsService],
})
export class PaymentModule {}
