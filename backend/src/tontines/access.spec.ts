import type { AuthUser } from '../common/current-user.js';
import { canCollect, canManage, canView, TontineAccessInfo } from './access.js';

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
