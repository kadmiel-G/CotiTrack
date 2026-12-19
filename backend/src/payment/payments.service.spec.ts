import { PaymentsService } from './payments.service.js';
import { FedapayError } from './fedapay.client.js';
import type { FedapayClient } from './fedapay.client.js';
import type { PrismaService } from '../prisma.service.js';
import type { CheckoutClaims } from './checkout-token.js';

const ENV = {
  FEDAPAY_SECRET_KEY: 'sk_sandbox_test',
  FEDAPAY_ENVIRONMENT: 'sandbox',
  API_PUBLIC_URL: 'https://api.test',
  SITE_URL: 'https://site.test',
};

const claims: CheckoutClaims = {
  sub: '7',
  purpose: 'checkout',
  plan: 'STANDARD',
  kind: 'NEW',
  amount: 1500,
  currency: 'XOF',
  jti: '0123456789abcdef0123456789abcdef',
};

function setup(
  over: { provider?: unknown; existing?: unknown; payment?: unknown } = {},
) {
  const prisma = {
    billing_paymentprovider: {
      findUnique: vi
        .fn()
        .mockResolvedValue(
          'provider' in over
            ? over.provider
            : { id: 1n, is_enabled: true, environment: 'sandbox' },
        ),
    },
    billing_payment: {
      findUnique: vi.fn().mockResolvedValue(over.existing ?? null),
      create: vi.fn().mockResolvedValue({
        id: 10n,
        reference: 'CT-261219-ABCDEF0123',
        amount: 1500,
        currency: 'XOF',
      }),
      update: vi.fn().mockResolvedValue({}),
      updateMany: vi.fn().mockResolvedValue({ count: 1 }),
      findFirst: vi.fn(),
    },
    accounts_user: {
      findUnique: vi.fn().mockResolvedValue({
        id: 7n,
        is_active: true,
        email: '',
        username: 'awa',
        first_name: '',
        last_name: '',
      }),
    },
    billing_subscriptionplan: {
      findUnique: vi.fn().mockResolvedValue({
        id: 2n,
        name: 'Standard',
        price_monthly: 1500,
        currency: 'XOF',
      }),
    },
  };
  const fedapay = {
    createTransaction: vi
      .fn()
      .mockResolvedValue({ id: 99, status: 'pending', amount: 1500 }),
    createPaymentUrl: vi
      .fn()
      .mockResolvedValue('https://process.fedapay.com/tok'),
    getTransaction: vi.fn(),
  };
  const service = new PaymentsService(
    prisma as unknown as PrismaService,
    fedapay as unknown as FedapayClient,
  );
  return { prisma, fedapay, service };
}

