import { Module } from '@nestjs/common';
import { PaymentModule } from '../payment/payment.module.js';
import { WebhookController } from './webhook.controller.js';

@Module({
  imports: [PaymentModule],
  controllers: [WebhookController],
})
export class WebhookModule {}
