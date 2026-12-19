/**
 * Règles d'accès — miroir exact de tontines/services.py côté Django.
 * Toute modification ici doit être reportée là-bas, et inversement.
 */
import type { AuthUser } from '../common/current-user.js';

export const TontineStatus = {
  DRAFT: 'BROUILLON',
  ACTIVE: 'ACTIVE',
  SUSPENDED: 'SUSPENDUE',
  COMPLETED: 'TERMINEE',
  ARCHIVED: 'ARCHIVEE',
} as const;

export const ParticipationStatus = { ACTIVE: 'ACTIF', LEFT: 'PARTI' } as const;
export const ParticipationRole = {
  MEMBER: 'MEMBRE',
  COLLECTOR: 'COLLECTEUR',
} as const;
export const RoundStatus = { OPEN: 'OUVERT', CLOSED: 'CLOTURE' } as const;
export const ContributionStatus = {
  PENDING: 'EN_ATTENTE',
  CONFIRMED: 'CONFIRMEE',
  REJECTED: 'REJETEE',
} as const;
export const ContributionMethods = [
  'ESPECES',
  'MOBILE_MONEY',
  'VIREMENT',
  'AUTRE',
] as const;

export interface TontineAccessInfo {
  created_by_id: bigint;
  /** Participation ACTIVE de l'utilisateur courant, s'il en a une. */
  myParticipation: { id: bigint; role: string } | null;
}

export function isPlatformAdmin(user: AuthUser): boolean {
  return user.is_superuser || user.role === 'ADMIN';
}

export function isPlatformAuditor(user: AuthUser): boolean {
  return user.role === 'AUDITOR';
}

export function isOrganizer(t: TontineAccessInfo, user: AuthUser): boolean {
  return t.created_by_id === user.id;
}

export function canView(t: TontineAccessInfo, user: AuthUser): boolean {
  return (
    isOrganizer(t, user) ||
    t.myParticipation !== null ||
    isPlatformAdmin(user) ||
    isPlatformAuditor(user)
  );
}

export function canManage(t: TontineAccessInfo, user: AuthUser): boolean {
  return isOrganizer(t, user) || isPlatformAdmin(user);
}

export function canCollect(t: TontineAccessInfo, user: AuthUser): boolean {
  return (
    canManage(t, user) ||
    t.myParticipation?.role === ParticipationRole.COLLECTOR
  );
}
