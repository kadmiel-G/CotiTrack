/**
 * URL PostgreSQL : DATABASE_URL (Render, Railway...) en priorité,
 * sinon reconstruite à partir des variables DB_* du fichier .env racine.
 */
export function databaseUrl(env: NodeJS.ProcessEnv = process.env): string {
  if (env.DATABASE_URL) {
    const url = new URL(env.DATABASE_URL);
    if (url.protocol !== 'postgres:' && url.protocol !== 'postgresql:') {
      throw new Error('DATABASE_URL doit être une URL postgresql://');
    }
    return url.toString();
  }

  const { DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT } = env;
  if (!DB_NAME || !DB_USER || !DB_PASSWORD || !DB_HOST || !DB_PORT) {
    throw new Error(
      'Configuration PostgreSQL incomplète : définir DATABASE_URL ou DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT.',
    );
  }
  return new URL(
    `postgresql://${encodeURIComponent(DB_USER)}:${encodeURIComponent(DB_PASSWORD)}@${DB_HOST}:${DB_PORT}/${encodeURIComponent(DB_NAME)}`,
  ).toString();
}
