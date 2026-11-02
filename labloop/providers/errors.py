from urllib.error import HTTPError, URLError


def transport_error_label(provider_label, error):
    """Classify future failures without persisting exception text or URLs."""
    if isinstance(error, HTTPError) and type(error.code) is int:
        return provider_label + " HTTP %d" % error.code
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, TimeoutError):
        return provider_label + " request timed out"
    if isinstance(error, URLError):
        return provider_label + " connection failed"
    return provider_label + " request failed or timed out"


class ModelBudgetExceeded(RuntimeError):
    """No further request is allowed under this run's model limits."""


class ProviderFailure(RuntimeError):
    """A sanitized provider failure; no automatic paid retry is performed."""


class AuthenticationRejected(ProviderFailure):
    """An explicit HTTP 401 rejected authentication; generation was not accepted."""


class TransientProviderFailure(ProviderFailure):
    """An explicit HTTP 429/503; retry needs separate bounded authorization."""


def recorded_transient_failure(status, note):
    return status == "unknown" and note in {
        name + " HTTP %d; outcome unknown; no automatic retry." % code
        for name in ("Meta", "Fireworks", "Baseten") for code in (429, 503)
    }


class InvalidToolDecision(ProviderFailure):
    """A completed, metered response failed validation; no experiment ran."""


VALIDATION_CODES = {
    "Missing or truncated single completion": "missing_or_truncated_completion",
    "Expected exactly one function call": "expected_one_function_call",
    "Tool arguments must be JSON text": "arguments_not_json_text",
    "Tool arguments must be an object": "arguments_not_object",
    "Duplicate tool argument key": "duplicate_argument_key",
    "Nonfinite argument": "nonfinite_argument",
    "Evidence references must match visible observations/failures": "invalid_evidence_reference",
    "Invalid brief text": "invalid_brief_text",
    "Unexpected experiment arguments": "unexpected_arguments",
    "Invalid native control values": "invalid_controls",
    "Invalid stop decision": "invalid_stop_decision",
    "Unrecognized function": "unknown_function",
}


def validation_code(error):
    # Never persist arbitrary exception text, model output, or private reasoning.
    return VALIDATION_CODES.get(str(error), "invalid_tool_structure")


def recorded_validation_code(note):
    prefix = "Malformed or unsupported tool decision. Validation: "
    value = note[len(prefix):] if isinstance(note, str) and note.startswith(prefix) else ""
    return value if value in VALIDATION_CODES.values() else "invalid_tool_structure"


def recorded_auth_rejection(status, note):
    # Recognize only the exact transport-written note, including legacy rows.
    # Do not infer safe recovery from arbitrary model text or a timeout/403/5xx.
    return status == "unknown" and note in {
        name + " HTTP 401; outcome unknown; no automatic retry."
        for name in ("Meta", "Fireworks", "Baseten")
    }


class InvestigationStopped(RuntimeError):
    """The model requested termination, not a verified scientific success."""
