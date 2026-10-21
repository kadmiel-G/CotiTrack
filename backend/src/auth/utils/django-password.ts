
import { pbkdf2, timingSafeEqual } from 'node:crypto';
import { promisify } from 'node:util';

const pbkdf2Async = promisify(pbkdf2);

const DJANGO_ALGORITHM = 'pbkdf2_sha256';
const DJANGO_DIGEST = 'sha256';
const DJANGO_ITERATIONS = 1_000_000;
const DJANGO_KEY_LENGTH = 32;

/**
 * Vérifie un mot de passe stocké au format Django PBKDF2.
 * Ne modifie pas le hash et ne journalise jamais le mot de passe.
 */
export async function verifyDjangoPassword(
  password: string,
  encoded: string,
): Promise<boolean> {
  const parts = encoded.split('$');

  if (parts.length !== 4) {
    return false;
  }

  const [algorithm, iterationsText, salt, expectedHash] = parts;
  const iterations = Number(iterationsText);

  if (
    algorithm !== DJANGO_ALGORITHM ||
    !Number.isSafeInteger(iterations) ||
    iterations !== DJANGO_ITERATIONS ||
    !salt ||
    !expectedHash
  ) {
    return false;
  }

  try {
    const actualHash = await pbkdf2Async(
      password,
      salt,
      iterations,
      DJANGO_KEY_LENGTH,
      DJANGO_DIGEST,
    );

    const expectedBuffer = Buffer.from(expectedHash, 'base64');

    if (
      expectedBuffer.length !== actualHash.length ||
      expectedBuffer.toString('base64').replace(/=+$/, '') !==
        expectedHash.replace(/=+$/, '')
    ) {
      return false;
    }

    return timingSafeEqual(actualHash, expectedBuffer);
  } catch {
    return false;
  }
}
