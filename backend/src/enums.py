from enum import StrEnum


class Role(StrEnum):
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    READER = "reader"


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Verdict(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class WipeMethod(StrEnum):
    LEGACY = "legacy"
    NEW = "new"


class PairVerdict(StrEnum):
    NEW_DOMINANT = "new_dominant"
    MIXED = "mixed"
    UNDETERMINED = "undetermined"


class ProfileVerdict(StrEnum):
    NEW_DOMINANT = "new_dominant"
    NOT_CONFIRMED = "not_confirmed"
    NO_COMPLETE_PAIRS = "no_complete_pairs"


class TrialVerdict(StrEnum):
    NEW_DOMINANT = "new_dominant"
    NOT_CONFIRMED = "not_confirmed"
    PENDING = "pending"


class RolloutState(StrEnum):
    ISSUED = "issued"
    STARTED = "started"
    NEW_FINISHED = "new_finished"
    LEGACY_FINISHING = "legacy_finishing"
    LEGACY_FINISHED = "legacy_finished"
    CANCELLED = "cancelled"
