/**
 * Même règle que billing.services.plan_in_force côté Django : la formule
 * payante vaut jusqu'à l'échéance + période de grâce (sans grâce si l'arrêt
 * a été demandé) ; suspendu ou expiré = Gratuit.
 */
export interface SubscriptionState {
  status: string;
  planIsFree: boolean;
  periodEnd: Date | null;
}

export function paidRightsEnd(
  sub: SubscriptionState,
  graceDays: number,
): Date | null {
  if (sub.planIsFree || !sub.periodEnd) return null;
  if (sub.status === 'CANCELLED') return sub.periodEnd;
  return new Date(sub.periodEnd.getTime() + graceDays * 86_400_000);
}

export function hasPaidRights(
  sub: SubscriptionState,
  graceDays: number,
  now = new Date(),
): boolean {
  if (sub.status === 'SUSPENDED' || sub.status === 'EXPIRED' || sub.planIsFree)
    return false;
  const end = paidRightsEnd(sub, graceDays);
  return end !== null && now <= end;
}
