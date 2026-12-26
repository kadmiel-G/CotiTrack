import {
  BadRequestException,
  ConflictException,
  ForbiddenException,
  Injectable,
  NotFoundException,
} from '@nestjs/common';
import { Prisma } from '../../generated/prisma/client.js';
import { PrismaService } from '../prisma.service.js';
import type { AuthUser } from '../common/current-user.js';
import { dateToIso, isIsoDate, todayIso } from '../common/parse.js';
import {
  acceptsPayments,
  canCollect,
  canManage,
  canView,
  ContributionMethods,
  ContributionStatus,
  displayName,
  isPlatformAdmin,
  isLive,
  isOrganizer,
  isPlatformAuditor,
  ParticipationRole,
  ParticipationStatus,
  paymentState,
  RoundStatus,
  takesPartIn,
  TontineAccessInfo,
} from './access.js';

export interface RecordContributionInput {
  participationId?: string | number;
  amount?: string | number;
  method?: string;
  paidOn?: string;
  reference?: string;
}

const userSummary = {
  select: { id: true, username: true, first_name: true, last_name: true },
} as const;

/** Sérialisation JSON : BigInt → nombre, Decimal → chaîne, DATE → AAAA-MM-JJ. */
function id(value: bigint): number {
  return Number(value);
}

function money(value: Prisma.Decimal | null): string | null {
  return value === null ? null : value.toFixed(2);
}

function sumAmounts(rows: { amount: Prisma.Decimal }[]): Prisma.Decimal {
  return rows.reduce((sum, c) => sum.plus(c.amount), new Prisma.Decimal(0));
}

@Injectable()
export class TontinesService {
  constructor(private readonly prisma: PrismaService) {}

  // -------------------------------------------------------------------------
  // Accès
  // -------------------------------------------------------------------------

  /** Charge une tontine et vérifie que l'utilisateur peut la voir (sinon 404). */
  private async loadTontine(tontineId: bigint, user: AuthUser) {
    const tontine = await this.prisma.tontines_tontine.findUnique({
      where: { id: tontineId },
      include: {
        accounts_user: userSummary,
        tontines_participation: {
          where: { user_id: user.id, status: ParticipationStatus.ACTIVE },
          select: { id: true, role: true },
        },
      },
    });
    if (!tontine) {
      throw new NotFoundException('Tontine introuvable.');
    }
    const access: TontineAccessInfo = {
      created_by_id: tontine.created_by_id,
      myParticipation: tontine.tontines_participation[0] ?? null,
    };
    if (!canView(access, user)) {
      // 404 plutôt que 403 : on ne révèle pas l'existence de la tontine.
      throw new NotFoundException('Tontine introuvable.');
    }
    return { tontine, access };
  }

  private async loadRound(roundId: bigint, user: AuthUser) {
    const round = await this.prisma.tontines_round.findUnique({
      where: { id: roundId },
      select: { id: true, tontine_id: true },
    });
    if (!round) {
      throw new NotFoundException('Tour introuvable.');
    }
    const { tontine, access } = await this.loadTontine(round.tontine_id, user);
    return { roundId: round.id, tontine, access };
  }

  private log(
    tx: Prisma.TransactionClient,
    tontineId: bigint,
    actorId: bigint,
    action: string,
    message: string,
  ) {
    return tx.tontines_auditlog.create({
      data: {
        tontine_id: tontineId,
        actor_id: actorId,
        action,
        message: message.slice(0, 255),
        created_at: new Date(),
      },
    });
  }

  // -------------------------------------------------------------------------
  // Lecture
  // -------------------------------------------------------------------------

