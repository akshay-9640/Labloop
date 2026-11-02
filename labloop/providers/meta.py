"""Direct Meta Model API, Standard-mode Muse Spark (not Muse Spark Open)."""

import json
from urllib.request import Request, build_opener

from .baseten import BasetenPlanner, MAX_RESPONSE_BYTES, NoRedirect
from .errors import ProviderFailure

MODEL = "muse-spark-1.3"
ENDPOINT = "https://api.meta.ai/v1/chat/completions"
PROVIDER_VERSION = "0.1.0"


def http_transport(payload, api_key):
    request = Request(ENDPOINT, data=json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                      headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key})
    with build_opener(NoRedirect()).open(request, timeout=45) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ProviderFailure("Provider response exceeded the configured size limit.")
    return json.loads(body.decode("utf-8"))


class MetaPlanner(BasetenPlanner):
    name = "meta"
    label = "Meta"
    model = MODEL
    endpoint = ENDPOINT
    adapter_version = PROVIDER_VERSION
    key_env = "MODEL_API_KEY"
    # Meta's inspected Chat Completions schema documents auto. A plain text
    # completion remains invalid locally: we require a validated function call.
    tool_choice = "auto"

    def __init__(self, store=None, allow_paid=False, transport=None, api_key=None):
        super().__init__(store, allow_paid, transport or http_transport, api_key)
