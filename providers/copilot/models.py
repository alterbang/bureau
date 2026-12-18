"""Richieste e tipi di errore comuni alle due implementazioni Copilot."""

from bureau.core.providers import (
    RewindOperationUncertain,
    RewindSessionBusy,
    SdkChatRequest,
    StatisticsSessionBusy,
    UnsupportedRewindSession,
    nonnegative_number,
    valid_session_id,
)


# Undocumented internal runtime flags: without HYDRAFUSION_PLAN_V2, Fusion
# tiers fail with "no executable constituent".
COPILOT_AUTO_TIER_FLAGS = {"DYNAMIC_AUTO_TIERS": True, "HYDRAFUSION_PLAN_V2": True}
AUTO_TIER_CACHE_SECONDS = 600


def auto_tier_applies(request):
    return request.model == "auto" and request.auto_tier is not None
