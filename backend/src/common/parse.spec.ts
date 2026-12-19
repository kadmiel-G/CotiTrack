import { BadRequestException } from '@nestjs/common';
import { dateToIso, isIsoDate, parseId, todayIso } from './parse.js';

describe('parse', () => {
  it('parseId accepte les entiers et refuse le reste', () => {
    expect(parseId('42')).toBe(42n);
    expect(() => parseId('4a')).toThrow(BadRequestException);
    expect(() => parseId('-1')).toThrow(BadRequestException);
  });

  it('isIsoDate valide les vraies dates', () => {
    expect(isIsoDate('2026-02-28')).toBe(true);
    expect(isIsoDate('2026-02-30')).toBe(false);
    expect(isIsoDate('28/02/2026')).toBe(false);
    expect(isIsoDate(20260228)).toBe(false);
  });

  it('todayIso suit le fuseau demandé', () => {
    expect(todayIso('Africa/Abidjan')).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it('dateToIso', () => {
    expect(dateToIso(new Date('2026-12-19T00:00:00Z'))).toBe('2026-12-19');
    expect(dateToIso(null)).toBeNull();
  });
});