  async listTontines(user: AuthUser) {
    const seeAll = isPlatformAdmin(user) || isPlatformAuditor(user);
    const tontines = await this.prisma.tontines_tontine.findMany({
      where: seeAll
        ? {}
        : {
            OR: [
              { created_by_id: user.id },
              {
                tontines_participation: {
                  some: {
                    user_id: user.id,
                    status: ParticipationStatus.ACTIVE,
                  },
                },
              },
            ],
          },
      orderBy: { created_at: 'desc' },
      include: {
        accounts_user: userSummary,
        _count: {
          select: {
            tontines_participation: {
              where: { status: ParticipationStatus.ACTIVE },
            },
          },
        },
      },
    });
    return tontines.map((t) => ({
      id: id(t.id),
      name: t.name,
      status: t.status,
      contributionAmount: money(t.contribution_amount),
      currency: t.currency,
      frequency: t.frequency,
      startDate: dateToIso(t.start_date),
      organizer: {
        id: id(t.accounts_user.id),
        username: t.accounts_user.username,
      },
      membersCount: t._count.tontines_participation,
    }));
  }

  async getTontine(tontineId: bigint, user: AuthUser) {
    const { tontine, access } = await this.loadTontine(tontineId, user);
    const members = await this.prisma.tontines_participation.findMany({
      where: { tontine_id: tontine.id, status: ParticipationStatus.ACTIVE },
      orderBy: [{ position: 'asc' }, { joined_at: 'asc' }],
      include: { accounts_user: userSummary },
    });
    const currentRound = await this.prisma.tontines_round.findFirst({
      where: { tontine_id: tontine.id, status: RoundStatus.OPEN },
      orderBy: { number: 'asc' },
      select: { id: true, number: true, due_date: true },
    });
    return {
      id: id(tontine.id),
      name: tontine.name,
      description: tontine.description,
      status: tontine.status,
      contributionAmount: money(tontine.contribution_amount),
      currency: tontine.currency,
      frequency: tontine.frequency,
      intervalDays: tontine.interval_days,
      startDate: dateToIso(tontine.start_date),
      // Le code d'invitation n'est utile (et montré) qu'à l'organisateur.
      inviteCode: canManage(access, user) ? tontine.invite_code : undefined,
      organizer: {
        id: id(tontine.accounts_user.id),
        username: tontine.accounts_user.username,
      },
      permissions: {
        canManage: canManage(access, user),
        canCollect: canCollect(access, user),
      },
      myParticipationId: access.myParticipation
        ? id(access.myParticipation.id)
        : null,
      members: members.map((m) => ({
        participationId: id(m.id),
        userId: id(m.accounts_user.id),
        username: m.accounts_user.username,
        role: m.role,
        position: m.position,
      })),
      currentRound: currentRound
        ? {
            id: id(currentRound.id),
            number: currentRound.number,
            dueDate: dateToIso(currentRound.due_date),
          }
        : null,
    };
  }

  async listRounds(tontineId: bigint, user: AuthUser) {
    const { tontine } = await this.loadTontine(tontineId, user);
    const rounds = await this.prisma.tontines_round.findMany({
      where: { tontine_id: tontine.id },
      orderBy: { number: 'asc' },
      include: {
        tontines_participation: { include: { accounts_user: userSummary } },
      },
    });
    return rounds.map((r) => ({
      id: id(r.id),
      number: r.number,
      dueDate: dateToIso(r.due_date),
      status: r.status,
      closedAt: r.closed_at,
      beneficiary: {
        participationId: id(r.tontines_participation.id),
        username: r.tontines_participation.accounts_user.username,
      },
    }));
  }

