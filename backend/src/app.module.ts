import { Module } from '@nestjs/common';
import { AppController } from './app.controller.js';
import { PrismaModule } from './prisma.module.js';
import { AccountsModule } from './accounts/accounts.module.js';
import { AuthModule } from './auth/auth.module.js';
import { TontinesModule } from './tontines/tontines.module.js';
import { PricingModule } from './pricing/pricing.module.js';
import { SubscriptionModule } from './subscription/subscription.module.js';
import { BillingModule } from './billing/billing.module.js';
import { PaymentModule } from './payment/payment.module.js';
import { WebhookModule } from './webhook/webhook.module.js';

@Module({
  imports: [
    PrismaModule,
    AccountsModule,
    AuthModule,
    TontinesModule,
    PricingModule,
    SubscriptionModule,
    BillingModule,
    PaymentModule,
    WebhookModule,
  ],
  controllers: [AppController],
})
export class AppModule {}
