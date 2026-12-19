import { Injectable } from '@nestjs/common';
import { paymentConfig } from './payment.config.js';
import type { PaymentConfig } from './payment.config.js';

/**
 * Client minimal de l'API FedaPay (https://docs.fedapay.com), écrit d'après
 * le SDK officiel « fedapay » : bases sandbox/live, préfixe /v1, jeton
 * « Authorization: Bearer <clé secrète> », réponses enveloppées dans
 * « v1/transaction ».
 */
const BASES = {
  sandbox: 'https://sandbox-api.fedapay.com',
  live: 'https://api.fedapay.com',
} as const;

export interface FedapayTransaction {
  id: number | string;
  reference?: string;
  status: string;
  amount: number;
  currency_id?: number;
  currency?: { iso?: string };
  mode?: string | null;
}

export class FedapayError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message);
    this.name = 'FedapayError';
  }
}

type Fetch = typeof fetch;

@Injectable()
export class FedapayClient {
  constructor(
    private readonly fetchImpl: Fetch = (...args) => fetch(...args),
    private readonly config: () => PaymentConfig = () => paymentConfig(),
  ) {}

  private async request<T>(
    method: 'GET' | 'POST',
    path: string,
    body?: unknown,
  ): Promise<T> {
    const config = this.config();
    if (!config.secretKey) throw new FedapayError('Clé FedaPay absente.');
    let response: Response;
    try {
      response = await this.fetchImpl(
        `${BASES[config.environment]}/v1${path}`,
        {
          method,
          headers: {
            Authorization: `Bearer ${config.secretKey}`,
            'Content-Type': 'application/json',
            Accept: 'application/json',
          },
          body: body === undefined ? undefined : JSON.stringify(body),
          signal: AbortSignal.timeout(15000),
        },
      );
    } catch (error) {
      throw new FedapayError(
        `FedaPay injoignable : ${(error as Error).message}`,
      );
    }
    const text = await response.text();
    let json: unknown = undefined;
    try {
      json = text ? JSON.parse(text) : undefined;
    } catch {
      /* réponse non JSON : traitée comme une erreur ci-dessous */
    }
    if (!response.ok) {
      const message =
        (json as { message?: string } | undefined)?.message ??
        `HTTP ${response.status}`;
      throw new FedapayError(
        `FedaPay a refusé la requête : ${message}`,
        response.status,
      );
    }
    return json as T;
  }

  private static unwrap(json: unknown): FedapayTransaction {
    const transaction = (json as Record<string, unknown> | undefined)?.[
      'v1/transaction'
    ];
    if (!transaction || typeof transaction !== 'object') {
      throw new FedapayError('Réponse FedaPay inattendue.');
    }
    return transaction as FedapayTransaction;
  }

  async createTransaction(input: {
    description: string;
    amount: number;
    currency: string;
    callbackUrl: string;
    customer?: { firstname?: string; lastname?: string; email?: string };
  }): Promise<FedapayTransaction> {
    const json = await this.request('POST', '/transactions', {
      description: input.description,
      amount: input.amount,
      currency: { iso: input.currency },
      callback_url: input.callbackUrl,
      ...(input.customer ? { customer: input.customer } : {}),
    });
    return FedapayClient.unwrap(json);
  }

  /** Lien de la page de paiement hébergée par FedaPay. */
  async createPaymentUrl(transactionId: string): Promise<string> {
    const json = await this.request<{ token?: string; url?: string }>(
      'POST',
      `/transactions/${encodeURIComponent(transactionId)}/token`,
    );
    if (!json?.url || !json.url.startsWith('https://')) {
      throw new FedapayError('FedaPay n’a pas renvoyé de lien de paiement.');
    }
    return json.url;
  }

  async getTransaction(transactionId: string): Promise<FedapayTransaction> {
    const json = await this.request(
      'GET',
      `/transactions/${encodeURIComponent(transactionId)}`,
    );
    return FedapayClient.unwrap(json);
  }
}

/** Statuts FedaPay → statut d'un paiement CotiTrack. */
const PAID = new Set([
  'approved',
  'transferred',
  'refunded',
  'approved_partially_refunded',
  'transferred_partially_refunded',
]);

export type PaymentStatus = 'PENDING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED';

export function mapFedapayStatus(status: string): PaymentStatus {
  const value = (status ?? '').toLowerCase();
  if (PAID.has(value)) return 'SUCCEEDED';
  if (value === 'declined' || value === 'expired') return 'FAILED';
  if (value === 'canceled' || value === 'cancelled') return 'CANCELLED';
  return 'PENDING';
}
