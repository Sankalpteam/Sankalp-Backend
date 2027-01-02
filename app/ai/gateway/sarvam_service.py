"""Compatibility re-export for the Sarvam client.

The client now lives in :mod:`app.ai.models.sarvam.client`. This module keeps
the old import path working by pointing at that module object, so monkeypatches
and imports on ``app.ai.gateway.sarvam_service`` act on the same names.
"""

from __future__ import annotations

import sys

from app.ai.models.sarvam import client as _client

sys.modules[__name__] = _client
