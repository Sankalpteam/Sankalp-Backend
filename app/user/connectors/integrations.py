from __future__ import annotations

import base64
import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.user.plugins.inbuilt.github.routes import router as github_router
from app.capabilities.connectors.integrations import (
    probe_integration,
)
from app.capabilities.connectors.store import create_oauth_state
from secrets import token_urlsafe
from app.server.security.errors import provider_failure

router = APIRouter(prefix="/integrations", tags=["integrations"])
router.include_router(github_router)


class IntegrationProbeRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=256)


@router.post("/{integration_id}/probe")
async def integration_probe(integration_id: str, request: IntegrationProbeRequest) -> dict[str, object]:
    try:
        return await probe_integration(request.user_id, integration_id)
    except ValueError as exc:
        # "Not connected" is the answer to the question, not a failure to answer it.
        #
        # This raised 400, and the Plugins screen catches an error and shows "Status unknown" - which
        # is indistinguishable from a provider it could not reach. So an account with GitHub and Zoho
        # already linked saw "Connect" on both, because the probe for a linked account and the probe
        # for a broken one produced the same thing: an error.
        if "not connected" in str(exc).lower():
            return {
                "integration": integration_id,
                "user_id": request.user_id.strip(),
                "connected": False,
            }
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise provider_failure("integration provider", exc) from exc
    except RuntimeError as exc:
        raise provider_failure("integration", exc, status_code=503) from exc


