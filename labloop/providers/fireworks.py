"""Muse Spark Open via Fireworks; shares strict planning/accounting behavior."""

import json
from urllib.request import Request, build_opener

from .baseten import BasetenPlanner, MAX_RESPONSE_BYTES, NoRedirect
from .errors import ProviderFailure

MODEL = "accounts/fireworks/models/muse-spark-open"
ENDPOINT = "https://api.fireworks.ai/inference/v1/chat/completions"
PROVIDER_VERSION = "0.1.2"
# Non-streaming reasoning may take longer than the old 45-second socket wait.
# This changes waiting time only; it does not introduce retries or raise token caps.
REQUEST_TIMEOUT_SECONDS = 180


def http_transport(payload, api_key):
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    request = Request(ENDPOINT, data=data, headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key})
    with build_opener(NoRedirect()).open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ProviderFailure("Provider response exceeded the configured size limit.")
    return json.loads(body.decode("utf-8"))


class FireworksPlanner(BasetenPlanner):
    name = "fireworks"
    label = "Fireworks"
    model = MODEL
    endpoint = ENDPOINT
    adapter_version = PROVIDER_VERSION
    key_env = "FIREWORKS_API_KEY"
    # Meta's model card documents low for faster, shorter reasoning responses.
    # Record this explicitly rather than relying on a provider/model default.
    reasoning_effort = "low"

    def __init__(self, store=None, allow_paid=False, transport=None, api_key=None):
        super().__init__(store, allow_paid, transport or http_transport, api_key)
