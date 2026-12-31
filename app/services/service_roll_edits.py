# Changing a roll, one transaction per action with the roll locked: an edit
# (values read by the receiving rules, the edit policy deciding which fields
# the caller may touch, the roll's number kept unique, old and new values in
# the audit log), and write-off and restore (admin, with a reason, through the
# state machine). Every action checks the version the screen read, so two
# people can't overwrite each other, and returns the roll as it now is.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_ROLL_EDIT,
    ACTION_ROLL_FOUND,
    ACTION_ROLL_RESTORE,
    ACTION_ROLL_WRITE_OFF,
    AuditEntity,
)
from app.constants.const_inward import (
    FILM_FIELD,
    PROBLEM_ROLL_RECEIVED,
    ROLL_NO_FIELD,
    SCALE_WEIGHT_FIELD,
    TREATMENT_FIELD,
    FieldKind,
)
from app.constants.const_roll_edits import (
    CLOSED_ROLL_ADMIN_ONLY,
    MILL_ROLL_NO_FIELD,
    REASON_REQUIRED,
    REASON_SUFFIX,
    REASON_WITH_NOTE,
    ROLL_EDITED_SUMMARY,
    ROLL_FOUND_SUMMARY,
    ROLL_RESTORED_SUMMARY,
    ROLL_WRITTEN_OFF_SUMMARY,
    WRITE_OFF_NOTE_REQUIRED,
    WRITE_OFF_REASON_OTHER,
    WRITE_OFF_REASON_UNKNOWN,
)
from app.constants.const_rolls import ROLL_NOT_FOUND, MovementType, RollNumberMode, WeighStage
from app.constants.const_settings import SETTING_WRITE_OFF_REASONS
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, FieldProblem, ResourceNotFound, ValidationError
from app.core.errors.http import Forbidden
from app.models.model_inwards import Roll
from app.pkg.utils.time import nowUtc
from app.repositories.repo_inward_rolls import ReceivedLookup
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_masters import FilmOut, TreatmentOut
from app.schemas.schema_rolls import (
    RollDetailOut,
    RollRestoreIn,
    RollUpdateIn,
    RollWriteOffIn,
    WriteOffReasonsOut,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_masters import NamedServiceInf
from app.services.service_roll_fields import (
    FieldReader,
    FieldRules,
    MasterCatalogs,
    loadCatalogs,
)
from app.services.service_roll_state import (
    EditRules,
    RollEditPolicy,
    RollMove,
    RollStateMachine,
    labelOf,
    ruleOf,
)
from app.services.service_rolls import RollServiceInf
from app.services.service_settings import SettingsServiceInf

# The fields whose values come from the master lists.
MASTER_FIELDS = frozenset({FILM_FIELD, TREATMENT_FIELD})
# The scale-weight facts that are set or cleared together (a database rule).
WEIGHED_FIELDS = ("scaleWeighedAt", "scaleWeighedBy", "scaleWeighedStage")


@dataclass(frozen=True)
class RollEditServiceDependencies:
    session: AsyncSession
    rolls: RollRepositoryInf
    reads: RollServiceInf
    films: NamedServiceInf[FilmOut]
    treatments: NamedServiceInf[TreatmentOut]
    settings: SettingsServiceInf
    audit: AuditServiceInf
    machine: RollStateMachine
    policy: RollEditPolicy


@dataclass(frozen=True)
class RollChange:
    rollId: int
    body: RollUpdateIn


@dataclass(frozen=True)
class RollWriteOff:
    rollId: int
    body: RollWriteOffIn


# Bring a roll back into stock: a written-off roll (restore) or a missing
# one (found).
@dataclass(frozen=True)
class RollRestore:
    rollId: int
    body: RollRestoreIn
    move: MovementType = MovementType.RESTORE


# A status move to make and record, and the audit summary describing it.
@dataclass(frozen=True)
class MoveRequest:
    context: AuthContext
    roll: Roll
    move: RollMove
    summary: str


class RollEditServiceInf(ABC):
    @abstractmethod
    async def writeOffReasons(self) -> WriteOffReasonsOut: ...

    @abstractmethod
    async def editRoll(self, context: AuthContext, change: RollChange) -> RollDetailOut: ...

    @abstractmethod
    async def writeOff(self, context: AuthContext, request: RollWriteOff) -> RollDetailOut: ...

    @abstractmethod
    async def restore(self, context: AuthContext, request: RollRestore) -> RollDetailOut: ...

    # The roll, locked until the caller's transaction ends.
    @abstractmethod
    async def lockedRoll(self, rollId: int) -> Roll: ...

    # Move a locked roll, inside the caller's transaction, and audit it.
    @abstractmethod
    async def moveRoll(self, request: MoveRequest) -> None: ...


class RollEditService(RollEditServiceInf):
    def __init__(self, deps: RollEditServiceDependencies) -> None:
        self.session = deps.session
        self.rolls = deps.rolls
        self.reads = deps.reads
        self.films = deps.films
        self.treatments = deps.treatments
        self.settings = deps.settings
        self.audit = deps.audit
        self.machine = deps.machine
        self.policy = deps.policy

    async def writeOffReasons(self) -> WriteOffReasonsOut:
        async with transaction(self.session):
            reasons = await self.settings.getTextList(SETTING_WRITE_OFF_REASONS)
        return WriteOffReasonsOut(
            reasons=reasons, noteRequiredFor=[reason for reason in reasons if needsNote(reason)]
        )

    # Change the sent fields. Values equal to the current ones are ignored, so
    # nothing is saved (and the version stays) when nothing differs. Raises
    # ResourceNotFound, Forbidden (a closed roll without EDIT_CLOSED_ROLLS),
    # ConflictError (stale version) and ValidationError (every bad field in
    # data.errors).
    async def editRoll(self, context: AuthContext, change: RollChange) -> RollDetailOut:
        body = change.body
        async with transaction(self.session):
            roll = await self.lockedRoll(change.rollId)
            # A stale screen first: the roll may have been closed by someone else since.
            ConflictError.ensureCurrent(roll.version, body.version)
            rules = self.policy.editRules(roll, context)
            if rules is None:
                raise Forbidden(CLOSED_ROLL_ADMIN_ONLY)
            values = body.fieldValues()
            ensureEditable(rules, values)
            reason = reasonFor(body.reason, rules)
            updates = await self.readUpdates(roll, values)
            if updates:
                await self.ensureNumberFree(roll, updates)
                await self.saveEdit(EditRecord(context, roll, updates, reason))
        return await self.reads.getRoll(context, change.rollId)

    # Raises ResourceNotFound, ConflictError (stale version) and
    # ValidationError (reason not in the list, note missing for "Other", or a
    # roll that can't be written off from its status).
    async def writeOff(self, context: AuthContext, request: RollWriteOff) -> RollDetailOut:
        body = request.body
        async with transaction(self.session):
            roll = await self.lockedRoll(request.rollId)
            ConflictError.ensureCurrent(roll.version, body.version)
            reasons = await self.settings.getTextList(SETTING_WRITE_OFF_REASONS)
            reason = writeOffReasonOf(body, reasons)
            summary = ROLL_WRITTEN_OFF_SUMMARY.format(rollNo=roll.rollNo, reason=reason)
            move = RollMove(type=MovementType.WRITE_OFF, userId=context.userId, reason=reason)
            await self.moveRoll(MoveRequest(context, roll, move, summary))
        return await self.reads.getRoll(context, request.rollId)

    # Raises ResourceNotFound, ConflictError and ValidationError (not written
    # off, or not missing).
    async def restore(self, context: AuthContext, request: RollRestore) -> RollDetailOut:
        body = request.body
        async with transaction(self.session):
            roll = await self.lockedRoll(request.rollId)
            ConflictError.ensureCurrent(roll.version, body.version)
            summary = RESTORE_SUMMARIES[request.move].format(rollNo=roll.rollNo, reason=body.reason)
            move = RollMove(type=request.move, userId=context.userId, reason=body.reason)
            await self.moveRoll(MoveRequest(context, roll, move, summary))
        return await self.reads.getRoll(context, request.rollId)

    # The roll, locked until the transaction ends. Raises ResourceNotFound.
    async def lockedRoll(self, rollId: int) -> Roll:
        roll = await self.rolls.get(rollId, forUpdate=True)
        if roll is None:
            raise ResourceNotFound(ROLL_NOT_FOUND)
        return roll

    # The sent values read by the receiving rules: key -> the new value, for
    # the values that differ from the roll's. A film or treatment no longer in
    # use may stay as it is, but can't be chosen. Raises ValidationError.
    async def readUpdates(self, roll: Roll, values: dict[str, str | None]) -> dict[str, Any]:
        reader = FieldReader(await self.fieldRules(roll, values))
        updates: dict[str, Any] = {}
        problems: list[FieldProblem] = []
        for key, text in values.items():
            rule = ruleOf(key)
            reading = reader.readField(rule, text)
            current = getattr(roll, key)
            if reading.problem is not None:
                if not (key in MASTER_FIELDS and reading.value == current):
                    problems.append(FieldProblem(key, reading.problem))
                continue
            value = reading.number if rule.kind == FieldKind.NUMBER else reading.value
            if value != current:
                updates[key] = value
        if problems:
            raise ValidationError.ofFields(problems)
        return updates

    # The master lists are read only when a film or treatment is being changed.
    async def fieldRules(self, roll: Roll, values: dict[str, str | None]) -> FieldRules:
        catalogs = MasterCatalogs(films={}, treatments={})
        if MASTER_FIELDS & values.keys():
            catalogs = await loadCatalogs(self.films, self.treatments)
        mode = RollNumberMode(roll.rollNoSource)
        return FieldRules(mode=mode, catalogs=catalogs, readsDitto=False)

    # A new roll number (or mill number) must not be held by another roll, by
    # the same rules as receiving. Raises ValidationError naming its inward.
    async def ensureNumberFree(self, roll: Roll, updates: dict[str, Any]) -> None:
        for key in (ROLL_NO_FIELD, MILL_ROLL_NO_FIELD):
            number = updates.get(key)
            if number is None:
                continue
            detail = await self.rolls.detail(roll.id)
            lookup = ReceivedLookup(
                supplierId=detail.inward.supplierId if detail else None,
                mode=RollNumberMode(roll.rollNoSource),
                keys={await self.rolls.codeKey(number)},
                excludeRollId=roll.id,
            )
            holder = await self.rolls.numberHolder(lookup)
            if holder is not None:
                reason = PROBLEM_ROLL_RECEIVED.format(inwardNo=holder)
                raise ValidationError.ofField(key, reason)

    # Write the new values, bump the version and record old and new values.
    async def saveEdit(self, record: "EditRecord") -> None:
        context, roll = record.context, record.roll
        old = {key: getattr(roll, key) for key in record.updates}
        for key, value in record.updates.items():
            setattr(roll, key, value)
        if SCALE_WEIGHT_FIELD in record.updates:
            markWeighed(roll, context.userId)
        roll.version += 1
        await self.rolls.reload(roll)
        summary = ROLL_EDITED_SUMMARY.format(
            rollNo=roll.rollNo, fields=", ".join(labelOf(key) for key in record.updates)
        )
        if record.reason is not None:
            summary += REASON_SUFFIX.format(reason=record.reason)
        entry = AuditEntry(
            action=ACTION_ROLL_EDIT,
            entityType=AuditEntity.ROLL,
            entityId=roll.id,
            summary=summary,
            changes=changedFields(old, record.updates),
            reason=record.reason,
        )
        await self.audit.record(context.actor(), entry)

    # Move the roll through the state machine, save the movement, bump the
    # version and record it. Raises ValidationError when the move isn't allowed.
    async def moveRoll(self, request: MoveRequest) -> None:
        roll = request.roll
        movement = self.machine.move(roll, request.move)
        await self.rolls.addMovement(movement)
        roll.version += 1
        await self.rolls.reload(roll)
        entry = AuditEntry(
            action=MOVE_ACTIONS[request.move.type],
            entityType=AuditEntity.ROLL,
            entityId=roll.id,
            summary=request.summary,
            reason=request.move.reason,
        )
        await self.audit.record(request.context.actor(), entry)


# The audit action of each move made on roll details.
MOVE_ACTIONS = MappingProxyType(
    {
        MovementType.WRITE_OFF: ACTION_ROLL_WRITE_OFF,
        MovementType.RESTORE: ACTION_ROLL_RESTORE,
        MovementType.FOUND: ACTION_ROLL_FOUND,
    }
)
RESTORE_SUMMARIES = MappingProxyType(
    {MovementType.RESTORE: ROLL_RESTORED_SUMMARY, MovementType.FOUND: ROLL_FOUND_SUMMARY}
)


# An edit to save: who, which roll, the new values and the reason given
# (None when none was needed).
@dataclass(frozen=True)
class EditRecord:
    context: AuthContext
    roll: Roll
    updates: dict[str, Any]
    reason: str | None


# Raises ValidationError naming every sent field the rules don't let the
# caller change, with why.
def ensureEditable(rules: EditRules, values: dict[str, str | None]) -> None:
    problems = [FieldProblem(key, rules.locked[key]) for key in values if key in rules.locked]
    if problems:
        raise ValidationError.ofFields(problems)


# The reason given, or None when none is needed. Raises ValidationError when
# the rules need one and none was given.
def reasonFor(reason: str | None, rules: EditRules) -> str | None:
    if not rules.reasonRequired:
        return None
    if not reason:
        raise ValidationError.ofField("reason", REASON_REQUIRED)
    return reason


# A new scale weight was taken now by this user (where, if it had been
# weighed before, stays); a cleared one clears who and when too.
def markWeighed(roll: Roll, userId: int) -> None:
    if roll.scaleWeightKg is None:
        for key in WEIGHED_FIELDS:
            setattr(roll, key, None)
        return
    roll.scaleWeighedAt = nowUtc()
    roll.scaleWeighedBy = userId
    roll.scaleWeighedStage = roll.scaleWeighedStage or WeighStage.RECEIPT.value


def needsNote(reason: str) -> bool:
    return reason.strip().casefold() == WRITE_OFF_REASON_OTHER.casefold()


# The reason as the setting spells it, with the note after it when one was
# given. Raises ValidationError when the reason isn't in the list, or a note
# is needed and missing.
def writeOffReasonOf(body: RollWriteOffIn, reasons: list[str]) -> str:
    wanted = body.reason.strip().casefold()
    reason = next((item.strip() for item in reasons if item.strip().casefold() == wanted), None)
    if reason is None:
        raise ValidationError.ofField("reason", WRITE_OFF_REASON_UNKNOWN)
    if not body.note:
        if needsNote(reason):
            raise ValidationError.ofField("note", WRITE_OFF_NOTE_REQUIRED)
        return reason
    return REASON_WITH_NOTE.format(reason=reason, note=body.note)
