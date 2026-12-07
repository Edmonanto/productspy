"""/users — the current user's profile, subscription and free trial."""
from fastapi import APIRouter, BackgroundTasks, Depends, Request

from .. import funnel, meta_capi, owner_notify, repository, trial
from ..auth import CurrentUser, current_user
from ..schemas import Me, Trial

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=Me)
async def get_me(request: Request, background: BackgroundTasks,
                 user: CurrentUser = Depends(current_user)) -> Me:
    # The dashboard calls this on every page load, so a brand-new account's
    # free trial starts here (no-op for existing accounts).
    if await repository.ensure_subscription(user.id, user.email):
        await funnel.record("account_created", user_id=user.id, lang=user.locale)
        background.add_task(owner_notify.notify_signup, user.email, user.name, user.locale)
        # Tell Meta about the signup from here too: the browser Pixel only runs
        # for visitors who accepted the cookie banner. Same event_id as the
        # browser's CompleteRegistration, so Meta counts it once.
        if meta_capi.enabled() and request.headers.get("x-ps-consent") != "denied":
            background.add_task(meta_capi.send, meta_capi.build_event(
                "CompleteRegistration", event_id=f"reg_{user.id}",
                ip=meta_capi.client_ip(request), user_agent=request.headers.get("user-agent"),
                email=user.email, user_id=user.id, fbc=meta_capi.clean_fbc(request.headers.get("x-ps-fbc")),
                url="https://productspy.pro/dashboard", custom={"content_name": "free_trial"},
            ))
    subscription, provider = await repository.subscription(user.id)
    subscription = subscription.model_copy(update={"provider": provider})
    row = await repository.subscription_row(user.id)
    return Me(
        id=user.id,
        email=user.email,
        name=user.name,
        avatar_url=user.avatar_url,
        subscription=subscription,
        trial=Trial(**trial.trial_info(row)),
    )