  /** Situation d'un tour : chaque membre avec ses versements et le reste dû. */
  async getRound(roundId: bigint, user: AuthUser) {
    const { tontine } = await this.loadRound(roundId, user);
    const round = await this.prisma.tontines_round.findUniqueOrThrow({
      where: { id: roundId },
      include: {
        tontines_participation: { include: { accounts_user: userSummary } },
        tontines_contribution: {
          orderBy: { recorded_at: 'desc' },
          include: {
            accounts_user_tontines_contribution_recorded_by_idToaccounts_user:
              userSummary,
            accounts_user_tontines_contribution_reviewed_by_idToaccounts_user:
              userSummary,
          },
        },
      },
    });
    const participations = await this.prisma.tontines_participation.findMany({
      where: { tontine_id: tontine.id },
      orderBy: [{ position: 'asc' }, { joined_at: 'asc' }],
      include: { accounts_user: userSummary },
    });
    const members = participations.filter((p) => takesPartIn(p, round.number));

    const due = tontine.contribution_amount ?? new Prisma.Decimal(0);
    let collected = new Prisma.Decimal(0);
    const rows = members.map((m) => {
      // Du plus récent au plus ancien.
      const live = round.tontines_contribution.filter(
        (c) => c.participation_id === m.id && isLive(c.status),
      );
      const paid = sumAmounts(
        live.filter((c) => c.status === ContributionStatus.CONFIRMED),
      );
      collected = collected.plus(paid);
      const contributions = live.map((c) => ({
        id: id(c.id),
        amount: money(c.amount),
        method: c.method,
        reference: c.reference,
        paidOn: dateToIso(c.paid_on),
        status: c.status,
        recordedBy:
          c.accounts_user_tontines_contribution_recorded_by_idToaccounts_user
            .username,
        reviewedBy:
          c.accounts_user_tontines_contribution_reviewed_by_idToaccounts_user
            ?.username ?? null,
      }));
      return {
        participationId: id(m.id),
        username: m.accounts_user.username,
        state: paymentState(
          due,
          paid,
          live.some((c) => c.status === ContributionStatus.PENDING),
        ),
        paid: paid.toFixed(2),
        remaining: Prisma.Decimal.max(due.minus(paid), 0).toFixed(2),
        contribution: contributions[0] ?? null,
        contributions,
      };
    });
    const expected = due.times(members.length);
    const today = todayIso();
    return {
      id: id(round.id),
      tontineId: id(tontine.id),
      number: round.number,
      dueDate: dateToIso(round.due_date),
      status: round.status,
      isLate:
        round.status === RoundStatus.OPEN &&
        (dateToIso(round.due_date) ?? '') < today,
      beneficiary: {
        participationId: id(round.tontines_participation.id),
        username: round.tontines_participation.accounts_user.username,
      },
      currency: tontine.currency,
      collected: collected.toFixed(2),
      expected: expected.toFixed(2),
      members: rows,
      rejected: round.tontines_contribution
        .filter((c) => c.status === ContributionStatus.REJECTED)
        .map((c) => ({
          id: id(c.id),
          participationId: id(c.participation_id),
          amount: money(c.amount),
          reason: c.rejection_reason,
        })),
    };
  }

  // -------------------------------------------------------------------------
  // Écriture
  // -------------------------------------------------------------------------

