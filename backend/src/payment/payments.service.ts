import { randomBytes } from 'node:crypto';
import { Injectable, Logger } from '@nestjs/common';
import { PrismaService } from '../prisma.service.js';
import {
  FedapayClient,
  FedapayError,
  mapFedapayStatus,
} from './fedapay.client.js';
import { missingPaymentSettings, paymentConfig } from './payment.config.js';
import type { CheckoutClaims } from './checkout-token.js';

const PROVIDER = 'fedapay';

function newReference(now = new Date()): string {
  const day = now.toISOString().slice(2, 10).replace(/-/g, '');
  return `CT-${day}-${randomBytes(5).toString('hex').toUpperCase()}`;
}

export type CheckoutOutcome =
  | { kind: 'redirect'; url: string }
  | { kind: 'unavailable' }
  | { kind: 'error'; reference?: string };

/**
 * Paiements des abonnements. Ce service est le seul à faire passer un
 * paiement de « en attente » à « réussi », et seulement d'après le statut
 * lu auprès de FedaPay. Django applique ensuite le paiement à l'abonnement.
 */
@Injectable()
export class PaymentsService {
  private readonly logger = new Logger(PaymentsService.name);

  constructor(
    private readonly prisma: PrismaService,
    private readonly fedapay: FedapayClient,
  ) {}

  async startCheckout(claims: CheckoutClaims): Promise<CheckoutOutcome> {
    const config = paymentConfig();
    const provider = await this.prisma.billing_paymentprovider.findUnique({
      where: { code: PROVIDER },
    });
    if (!provider?.is_enabled || missingPaymentSettings(config).length) {
      return { kind: 'unavailable' };
    }
    if (provider.environment !== config.environment) {
      this.logger.error(
        `Environnement FedaPay incohérent : ${provider.environment} en base, ${config.environment} sur l'API.`,
      );
      return { kind: 'unavailable' };
    }

    // Un même jeton (même clic) ne crée jamais deux paiements.
    const existing = await this.prisma.billing_payment.findUnique({
      where: { idempotency_key: claims.jti },
    });
    if (existing) {
      return existing.status === 'PENDING' && existing.payment_url
        ? { kind: 'redirect', url: existing.payment_url }
        : { kind: 'error', reference: existing.reference };
    }

    const userId = BigInt(claims.sub);
    const [user, plan] = await Promise.all([
      this.prisma.accounts_user.findUnique({ where: { id: userId }, select: { id: true, is_active: true, email: true, username: true, first_name: true, last_name: true } }),
      this.prisma.billing_subscriptionplan.findUnique({
        where: { code: claims.plan },
      }),
    ]);
    if (
      !user?.is_active ||
      !plan ||
      claims.amount > plan.price_monthly ||
      claims.currency !== plan.currency
    ) {
      return { kind: 'error' };
    }

    let payment;
    try {
      payment = await this.prisma.billing_payment.create({
        data: {
          reference: newReference(),
          kind: claims.kind,
          amount: claims.amount,
          currency: claims.currency,
          provider_status: '',
          payment_url: '',
          failure_reason: '',
          status: 'PENDING',
          idempotency_key: claims.jti,
          created_at: new Date(),
          user_id: user.id,
          plan_id: plan.id,
          provider_id: provider.id,
        },
      });
    } catch {
      // Course entre deux clics : l'autre requête a créé le paiement.
      const raced = await this.prisma.billing_payment.findUnique({
        where: { idempotency_key: claims.jti },
      });
      return raced?.payment_url
        ? { kind: 'redirect', url: raced.payment_url }
        : { kind: 'error' };
    }

    try {
      const transaction = await this.fedapay.createTransaction({
        description: `CotiTrack ${plan.name} (${payment.reference})`,
        amount: payment.amount,
        currency: payment.currency,
        callbackUrl: `${config.apiPublicUrl}/api/billing/return?reference=${payment.reference}`,
        customer: user.email
          ? {
              firstname: user.first_name || user.username,
              lastname: user.last_name || undefined,
              email: user.email,
            }
          : undefined,
      });
      const url = await this.fedapay.createPaymentUrl(String(transaction.id));
      await this.prisma.billing_payment.update({
        where: { id: payment.id },
        data: {
          provider_transaction_id: String(transaction.id),
          provider_status: transaction.status ?? '',
          payment_url: url,
        },
      });
      return { kind: 'redirect', url };
    } catch (error) {
      const reason =
        error instanceof FedapayError ? error.message : 'Erreur inattendue.';
      this.logger.error(
        `Paiement ${payment.reference} non initialisé : ${reason}`,
      );
      await this.prisma.billing_payment.updateMany({
        where: { id: payment.id, status: 'PENDING' },
        data: {
          status: 'FAILED',
          failure_reason: 'Le prestataire de paiement n’a pas répondu.',
        },
      });
      return { kind: 'error', reference: payment.reference };
    }
  }

  /**
   * Relit le statut chez FedaPay et l'enregistre. Ne fait jamais confiance
   * au navigateur ni au contenu d'un webhook : la seule source est l'API
   * FedaPay, appelée avec la clé secrète. Idempotent : seul un paiement
   * encore « en attente » change de statut.
   */
  async syncFromProvider(paymentId: bigint): Promise<string> {
    const payment = await this.prisma.billing_payment.findUnique({
      where: { id: paymentId },
    });
    if (!payment) return 'UNKNOWN';
    if (payment.status !== 'PENDING' || !payment.provider_transaction_id)
      return payment.status;

    const transaction = await this.fedapay.getTransaction(
      payment.provider_transaction_id,
    );
    let status = mapFedapayStatus(transaction.status);
    let failure = '';
    if (status === 'SUCCEEDED') {
      const iso = transaction.currency?.iso;
      if (
        Number(transaction.amount) !== payment.amount ||
        (iso && iso !== payment.currency)
      ) {
        status = 'FAILED';
        failure =
          'Montant ou devise différents de la demande : paiement refusé, contacte le support.';
        this.logger.error(
          `Paiement ${payment.reference} : montant ${transaction.amount} ≠ ${payment.amount}.`,
        );
      }
    } else if (status === 'FAILED') {
      failure = 'Paiement refusé par l’opérateur.';
    } else if (status === 'CANCELLED') {
      failure = 'Paiement annulé.';
    }

    if (status === 'PENDING') {
      await this.prisma.billing_payment.update({
        where: { id: payment.id },
        data: { provider_status: transaction.status ?? '' },
      });
      return 'PENDING';
    }
    await this.prisma.billing_payment.updateMany({
      where: { id: payment.id, status: 'PENDING' },
      data: {
        status,
        provider_status: transaction.status ?? '',
        failure_reason: failure,
        confirmed_at: status === 'SUCCEEDED' ? new Date() : null,
      },
    });
    this.logger.log(
      `Paiement ${payment.reference} : ${status} (FedaPay ${transaction.status}).`,
    );
    return status;
  }

  findByReference(reference: string) {
    return this.prisma.billing_payment.findUnique({ where: { reference } });
  }

  async findByProviderTransaction(transactionId: string) {
    const provider = await this.prisma.billing_paymentprovider.findUnique({
      where: { code: PROVIDER },
    });
    if (!provider) return null;
    return this.prisma.billing_payment.findFirst({
      where: {
        provider_id: provider.id,
        provider_transaction_id: transactionId,
      },
    });
  }
}
