import { BadRequestException } from '@nestjs/common';

/** Identifiant d'URL → bigint, ou 400. */
export function parseId(value: string, label = 'identifiant'): bigint {
  if (!/^\d{1,18}$/.test(value)) {
    throw new BadRequestException(`${label} invalide.`);
  }
  return BigInt(value);
}

/** Date du jour (AAAA-MM-JJ) dans le fuseau de l'application. */
export function todayIso(
  timeZone = process.env.DJANGO_TIME_ZONE ?? 'Africa/Abidjan',
): string {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date());
}

export function isIsoDate(value: unknown): value is string {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return false;
  }
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(value);
}

/** Les colonnes DATE de PostgreSQL arrivent en Date UTC minuit. */
export function dateToIso(value: Date | null): string | null {
  return value ? value.toISOString().slice(0, 10) : null;
}