  async recordContribution(
    roundId: bigint,
    user: AuthUser,
    input: RecordContributionInput,
  ) {
    const { tontine, access } = await this.loadRound(roundId, user);
    const collector = canCollect(access, user);

    // Membre concerné : soi-même par défaut.
    let participationId: bigint;
    if (input.participationId === undefined || input.participationId === null) {
      if (!access.myParticipation) {
        throw new BadRequestException(
          'Précise le membre concerné (participationId).',
        );
      }
      participationId = access.myParticipation.id;
    } else {
      try {
        participationId = BigInt(input.participationId);
      } catch {
        throw new BadRequestException('participationId invalide.');
      }
    }

    const method = input.method ?? 'ESPECES';
    if (!(ContributionMethods as readonly string[]).includes(method)) {
      throw new BadRequestException(
        `Moyen de paiement inconnu. Valeurs : ${ContributionMethods.join(', ')}.`,
      );
    }
    const paidOn = input.paidOn ?? todayIso();
    if (!isIsoDate(paidOn)) {
      throw new BadRequestException(
        'paidOn doit être une date au format AAAA-MM-JJ.',
      );
    }
    if (paidOn > todayIso()) {
      throw new BadRequestException(
        'La date du paiement ne peut pas être dans le futur.',
      );
    }
    const reference = (input.reference ?? '').toString().trim();
    if (reference.length > 100) {
      throw new BadRequestException('La référence dépasse 100 caractères.');
    }

    // Sans montant : le reste dû, calculé plus bas sous verrou.
    let requested: Prisma.Decimal | null;
    try {
      requested =
        input.amount === undefined ||
        input.amount === null ||
        input.amount === ''
          ? null
          : new Prisma.Decimal(input.amount);
    } catch {
      throw new BadRequestException('Montant invalide.');
    }
    if (
      requested &&
      (requested.lte(0) || requested.decimalPlaces() > 2 || requested.gte(1e10))
    ) {
      throw new BadRequestException(
        'Le montant doit être positif, avec au plus 2 décimales.',
      );
    }

    return this.prisma.$transaction(async (tx) => {
      // Même verrou que Django : deux saisies simultanées ne dépassent pas le dû.
      await tx.$queryRaw`SELECT id FROM tontines_round WHERE id = ${roundId} FOR UPDATE`;
      const [freshTontine, round, participation] = await Promise.all([
        tx.tontines_tontine.findUniqueOrThrow({
          where: { id: tontine.id },
          select: { status: true },
        }),
        tx.tontines_round.findUniqueOrThrow({ where: { id: roundId } }),
        tx.tontines_participation.findUnique({
          where: { id: participationId },
          include: { accounts_user: userSummary },
        }),
      ]);
      if (!acceptsPayments(freshTontine.status, round.status)) {
        throw new BadRequestException('La tontine n’est pas active.');
      }
      const late = round.status === RoundStatus.CLOSED;
      if (
        !participation ||
        participation.tontine_id !== tontine.id ||
        !takesPartIn(participation, round.number)
      ) {
        throw new BadRequestException('Ce membre ne participe pas à ce tour.');
      }
      if (late && round.beneficiary_id === participation.id) {
        throw new BadRequestException(
          'Ce tour est clôturé et sa cagnotte revenait à ce membre : il ne doit rien.',
        );
      }
      if (!collector && participation.user_id !== user.id) {
        throw new ForbiddenException(
          'Tu ne peux déclarer que ta propre cotisation.',
        );
      }

      const live = await tx.tontines_contribution.findMany({
        where: {
          round_id: round.id,
          participation_id: participation.id,
          status: {
            in: [ContributionStatus.PENDING, ContributionStatus.CONFIRMED],
          },
        },
        select: { amount: true, status: true },
      });
      if (live.some((c) => c.status === ContributionStatus.PENDING)) {
        throw new ConflictException(
          'Un versement de ce membre attend déjà une confirmation pour ce tour.',
        );
      }
      const remaining = new Prisma.Decimal(
        tontine.contribution_amount ?? 0,
      ).minus(sumAmounts(live));
      if (remaining.lte(0)) {
        throw new ConflictException('Ce membre a déjà tout payé pour ce tour.');
      }
      const amount = requested ?? remaining;
      if (amount.gt(remaining)) {
        throw new BadRequestException(
          `Il reste ${remaining.toFixed(2)} ${tontine.currency} à payer pour ce tour.`,
        );
      }

      // Son propre paiement reste toujours en attente, même pour l'organisateur.
      const confirmNow = collector && participation.user_id !== user.id;
      const now = new Date();

      let created;
      try {
        created = await tx.tontines_contribution.create({
          data: {
            round_id: round.id,
            participation_id: participation.id,
            amount,
            method,
            reference,
            paid_on: new Date(`${paidOn}T00:00:00Z`),
            status: confirmNow
              ? ContributionStatus.CONFIRMED
              : ContributionStatus.PENDING,
            recorded_by_id: user.id,
            recorded_at: now,
            reviewed_by_id: confirmNow ? user.id : null,
            reviewed_at: confirmNow ? now : null,
            rejection_reason: '',
          },
        });
      } catch (error) {
        if (
          error instanceof Prisma.PrismaClientKnownRequestError &&
          error.code === 'P2002'
        ) {
          throw new ConflictException(
            'Un versement de ce membre attend déjà une confirmation pour ce tour.',
          );
        }
        throw error;
      }

      const who = displayName(participation.accounts_user);
      const label = `${amount.toFixed(2)} ${tontine.currency}, tour ${round.number}${late ? ', en retard' : ''}`;
      await this.log(
        tx,
        tontine.id,
        user.id,
        'COTISATION_SAISIE',
        confirmNow
          ? `Cotisation de ${who} enregistrée et confirmée (${label}) via l'API.`
          : `${who} a déclaré sa cotisation (${label}) via l'API.`,
      );
      return {
        id: id(created.id),
        status: created.status,
        amount: money(created.amount),
      };
    });
  }

