import { createHmac } from 'node:crypto';
import {
  ForbiddenException,
  ServiceUnavailableException,
} from '@nestjs/common';
import { WebhookController } from './webhook.controller.js';
import type { PaymentsService } from '../payment/payments.service.js';

const secret = 'wh_sandbox_test_secret';

function request(body: unknown, sign = true) {
  const raw = Buffer.from(JSON.stringify(body));
  const t = Math.floor(Date.now() / 1000);
  const s = createHmac('sha256', secret)
    .update(`${t}.${raw.toString()}`)
    .digest('hex');
  return {
    req: { rawBody: raw } as never,
    headers: sign ? { 'x-fedapay-signature': `t=${t},s=${s}` } : {},
  };
}

function setup() {
  const payments = {
    findByProviderTransaction: vi
      .fn()
      .mockResolvedValue({ id: 10n, reference: 'CT-1' }),
    syncFromProvider: vi.fn().mockResolvedValue('SUCCEEDED'),
  };
  return {
    payments,
    controller: new WebhookController(payments as unknown as PaymentsService),
  };
}

describe('WebhookController', () => {
  beforeEach(() => vi.stubEnv('FEDAPAY_WEBHOOK_SECRET', secret));
  afterEach(() => vi.unstubAllEnvs());

  it('refuse un webhook non signé', async () => {
    const { controller, payments } = setup();
    const { req, headers } = request(
      { name: 'transaction.approved', entity: { id: 99 } },
      false,
    );
    await expect(controller.fedapay(req, headers)).rejects.toBeInstanceOf(
      ForbiddenException,
    );
    expect(payments.syncFromProvider).not.toHaveBeenCalled();
  });

  it('relit la transaction chez FedaPay pour un webhook signé', async () => {
    const { controller, payments } = setup();
    const { req, headers } = request({
      name: 'transaction.approved',
      entity: { id: 99 },
    });
    await expect(controller.fedapay(req, headers)).resolves.toMatchObject({
      status: 'SUCCEEDED',
    });
    expect(payments.findByProviderTransaction).toHaveBeenCalledWith('99');
    expect(payments.syncFromProvider).toHaveBeenCalledWith(10n);
  });

  it('ignore les autres événements', async () => {
    const { controller, payments } = setup();
    const { req, headers } = request({
      name: 'customer.created',
      entity: { id: 1 },
    });
    await expect(controller.fedapay(req, headers)).resolves.toMatchObject({
      received: true,
    });
    expect(payments.syncFromProvider).not.toHaveBeenCalled();
  });

  it('répond 503 tant que le secret du webhook n’est pas configuré', async () => {
    vi.stubEnv('FEDAPAY_WEBHOOK_SECRET', '');
    const { controller } = setup();
    const { req, headers } = request({
      name: 'transaction.approved',
      entity: { id: 99 },
    });
    await expect(controller.fedapay(req, headers)).rejects.toBeInstanceOf(
      ServiceUnavailableException,
    );
  });
});
