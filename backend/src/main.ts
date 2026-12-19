import dotenv from 'dotenv';

// Chargé avant les modules : PrismaService et JwtModule lisent l'environnement.
dotenv.config({ path: '../.env', quiet: true });

const { NestFactory } = await import('@nestjs/core');
const { AppModule } = await import('./app.module.js');

async function bootstrap() {
  // rawBody : la signature des webhooks se vérifie sur le corps exact reçu.
  const app = await NestFactory.create(AppModule, { rawBody: true });
  app.setGlobalPrefix('api');
  const origins = (process.env.CORS_ORIGINS ?? '')
    .split(',')
    .map((o) => o.trim())
    .filter(Boolean);
  app.enableCors({ origin: origins.length ? origins : false });
  app.enableShutdownHooks();
  await app.listen(process.env.PORT ?? 3000);
}
await bootstrap();