  /** Sinon le paiement de l'organisateur ne pourrait jamais être confirmé (voir can_review côté Django). */
  private async hasNoOtherCollector(
    tx: Prisma.TransactionClient,
    tontineId: bigint,
    userId: bigint,
  ): Promise<boolean> {
    const others = await tx.tontines_participation.count({
      where: {
        tontine_id: tontineId,
        user_id: { not: userId },
        role: ParticipationRole.COLLECTOR,
        status: ParticipationStatus.ACTIVE,
        // « ! » : membre sans compte, qui ne peut pas se connecter.
        accounts_user: { password: { not: { startsWith: '!' } } },
      },
    });
    return others === 0;
  }

  async reviewContribution(
    contributionId: bigint,
    user: AuthUser,
    approve: boolean,
    reason?: string,
  ) {
    const found = await this.prisma.tontines_contribution.findUnique({
      where: { id: contributionId },
      select: { round_id: true },
    });
    if (!found) {
      throw new NotFoundException('Cotisation introuvable.');
    }
    const { tontine, access } = await this.loadRound(found.round_id, user);
    if (!canCollect(access, user)) {
      throw new ForbiddenException(
        'Seul un collecteur peut confirmer ou rejeter une cotisation.',
      );
    }
    const cleanReason = (reason ?? '').toString().trim().slice(0, 255);
    if (!approve && !cleanReason) {
      throw new BadRequestException('Indique le motif du rejet (reason).');
    }

    return this.prisma.$transaction(async (tx) => {
      const contribution = await tx.tontines_contribution.findUniqueOrThrow({
        where: { id: contributionId },
        include: {
          tontines_participation: { include: { accounts_user: userSummary } },
          tontines_round: { select: { number: true } },
        },
      });
      if (
        contribution.tontines_participation.user_id === user.id &&
        !(
          isOrganizer(access, user) &&
          (await this.hasNoOtherCollector(tx, tontine.id, user.id))
        )
      ) {
        throw new BadRequestException(
          'On ne confirme pas son propre paiement : un autre collecteur doit le faire.',
        );
      }
      // Mise à jour conditionnelle : protège contre deux validations simultanées.
      const updated = await tx.tontines_contribution.updateMany({
        where: { id: contributionId, status: ContributionStatus.PENDING },
        data: {
          status: approve
            ? ContributionStatus.CONFIRMED
            : ContributionStatus.REJECTED,
          reviewed_by_id: user.id,
          reviewed_at: new Date(),
          rejection_reason: approve ? '' : cleanReason,
        },
      });
      if (updated.count === 0) {
        throw new ConflictException('Cette cotisation a déjà été traitée.');
      }
      const who = displayName(
        contribution.tontines_participation.accounts_user,
      );
      const number = contribution.tontines_round.number;
      await this.log(
        tx,
        tontine.id,
        user.id,
        approve ? 'COTISATION_CONFIRMEE' : 'COTISATION_REJETEE',
        approve
          ? `Cotisation de ${who} confirmée (tour ${number}) via l'API.`
          : `Cotisation de ${who} rejetée (tour ${number}) via l'API : ${cleanReason}`,
      );
      return {
        id: id(contribution.id),
        status: approve
          ? ContributionStatus.CONFIRMED
          : ContributionStatus.REJECTED,
      };
    });
  }
}
