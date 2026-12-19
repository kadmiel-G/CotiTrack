import { Controller, Get, UseGuards } from '@nestjs/common';
import { JwtAuthGuard } from '../auth/jwt-auth.guard.js';
import { CurrentUser } from '../common/current-user.js';
import type { AuthUser } from '../common/current-user.js';
import { PrismaService } from '../prisma.service.js';

/** Historique des paiements et justificatifs du compte connecté. */
@Controller('billing')
@UseGuards(JwtAuthGuard)
export class BillingController {
  constructor(private readonly prisma: PrismaService) {}

  @Get('payments')
  async payments(@CurrentUser() user: AuthUser) {
    const rows = await this.prisma.billing_payment.findMany({
      where: { user_id: user.id },
      orderBy: { created_at: 'desc' },
      take: 50,
      include: { billing_subscriptionplan: true, billing_invoice: true },
    });
    return rows.map((p) => ({
      reference: p.reference,
      plan: p.billing_subscriptionplan.code,
      kind: p.kind,
      amount: p.amount,
      currency: p.currency,
      status: p.status,
      created_at: p.created_at,
      confirmed_at: p.confirmed_at,
      invoice: p.billing_invoice?.number ?? null,
    }));
  }

  @Get('invoices')
  async invoices(@CurrentUser() user: AuthUser) {
    const rows = await this.prisma.billing_invoice.findMany({
      where: { user_id: user.id },
      orderBy: { issued_at: 'desc' },
      take: 50,
    });
    return rows.map((i) => ({
      number: i.number,
      plan: i.plan_name,
      amount: i.amount,
      currency: i.currency,
      period_start: i.period_start,
      period_end: i.period_end,
      issued_at: i.issued_at,
    }));
  }
}
