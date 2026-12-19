import {
  Controller,
  ForbiddenException,
  Headers,
  HttpCode,
  Logger,
  Post,
  Req,
  ServiceUnavailableException,
} from '@nestjs/common';
import type { RawBodyRequest } from '@nestjs/common';
import type { Request } from 'express';
import { paymentConfig } from '../payment/payment.config.js';
import { PaymentsService } from '../payment/payments.service.js';
import { verifyFedapaySignature } from './fedapay-signature.js';

interface FedapayEvent {
  name?: string;
  entity?: { id?: number | string };
}

@Controller('webhooks')
export class WebhookController {
  private readonly logger = new Logger(WebhookController.name);

  constructor(private readonly payments: PaymentsService) {}

  /**
   * Webhook FedaPay. 1) signature vérifiée sur le corps brut ; 2) la
   * transaction est relue auprès de FedaPay : le contenu de l'événement ne
   * sert qu'à savoir quelle transaction relire.
   */
  @Post('fedapay')
  @HttpCode(200)
  async fedapay(
    @Req() req: RawBodyRequest<Request>,
    @Headers() headers: Record<string, string | undefined>,
  ) {
    const config = paymentConfig();
    if (!config.webhookSecret) {
      throw new ServiceUnavailableException('Webhook non configuré.');
    }
    const raw = req.rawBody;
    if (
      !raw ||
      !verifyFedapaySignature(
        raw,
        headers[config.signatureHeader],
        config.webhookSecret,
      )
    ) {
      this.logger.warn(
        'Webhook FedaPay refusé : signature absente ou invalide.',
      );
      throw new ForbiddenException('Signature invalide.');
    }

    let event: FedapayEvent;
    try {
      event = JSON.parse(raw.toString('utf8')) as FedapayEvent;
    } catch {
      return { received: true, ignored: 'corps illisible' };
    }
    const transactionId = event.entity?.id;
    if (
      !event.name?.startsWith('transaction.') ||
      transactionId === undefined
    ) {
      return { received: true, ignored: event.name ?? 'événement inconnu' };
    }
    const payment = await this.payments.findByProviderTransaction(
      String(transactionId),
    );
    if (!payment) return { received: true, ignored: 'transaction inconnue' };

    // Une erreur ici renvoie 500 : FedaPay renverra l'événement plus tard.
    const status = await this.payments.syncFromProvider(payment.id);
    return { received: true, reference: payment.reference, status };
  }
}
