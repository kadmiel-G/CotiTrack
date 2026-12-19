import { Controller, Get, UseGuards } from '@nestjs/common';
import { JwtAuthGuard } from '../auth/jwt-auth.guard.js';
import { CurrentUser } from '../common/current-user.js';
import type { AuthUser } from '../common/current-user.js';
import { PrismaService } from '../prisma.service.js';
import { hasPaidRights, paidRightsEnd } from './plan-in-force.js';

@Controller('billing')
@UseGuards(JwtAuthGuard)
export class SubscriptionController {
  constructor(private readonly prisma: PrismaService) {}

  /** Abonnement du compte connecté et formule réellement en vigueur. */
  @Get('subscription')
  async mine(@CurrentUser() user: AuthUser) {
    const [sub, free, settings, unapplied] = await Promise.all([
      this.prisma.billing_subscription.findUnique({
        where: { user_id: user.id },
        include: {
          billing_subscriptionplan_billing_subscription_plan_idTobilling_subscriptionplan: true,
        },
      }),
      this.prisma.billing_subscriptionplan.findUnique({
        where: { code: 'FREE' },
      }),
      this.prisma.billing_billingsettings.findFirst(),
      this.prisma.billing_payment.count({
        where: { user_id: user.id, status: 'SUCCEEDED', applied_at: null },
      }),
    ]);
    const grace = settings?.grace_days ?? 7;
    const plan =
      sub?.billing_subscriptionplan_billing_subscription_plan_idTobilling_subscriptionplan ??
      free;
    const state = {
      status: sub?.status ?? 'ACTIVE',
      planIsFree: !plan || plan.price_monthly === 0,
      periodEnd: sub?.current_period_end ?? null,
    };
    const inForce = hasPaidRights(state, grace) ? plan : free;
    return {
      plan: plan?.code ?? 'FREE',
      plan_in_force: inForce?.code ?? 'FREE',
      status: state.status,
      current_period_end: state.periodEnd,
      paid_rights_until: paidRightsEnd(state, grace),
      limits: inForce && {
        max_members_per_tontine: inForce.max_members_per_tontine,
        max_active_tontines: inForce.max_active_tontines,
      },
      // Paiement confirmé mais pas encore appliqué : il le sera au prochain
      // passage sur le site (Django applique les paiements confirmés).
      activation_pending: unapplied > 0,
    };
  }
}
