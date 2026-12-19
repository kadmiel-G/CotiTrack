import {
  Body,
  Controller,
  Get,
  Logger,
  Post,
  Query,
  Res,
} from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import type { Response } from 'express';
import { verifyCheckoutToken } from './checkout-token.js';
import { paymentConfig } from './payment.config.js';
import { PaymentsService } from './payments.service.js';

const REFERENCE = /^CT-\d{6}-[0-9A-F]{10}$/;

@Controller('billing')
export class PaymentController {
  private readonly logger = new Logger(PaymentController.name);

  constructor(
    private readonly payments: PaymentsService,
    private readonly jwt: JwtService,
  ) {}

  private site(path: string) {
    return `${paymentConfig().siteUrl}${path}`;
  }

  /** Formulaire envoyé par la page « Choisir cette formule » de Django. */
  @Post('checkout')
  async checkout(@Body() body: { token?: unknown }, @Res() res: Response) {
    const claims = await verifyCheckoutToken(this.jwt, body?.token);
    const outcome = await this.payments.startCheckout(claims);
    if (outcome.kind === 'redirect') return res.redirect(303, outcome.url);
    if (outcome.kind === 'unavailable')
      return res.redirect(303, this.site('/abonnement/?paiement=indisponible'));
    return res.redirect(
      303,
      this.site(`/abonnement/?paiement=${outcome.reference ?? 'erreur'}`),
    );
  }

  /** Retour du client après la page FedaPay. Les paramètres d'URL ne sont
   *  pas crus : le statut est relu auprès de FedaPay. */
  @Get('return')
  async back(
    @Query('reference') reference: string | undefined,
    @Res() res: Response,
  ) {
    if (!reference || !REFERENCE.test(reference))
      return res.redirect(303, this.site('/abonnement/'));
    const payment = await this.payments.findByReference(reference);
    if (payment) {
      try {
        await this.payments.syncFromProvider(payment.id);
      } catch (error) {
        // Le webhook ou un prochain retour mettra le statut à jour.
        this.logger.warn(
          `Statut de ${reference} non relu : ${(error as Error).message}`,
        );
      }
    }
    return res.redirect(303, this.site(`/abonnement/?paiement=${reference}`));
  }
}
