import { Module } from '@nestjs/common';
import { PrismaModule } from '../prisma.module.js';
import { PricingController } from './pricing.controller.js';

@Module({ imports: [PrismaModule], controllers: [PricingController] })
export class PricingModule {}
