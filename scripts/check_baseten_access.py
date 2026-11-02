"""Private, read-only Baseten model-list diagnostic. Never requests generation."""

import getpass
import json
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from labloop.providers.baseten import MODEL, NoRedirect

MODELS_ENDPOINT = "https://inference.baseten.co/v1/models"
MAX_BYTES = 1024 * 1024


def error_category(body):
    """Return fixed labels only; never print an arbitrary provider message/key."""
    text = body.decode("utf-8", errors="replace").lower()
    if any(word in text for word in ("cloudflare", "just a moment", "error 1020", "error 1010")):
        return "A gateway/filter response was detected."
    if any(word in text for word in ("invalid api key", "invalid_api_key", "invalid authentication")):
        return "The response describes an invalid credential."
    if any(word in text for word in ("model access", "access to this model", "not authorized for", "not permitted")):
        return "The response describes an access restriction."
    return "No recognized error category; the status alone does not identify the cause."


def main():
    if not sys.stdin.isatty():
        print("Run in an interactive terminal for hidden key entry.", file=sys.stderr)
        return 2
    try:
        print("This sends one read-only GET to Baseten's model list. It does not request model generation.")
        print("It does not retry inference, read your campaign, or save the key.")
        secret = getpass.getpass("Paste the actual Baseten API key, then press Enter: ").strip()
        if (not secret or any(c.isspace() for c in secret) or secret.lower().startswith(("http://", "https://"))
                or secret.startswith(("\"", "'"))):
            print("Enter only the key value, without a link, Authorization prefix, spaces or surrounding quotes.", file=sys.stderr)
            return 2
        request = Request(MODELS_ENDPOINT, method="GET",
                          headers={"Authorization": "Bearer " + secret, "Accept": "application/json"})
        try:
            with build_opener(NoRedirect()).open(request, timeout=20) as response:
                body = response.read(MAX_BYTES + 1)
                code = response.status
        except HTTPError as error:
            print("Model-list HTTP status: " + str(error.code))
            print(error_category(error.read(8192)))
            print("A restricted hackathon key may not allow model listing. This result alone cannot establish inference access.")
            return 2
        if code != 200 or len(body) > MAX_BYTES:
            print("Unexpected or oversized model-list response; nothing was saved.")
            return 2
        payload = json.loads(body.decode("utf-8"))
        models = payload.get("data") if isinstance(payload, dict) else None
        print("Model-list HTTP status: 200")
        if not isinstance(models, list):
            print("Listing was accepted, but the response format was not recognized.")
        elif any(isinstance(m, dict) and m.get("id") == MODEL for m in models):
            print("The exact hackathon model is listed for this key: " + MODEL)
        else:
            print("The exact hackathon model is not in this listing. Baseten must confirm private grant access.")
        print("No generation was requested. The failed smoke run remains unchanged; no inference retry was made.")
        return 0
    except (OSError, ValueError, EOFError):
        print("The access check could not complete. No raw error body or key was saved.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
