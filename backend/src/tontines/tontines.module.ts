import { Module } from '@nestjs/common';
import { AuthModule } from '../auth/auth.module.js';
import { PrismaModule } from '../prisma.module.js';
import { TontinesController } from './tontines.controller.js';
import { TontinesService } from './tontines.service.js';

@Module({
  imports: [PrismaModule, AuthModule],
  controllers: [TontinesController],
  providers: [TontinesService],
})
export class TontinesModule {}
