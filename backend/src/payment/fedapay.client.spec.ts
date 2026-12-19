import {
  FedapayClient,
  FedapayError,
  mapFedapayStatus,
} from './fedapay.client.js';
import type { PaymentConfig } from './payment.config.js';

const config = (over: Partial<PaymentConfig> = {}): PaymentConfig => ({
  secretKey: 'sk_sandbox_test',
  environment: 'sandbox',
  webhookSecret: '',
  signatureHeader: 'x-fedapay-signature',
  apiPublicUrl: 'https://api.test',
  siteUrl: 'https://site.test',
  ...over,
});

const reply = (status: number, json: unknown) =>
  Promise.resolve(new Response(JSON.stringify(json), { status }));

describe('FedapayClient', () => {
  it('crée une transaction sur la sandbox avec la clé en Bearer', async () => {
    const fetchMock = vi.fn().mockReturnValue(
      reply(200, {
        'v1/transaction': { id: 7, status: 'pending', amount: 1500 },
      }),
    );
    const client = new FedapayClient(fetchMock, () => config());
    const tx = await client.createTransaction({
      description: 'CotiTrack',
      amount: 1500,
      currency: 'XOF',
      callbackUrl: 'https://api.test/cb',
    });
    expect(tx.id).toBe(7);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('https://sandbox-api.fedapay.com/v1/transactions');
    expect(init.headers.Authorization).toBe('Bearer sk_sandbox_test');
    expect(JSON.parse(init.body)).toMatchObject({
      amount: 1500,
      currency: { iso: 'XOF' },
      callback_url: 'https://api.test/cb',
    });
  });

  it('utilise l’API live en production', async () => {
    const fetchMock = vi.fn().mockReturnValue(
      reply(200, {
        'v1/transaction': { id: 1, status: 'approved', amount: 1 },
      }),
    );
    await new FedapayClient(fetchMock, () =>
      config({ environment: 'live' }),
    ).getTransaction('1');
    expect(fetchMock.mock.calls[0][0]).toBe(
      'https://api.fedapay.com/v1/transactions/1',
    );
  });

  it('renvoie l’URL de paiement et refuse une URL non https', async () => {
    const ok = new FedapayClient(
      vi
        .fn()
        .mockReturnValue(
          reply(200, { token: 'x', url: 'https://process.fedapay.com/x' }),
        ),
      () => config(),
    );
    await expect(ok.createPaymentUrl('7')).resolves.toBe(
      'https://process.fedapay.com/x',
    );
    const bad = new FedapayClient(
      vi.fn().mockReturnValue(reply(200, { url: 'http://evil' })),
      () => config(),
    );
    await expect(bad.createPaymentUrl('7')).rejects.toBeInstanceOf(
      FedapayError,
    );
  });

  it('transforme les erreurs HTTP et l’absence de clé en FedapayError', async () => {
    const refused = new FedapayClient(
      vi.fn().mockReturnValue(reply(401, { message: 'Unauthorized' })),
      () => config(),
    );
    await expect(refused.getTransaction('1')).rejects.toThrow('Unauthorized');
    const noKey = new FedapayClient(vi.fn(), () => config({ secretKey: '' }));
    await expect(noKey.getTransaction('1')).rejects.toBeInstanceOf(
      FedapayError,
    );
  });

  it('associe les statuts FedaPay', () => {
    expect(mapFedapayStatus('approved')).toBe('SUCCEEDED');
    expect(mapFedapayStatus('transferred')).toBe('SUCCEEDED');
    expect(mapFedapayStatus('declined')).toBe('FAILED');
    expect(mapFedapayStatus('canceled')).toBe('CANCELLED');
    expect(mapFedapayStatus('pending')).toBe('PENDING');
    expect(mapFedapayStatus('inconnu')).toBe('PENDING');
  });
});
