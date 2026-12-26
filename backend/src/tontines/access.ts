/**
 * Règles d'accès — miroir exact de tontines/services.py côté Django.
 * Toute modification ici doit être reportée là-bas, et inversement.
 */
import { Prisma } from '../../generated/prisma/client.js';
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
  CANCELLED: 'ANNULEE',
} as const;
export const ContributionMethods = [
  'ESPECES',
  'MOBILE_MONEY',
  'VIREMENT',
  'AUTRE',
] as const;

/**
 * Doit cotiser à ce tour, y compris un membre remplacé depuis
 * (voir Round.members côté Django).
 */
export function takesPartIn(
  p: { status: string; first_round: number | null; last_round: number | null },
  roundNumber: number,
): boolean {
  return (
    (p.status === ParticipationStatus.ACTIVE || p.last_round !== null) &&
    (p.first_round === null || p.first_round <= roundNumber) &&
    (p.last_round === null || p.last_round >= roundNumber)
  );
}

/**
 * Un tour clôturé reste payable en retard, même après la fin de la tontine
 * (voir accepts_payments côté Django).
 */
export function acceptsPayments(
  tontineStatus: string,
  roundStatus: string,
): boolean {
  return (
    tontineStatus === TontineStatus.ACTIVE ||
    (roundStatus === RoundStatus.CLOSED &&
      tontineStatus === TontineStatus.COMPLETED)
  );
}

/** Le nom que le groupe voit (voir User.display_name côté Django). */
export function displayName(user: {
  username: string;
  first_name: string;
  last_name: string;
}): string {
  return `${user.first_name} ${user.last_name}`.trim() || user.username;
}

/** Compte pour un tour : ni rejeté, ni annulé. */
export function isLive(status: string): boolean {
  return (
    status === ContributionStatus.PENDING ||
    status === ContributionStatus.CONFIRMED
  );
}

/** Situation d'un membre pour un tour (voir round_status côté Django). */
export function paymentState(
  due: Prisma.Decimal,
  paid: Prisma.Decimal,
  hasPending: boolean,
): string {
  if (paid.gt(0) && paid.gte(due)) {
    return 'CONFIRMEE';
  }
  if (hasPending) {
    return 'EN_ATTENTE';
  }
  return paid.gt(0) ? 'PARTIEL' : 'NON_PAYE';
}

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
