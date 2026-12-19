import { hasPaidRights, paidRightsEnd } from './plan-in-force.js';

const end = new Date('2027-01-31T00:00:00Z');
const day = 86_400_000;

describe('formule en vigueur (même règle que Django)', () => {
  it('garde la formule pendant la période de grâce', () => {
    const sub = { status: 'ACTIVE', planIsFree: false, periodEnd: end };
    expect(hasPaidRights(sub, 7, new Date(end.getTime() + 6 * day))).toBe(true);
    expect(hasPaidRights(sub, 7, new Date(end.getTime() + 8 * day))).toBe(
      false,
    );
  });

  it('pas de grâce après un arrêt demandé', () => {
    const sub = { status: 'CANCELLED', planIsFree: false, periodEnd: end };
    expect(paidRightsEnd(sub, 7)).toEqual(end);
    expect(hasPaidRights(sub, 7, new Date(end.getTime() + 1000))).toBe(false);
  });

  it('suspendu, expiré ou gratuit : pas de droits payants', () => {
    for (const status of ['SUSPENDED', 'EXPIRED']) {
      expect(
        hasPaidRights(
          { status, planIsFree: false, periodEnd: end },
          7,
          new Date('2027-01-01'),
        ),
      ).toBe(false);
    }
    expect(
      hasPaidRights({ status: 'ACTIVE', planIsFree: true, periodEnd: null }, 7),
    ).toBe(false);
  });
});
