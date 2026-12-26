import type { AuthUser } from '../common/current-user.js';
import { Prisma } from '../../generated/prisma/client.js';
import {
  acceptsPayments,
  canCollect,
  canManage,
  canView,
  displayName,
  isLive,
  paymentState,
  TontineAccessInfo,
  takesPartIn,
} from './access.js';

const user = (id: bigint, role = 'MEMBER', is_superuser = false): AuthUser => ({
  id,
  username: `u${id}`,
  role,
  is_superuser,
});

const tontine = (myRole: string | null): TontineAccessInfo => ({
  created_by_id: 1n,
  myParticipation: myRole ? { id: 99n, role: myRole } : null,
});

describe('retards et noms (miroir de Django)', () => {
  it('un tour clôturé reste payable, sauf tontine suspendue ou archivée', () => {
    expect(acceptsPayments('ACTIVE', 'OUVERT')).toBe(true);
    expect(acceptsPayments('ACTIVE', 'CLOTURE')).toBe(true);
    expect(acceptsPayments('TERMINEE', 'CLOTURE')).toBe(true);
    expect(acceptsPayments('SUSPENDUE', 'CLOTURE')).toBe(false);
    expect(acceptsPayments('ARCHIVEE', 'CLOTURE')).toBe(false);
  });

  it('affiche le nom choisi, sinon l’identifiant', () => {
    const user = { username: 'Maman_Rachidath', first_name: '', last_name: '' };
    expect(displayName(user)).toBe('Maman_Rachidath');
    expect(displayName({ ...user, first_name: 'Maman Rachidath' })).toBe(
      'Maman Rachidath',
    );
  });
});

describe('règles d’accès (miroir de Django)', () => {
  it('l’organisateur gère et collecte', () => {
    const t = tontine(null);
    expect(canView(t, user(1n))).toBe(true);
    expect(canManage(t, user(1n))).toBe(true);
    expect(canCollect(t, user(1n))).toBe(true);
  });

  it('un membre voit sans gérer ni collecter', () => {
    const t = tontine('MEMBRE');
    expect(canView(t, user(2n))).toBe(true);
    expect(canManage(t, user(2n))).toBe(false);
    expect(canCollect(t, user(2n))).toBe(false);
  });

  it('un collecteur collecte sans gérer', () => {
    const t = tontine('COLLECTEUR');
    expect(canCollect(t, user(2n))).toBe(true);
    expect(canManage(t, user(2n))).toBe(false);
  });

  it('un inconnu ne voit rien', () => {
    expect(canView(tontine(null), user(3n))).toBe(false);
  });

  it('l’auditeur voit tout en lecture seule', () => {
    const auditor = user(4n, 'AUDITOR');
    expect(canView(tontine(null), auditor)).toBe(true);
    expect(canCollect(tontine(null), auditor)).toBe(false);
  });

  it('l’administrateur de la plateforme gère tout', () => {
    expect(canManage(tontine(null), user(5n, 'ADMIN'))).toBe(true);
    expect(canManage(tontine(null), user(6n, 'MEMBER', true))).toBe(true);
  });
});

describe('versements d’un tour (miroir de Django)', () => {
  const d = (value: number) => new Prisma.Decimal(value);

  it('un versement partiel ne compte pas comme payé', () => {
    expect(paymentState(d(1000), d(0), false)).toBe('NON_PAYE');
    expect(paymentState(d(1000), d(100), false)).toBe('PARTIEL');
    expect(paymentState(d(1000), d(100), true)).toBe('EN_ATTENTE');
    expect(paymentState(d(1000), d(1000), false)).toBe('CONFIRMEE');
  });

  it('ignore les versements rejetés et annulés', () => {
    expect(['EN_ATTENTE', 'CONFIRMEE'].every(isLive)).toBe(true);
    expect(['REJETEE', 'ANNULEE'].some(isLive)).toBe(false);
  });
});

describe('takesPartIn', () => {
  const at = (
    status: string,
    first_round: number | null,
    last_round: number | null,
  ) =>
    [1, 2, 3].filter((n) =>
      takesPartIn({ status, first_round, last_round }, n),
    );

  it('partage les tours entre l’ancien membre et son remplaçant', () => {
    expect(at('ACTIF', null, null)).toEqual([1, 2, 3]);
    expect(at('PARTI', null, 1)).toEqual([1]);
    expect(at('ACTIF', 2, null)).toEqual([2, 3]);
    // Retiré avant le lancement : aucun tour.
    expect(at('PARTI', null, null)).toEqual([]);
  });
});