describe('PaymentsService', () => {
  beforeEach(() => {
    for (const [k, v] of Object.entries(ENV)) vi.stubEnv(k, v);
  });
  afterEach(() => vi.unstubAllEnvs());

  describe('startCheckout', () => {
    it('reste fermé tant que le prestataire n’est pas activé', async () => {
      const { service, prisma } = setup({
        provider: { id: 1n, is_enabled: false, environment: 'sandbox' },
      });
      await expect(service.startCheckout(claims)).resolves.toEqual({
        kind: 'unavailable',
      });
      expect(prisma.billing_payment.create).not.toHaveBeenCalled();
    });

    it('reste fermé sans clé secrète', async () => {
      vi.stubEnv('FEDAPAY_SECRET_KEY', '');
      const { service } = setup();
      await expect(service.startCheckout(claims)).resolves.toEqual({
        kind: 'unavailable',
      });
    });

    it('crée le paiement en attente puis redirige vers FedaPay', async () => {
      const { service, prisma, fedapay } = setup();
      await expect(service.startCheckout(claims)).resolves.toEqual({
        kind: 'redirect',
        url: 'https://process.fedapay.com/tok',
      });
      expect(prisma.billing_payment.create.mock.calls[0][0].data).toMatchObject(
        {
          status: 'PENDING',
          amount: 1500,
          idempotency_key: claims.jti,
        },
      );
      expect(fedapay.createTransaction.mock.calls[0][0].callbackUrl).toBe(
        'https://api.test/api/billing/return?reference=CT-261219-ABCDEF0123',
      );
      expect(prisma.billing_payment.update.mock.calls[0][0].data).toMatchObject(
        { provider_transaction_id: '99' },
      );
    });

    it('ne crée pas de second paiement pour le même jeton', async () => {
      const { service, prisma, fedapay } = setup({
        existing: {
          status: 'PENDING',
          payment_url: 'https://process.fedapay.com/old',
          reference: 'CT-1',
        },
      });
      await expect(service.startCheckout(claims)).resolves.toEqual({
        kind: 'redirect',
        url: 'https://process.fedapay.com/old',
      });
      expect(prisma.billing_payment.create).not.toHaveBeenCalled();
      expect(fedapay.createTransaction).not.toHaveBeenCalled();
    });

    it('refuse un montant supérieur au prix de la formule', async () => {
      const { service, prisma } = setup();
      await expect(
        service.startCheckout({ ...claims, amount: 9999 }),
      ).resolves.toEqual({ kind: 'error' });
      expect(prisma.billing_payment.create).not.toHaveBeenCalled();
    });

    it('marque le paiement échoué si FedaPay ne répond pas', async () => {
      const { service, prisma, fedapay } = setup();
      fedapay.createTransaction.mockRejectedValue(
        new FedapayError('FedaPay injoignable'),
      );
      await expect(service.startCheckout(claims)).resolves.toMatchObject({
        kind: 'error',
      });
      expect(prisma.billing_payment.updateMany.mock.calls[0][0]).toMatchObject({
        where: { status: 'PENDING' },
        data: { status: 'FAILED' },
      });
    });
  });

  describe('syncFromProvider', () => {
    const pending = {
      id: 10n,
      status: 'PENDING',
      provider_transaction_id: '99',
      amount: 1500,
      currency: 'XOF',
      reference: 'CT-1',
    };

    it('confirme seulement d’après le statut lu chez FedaPay', async () => {
      const { service, prisma, fedapay } = setup({ existing: pending });
      fedapay.getTransaction.mockResolvedValue({
        id: 99,
        status: 'approved',
        amount: 1500,
        currency: { iso: 'XOF' },
      });
      await expect(service.syncFromProvider(10n)).resolves.toBe('SUCCEEDED');
      const call = prisma.billing_payment.updateMany.mock.calls[0][0];
      expect(call.where).toEqual({ id: 10n, status: 'PENDING' }); // une seule transition
      expect(call.data.status).toBe('SUCCEEDED');
      expect(call.data.confirmed_at).toBeInstanceOf(Date);
    });

    it('refuse un paiement approuvé d’un autre montant', async () => {
      const { service, prisma, fedapay } = setup({ existing: pending });
      fedapay.getTransaction.mockResolvedValue({
        id: 99,
        status: 'approved',
        amount: 100,
      });
      await expect(service.syncFromProvider(10n)).resolves.toBe('FAILED');
      expect(
        prisma.billing_payment.updateMany.mock.calls[0][0].data.status,
      ).toBe('FAILED');
    });

    it('laisse en attente un paiement encore en cours', async () => {
      const { service, prisma, fedapay } = setup({ existing: pending });
      fedapay.getTransaction.mockResolvedValue({
        id: 99,
        status: 'pending',
        amount: 1500,
      });
      await expect(service.syncFromProvider(10n)).resolves.toBe('PENDING');
      expect(prisma.billing_payment.updateMany).not.toHaveBeenCalled();
    });

    it('ne relit pas un paiement déjà traité', async () => {
      const { service, fedapay } = setup({
        existing: { ...pending, status: 'SUCCEEDED' },
      });
      await expect(service.syncFromProvider(10n)).resolves.toBe('SUCCEEDED');
      expect(fedapay.getTransaction).not.toHaveBeenCalled();
    });
  });
});
