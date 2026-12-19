// This file was generate
import dotenv from 'dotenv';
import { defineConfig } from 'prisma/config';

dotenv.config({ path: '../.env' });

const { DATABASE_URL, DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT } =
  process.env;

// DATABASE_URL (Render...) en priorité, sinon les variables DB_*.
let databaseUrl: string;
if (DATABASE_URL) {
  databaseUrl = DATABASE_URL;
} else if (DB_NAME && DB_USER && DB_PASSWORD && DB_HOST && DB_PORT) {
  databaseUrl = new URL(
    `postgresql://${encodeURIComponent(DB_USER)}:${encodeURIComponent(DB_PASSWORD)}@${DB_HOST}:${DB_PORT}/${encodeURIComponent(DB_NAME)}`,
  ).toString();
} else {
  throw new Error(
    'Configuration PostgreSQL incomplète : définir DATABASE_URL ou les variables DB_* du fichier .env racine.',
  );
}

export default defineConfig({
  schema: 'prisma/schema.prisma',
  migrations: {
    path: 'prisma/migrations',
  },
  datasource: {
    url: databaseUrl,
  },
});
