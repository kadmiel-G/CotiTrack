import { createHmac } from 'node:crypto';
import { verifyFedapaySignature } from './fedapay-signature.js';

const secret = 'wh_sandbox_test_secret';
const body = JSON.stringify({
  name: 'transaction.approved',
  entity: { id: 42 },
});
const now = 1_766_000_000_000;
const t = Math.floor(now / 1000);
const sign = (ts: number, payload = body, key = secret) =>
  createHmac('sha256', key).update(`${ts}.${payload}`).digest('hex');

describe('verifyFedapaySignature', () => {
  it('accepte une signature valide', () => {
    expect(
      verifyFedapaySignature(Buffer.from(body), `t=${t},s=${sign(t)}`, secret, {
        now,
      }),
    ).toBe(true);
  });

  it('refuse un corps modifié', () => {
    const header = `t=${t},s=${sign(t)}`;
    expect(
      verifyFedapaySignature(body.replace('42', '43'), header, secret, { now }),
    ).toBe(false);
  });

  it('refuse une autre clé', () => {
    expect(
      verifyFedapaySignature(
        body,
        `t=${t},s=${sign(t, body, 'autre')}`,
        secret,
        { now },
      ),
    ).toBe(false);
  });

  it('refuse un horodatage trop ancien (rejeu)', () => {
    const old = t - 301;
    expect(
      verifyFedapaySignature(body, `t=${old},s=${sign(old)}`, secret, { now }),
    ).toBe(false);
  });

  it('refuse un en-tête absent, mal formé ou sans secret', () => {
    expect(verifyFedapaySignature(body, undefined, secret, { now })).toBe(
      false,
    );
    expect(verifyFedapaySignature(body, `s=${sign(t)}`, secret, { now })).toBe(
      false,
    );
    expect(verifyFedapaySignature(body, `t=${t},s=zz`, secret, { now })).toBe(
      false,
    );
    expect(
      verifyFedapaySignature(body, `t=${t},s=${sign(t)}`, '', { now }),
    ).toBe(false);
  });
});
