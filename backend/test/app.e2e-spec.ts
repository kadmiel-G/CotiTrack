import dotenv from 'dotenv';
import { Test, TestingModule } from '@nestjs/testing';
import { INestApplication } from '@nestjs/common';
import request from 'supertest';
import { App } from 'supertest/types.js';

// Nécessite une base PostgreSQL configurée dans le .env racine (voir README).
dotenv.config({ path: '../.env', quiet: true });
const { AppModule } = await import('./../src/app.module.js');

describe('API CotiTrack (e2e)', () => {
  let app: INestApplication<App>;

  beforeAll(async () => {
    const moduleFixture: TestingModule = await Test.createTestingModule({
      imports: [AppModule],
    }).compile();
    app = moduleFixture.createNestApplication();
    await app.init();
  });

  afterAll(async () => {
    await app.close();
  });

  it('GET /health répond ok', () => {
    return request(app.getHttpServer())
      .get('/health')
      .expect(200)
      .expect({ status: 'ok' });
  });

  it('GET /tontines exige un jeton', () => {
    return request(app.getHttpServer()).get('/tontines').expect(401);
  });

  it('POST /auth/login refuse un mauvais mot de passe', () => {
    return request(app.getHttpServer())
      .post('/auth/login')
      .send({ username: 'inconnu', password: 'faux' })
      .expect(401);
  });
});
