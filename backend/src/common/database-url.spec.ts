import { describe, expect, it } from 'vitest';
import { databaseUrl } from './database-url.js';

describe('databaseUrl', () => {
  it('utilise DATABASE_URL en priorité', () => {
    expect(
      databaseUrl({
        DATABASE_URL: 'postgresql://u:p@db.internal:5432/coti',
        DB_NAME: 'autre',
      }),
    ).toBe('postgresql://u:p@db.internal:5432/coti');
  });

  it('reconstruit l’URL depuis DB_* en échappant le mot de passe', () => {
    expect(
      databaseUrl({
        DB_NAME: 'coti',
        DB_USER: 'u',
        DB_PASSWORD: 'p@ss/word',
        DB_HOST: 'localhost',
        DB_PORT: '5432',
      }),
    ).toBe('postgresql://u:p%40ss%2Fword@localhost:5432/coti');
  });

  it('refuse une configuration incomplète', () => {
    expect(() => databaseUrl({ DB_NAME: 'coti' })).toThrow(/incomplète/);
  });

  it('refuse une URL qui n’est pas PostgreSQL', () => {
    expect(() => databaseUrl({ DATABASE_URL: 'mysql://u:p@h/db' })).toThrow(
      /postgresql/,
    );
  });
});
