import { Controller, Get } from '@nestjs/common';
import { PrismaService } from '../prisma.service.js';

const lines = (text: string) =>
  text
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);

/** Formules publiques, telles que réglées dans l'administration Django. */
@Controller('billing')
export class PricingController {
  constructor(private readonly prisma: PrismaService) {}

  @Get('plans')
  async plans() {
    const plans = await this.prisma.billing_subscriptionplan.findMany({
      where: { is_public: true },
      orderBy: [{ sort_order: 'asc' }, { price_monthly: 'asc' }],
    });
    return plans.map((p) => ({
      code: p.code,
      name: p.name,
      tagline: p.tagline,
      price_monthly: p.price_monthly,
      currency: p.currency,
      max_members_per_tontine: p.max_members_per_tontine,
      max_active_tontines: p.max_active_tontines,
      features: lines(p.features),
      upcoming_features: lines(p.upcoming_features),
    }));
  }
}
