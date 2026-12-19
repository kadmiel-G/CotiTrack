import { Test, TestingModule } from '@nestjs/testing';
import { AppController } from './app.controller.js';

describe('AppController', () => {
  it('répond ok sur /health', async () => {
    const app: TestingModule = await Test.createTestingModule({
      controllers: [AppController],
    }).compile();
    expect(app.get(AppController).health()).toEqual({ status: 'ok' });
  });
});
