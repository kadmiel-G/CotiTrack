import { Controller, Get } from '@nestjs/common';

@Controller()
export class AppController {
  /** Point de contrôle pour l'hébergeur (aucune donnée sensible). */
  @Get('health')
  health() {
    return { status: 'ok' };
  }
}
