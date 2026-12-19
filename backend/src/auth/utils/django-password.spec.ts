import { pbkdf2 } from 'node:crypto';
import { promisify } from 'node:util';
import { verifyDjangoPassword } from './django-password.js';

const pbkdf2Async = promisify(pbkdf2);

describe('verifyDjangoPassword', () => {
  it('accepte un mot de passe correct au format Django PBKDF2', async () => {
    const password = 'TestPassword-2026!';
    const salt = 'sel-de-test';
    const iterations = 1_000_000;

    const hash = await pbkdf2Async(password, salt, iterations, 32, 'sha256');
    const encoded = `pbkdf2_sha256$${iterations}$${salt}$${hash.toString('base64')}`;

    await expect(verifyDjangoPassword(password, encoded)).resolves.toBe(true);
  });

  it('refuse un mot de passe incorrect', async () => {
    const password = 'TestPassword-2026!';
    const salt = 'sel-de-test';
    const iterations = 1_000_000;

    const hash = await pbkdf2Async(password, salt, iterations, 32, 'sha256');
    const encoded = `pbkdf2_sha256$${iterations}$${salt}$${hash.toString('base64')}`;

    await expect(
      verifyDjangoPassword('MauvaisMotDePasse!', encoded),
    ).resolves.toBe(false);
  });

  it('refuse un format inattendu', async () => {
    await expect(
      verifyDjangoPassword('TestPassword-2026!', 'format-invalide'),
    ).resolves.toBe(false);
  });
});
