from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query

from src.cache import write_allowed
from src.enums import Role, WipeMethod
from src.errors import Problem
from src.schemas.trials import (
    ReadingInput,
    ReadingResult,
    RolloutIssueInput,
    RolloutOrderItem,
    RolloutRecheckInput,
    RolloutRecheckItem,
    RolloutStartInput,
    TrialCreate,
    TrialItem,
)
from src.security import current_user, require
from src.services import trials


trial_router = APIRouter(prefix="/cleaning-trials", tags=["Paired wipe trials"])
order_router = APIRouter(prefix="/rollout-orders", tags=["New-wipe rollout"])


@trial_router.post("", response_model=TrialItem, status_code=201)
def create_trial(data: TrialCreate, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"trial:{user['id']}", 20):
        raise Problem(429, "trial_limited", "Trial quota reached.")
    return trials.create_trial(data, user["id"])


@trial_router.get("", response_model=list[TrialItem])
def list_trials(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return trials.list_trials(limit, offset)


@trial_router.get("/{trial_id}", response_model=TrialItem)
def trial_detail(trial_id: UUID, _user=Depends(current_user)):
    return trials.get_trial(trial_id)


@trial_router.put("/{trial_id}/pairs/{pair_no}/readings/{side}", response_model=ReadingResult)
def record_reading(
    trial_id: UUID,
    pair_no: Annotated[int, Path(ge=1)],
    side: WipeMethod,
    data: ReadingInput,
    user=Depends(require(Role.ANALYST)),
):
    if not write_allowed(f"reading:{user['id']}", 60):
        raise Problem(429, "reading_limited", "Reading quota reached.")
    return trials.record_reading(trial_id, pair_no, side.value, data, user["id"])


@trial_router.get("/{trial_id}/reading-events")
def reading_events(trial_id: UUID, _user=Depends(current_user)):
    return {"trial_id": trial_id, "events": trials.reading_history(trial_id)}


@trial_router.post("/{trial_id}/rollout-orders", response_model=list[RolloutOrderItem], status_code=201)
def issue_rollout(
    trial_id: UUID,
    data: RolloutIssueInput,
    user=Depends(require(Role.REVIEWER)),
):
    if not write_allowed(f"rollout:{user['id']}", 20):
        raise Problem(429, "rollout_limited", "Rollout quota reached.")
    return trials.issue_rollout(trial_id, data, user["id"])


@trial_router.get("/{trial_id}/rollout-orders", response_model=list[RolloutOrderItem])
def list_rollout(trial_id: UUID, _user=Depends(current_user)):
    return trials.list_rollout(trial_id)


@order_router.get("/{order_id}", response_model=RolloutOrderItem)
def order_detail(order_id: UUID, _user=Depends(current_user)):
    return trials.order_detail(order_id)


@order_router.post("/{order_id}/start", response_model=RolloutOrderItem)
def start_order(order_id: UUID, data: RolloutStartInput, user=Depends(require(Role.ANALYST))):
    return trials.start_order(order_id, user["id"])


@order_router.post("/{order_id}/finish", response_model=RolloutOrderItem)
def finish_order(order_id: UUID, data: RolloutStartInput, user=Depends(require(Role.ANALYST))):
    return trials.finish_order(order_id, user["id"])


@order_router.post("/{order_id}/use-legacy", response_model=RolloutOrderItem)
def use_legacy(order_id: UUID, data: RolloutStartInput, user=Depends(require(Role.REVIEWER))):
    return trials.switch_order_to_legacy(order_id, user["id"])


@order_router.post("/{order_id}/rechecks", response_model=RolloutRecheckItem, status_code=201)
def add_recheck(order_id: UUID, data: RolloutRecheckInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"recheck:{user['id']}", 60):
        raise Problem(429, "recheck_limited", "Recheck quota reached.")
    return trials.add_recheck(order_id, data, user["id"])


@order_router.get("/{order_id}/rechecks")
def recheck_history(order_id: UUID, _user=Depends(current_user)):
    return trials.recheck_history(order_id)
