"""Private local provider setup. Imports and status never read key values."""

import copy
import getpass
import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROVIDERS = ("fireworks", "meta", "baseten")
KEY_ENVS = {"meta": "MODEL_API_KEY", "baseten": "BASETEN_API_KEY", "fireworks": "FIREWORKS_API_KEY"}
DEFAULTS = {
    "schema": "labloop.providers/1",
    "routing_order": list(PROVIDERS),
    "providers": {
        "meta": {"allowance_usd": "150", "enabled": True},
        "baseten": {"allowance_usd": "100", "enabled": False, "note": "Held after the saved HTTP 403; access review needed."},
        "fireworks": {"allowance_usd": "100", "enabled": True},
    },
    "modal": {"allowance_usd": "30", "period": "monthly", "kind": "compute", "execution_connected": False},
}


def private_root(root=None):
    return Path(root) if root is not None else PROJECT_ROOT / ".local"


def ensure_private(root):
    root = Path(root)
    if root.is_symlink():
        raise ValueError("Private provider storage must not be a symlink.")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(str(root), 0o700)


def private_write(path, body):
    path = Path(path)
    ensure_private(path.parent)
    if path.is_symlink():
        raise ValueError("Private provider files must not be symlinks.")
    temporary = path.with_name(path.name + ".tmp-" + os.urandom(8).hex())
    try:
        descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(body)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def load_settings(root=None):
    path = private_root(root) / "providers.json"
    if not path.exists():
        return copy.deepcopy(DEFAULTS)
    if path.is_symlink():
        raise ValueError("Provider settings must not be a symlink.")
    value = json.loads(path.read_text(encoding="utf-8"))
    from decimal import Decimal, InvalidOperation
    try:
        if not isinstance(value, dict):
            raise ValueError("Provider settings must be an object.")
        if value.get("schema") != DEFAULTS["schema"] or sorted(value["routing_order"]) != sorted(PROVIDERS):
            raise ValueError("Unsupported provider settings schema/order.")
        for name in PROVIDERS:
            config = value["providers"][name]
            amount = Decimal(str(config["allowance_usd"]))
            if not amount.is_finite() or amount < 0 or type(config["enabled"]) is not bool:
                raise ValueError("Invalid provider allowance or enabled flag.")
        if value.get("modal") != DEFAULTS["modal"]:
            raise ValueError("Modal is registered as separate monthly compute; its executor is not connected.")
    except (KeyError, TypeError, InvalidOperation):
        raise ValueError("Invalid provider settings.") from None
    return value


def save_settings(value, root=None):
    root = private_root(root)
    private_write(root / "providers.json", json.dumps(value, indent=2, allow_nan=False) + "\n")


def key_path(name, root=None):
    if name not in PROVIDERS:
        raise ValueError("Unknown inference provider.")
    return private_root(root) / "keys" / (name + ".key")


def has_key(name, root=None):
    path = key_path(name, root)
    return KEY_ENVS[name] in os.environ or (path.is_file() and not path.is_symlink())


def read_key(name, root=None):
    # Called only at explicit paid dispatch. No key values in status or reports.
    secret = os.environ.get(KEY_ENVS[name])
    if secret:
        return secret
    path = key_path(name, root)
    if path.is_symlink() or path.parent.is_symlink() or private_root(root).is_symlink():
        raise ValueError("Private key storage must not contain symlinks.")
    if not path.is_file():
        raise ValueError("No key configured for " + name + "; run providers setup privately.")
    if path.stat().st_mode & 0o077:
        raise ValueError("Private key permissions are too broad; rerun providers setup with --replace.")
    return path.read_text(encoding="utf-8").strip()


def setup(names=PROVIDERS, root=None, replace=False):
    root = private_root(root)
    config = load_settings(root)
    print("Keys will be stored privately under .local/keys with owner-only permissions, excluded from Git and handoffs.")
    print("This setup makes no API requests. Blank input skips a provider.")
    for name in names:
        if key_path(name, root).is_file() and not key_path(name, root).is_symlink() and not replace:
            print(name + ": already configured; kept existing key.")
            continue
        secret = (os.environ.get(KEY_ENVS[name]) if not replace else None) or getpass.getpass(name.title() + " API key (hidden; Enter to skip): ")
        secret = secret.strip()
        if not secret:
            continue
        if (any(c.isspace() for c in secret) or secret.lower().startswith(("http://", "https://"))
                or secret.startswith(("\"", "'"))):
            raise ValueError("Paste only a key value, without a link, prefix, spaces or quotes.")
        ensure_private(root)
        private_write(key_path(name, root), secret)
        print(name + ": key saved privately; access is not yet verified.")
    save_settings(config, root)
    print("Modal is tracked separately as $30/month compute; its execution adapter is not connected.")
