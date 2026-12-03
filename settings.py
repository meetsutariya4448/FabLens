"""Local Gemini connection settings, stored in the git-ignored .env file."""
import os
import re
from pathlib import Path

from dotenv import dotenv_values, set_key, unset_key

BASE = Path(__file__).resolve().parent
ENV_PATH = Path(os.environ.get("FABLENS_ENV", str(BASE / ".env")))
DEFAULT_MODEL = "gemini-2.5-flash"
KEY_URL = "https://aistudio.google.com/apikey"


def _values():
    values = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    return {k: v for k, v in values.items() if v}


def api_key():
    """Environment variable first, then the local .env file."""
    return os.environ.get("GEMINI_API_KEY") or _values().get("GEMINI_API_KEY")


def model():
    return os.environ.get("GEMINI_MODEL") or _values().get("GEMINI_MODEL") or DEFAULT_MODEL


def masked_key():
    key = api_key()
    return (key[:4] + "…" + key[-4:]) if key and len(key) > 10 else None


def save(key=None, model_name=None):
    ENV_PATH.touch(exist_ok=True)
    if key is not None:
        set_key(str(ENV_PATH), "GEMINI_API_KEY", key, quote_mode="never")
        os.environ.pop("GEMINI_API_KEY", None)
    if model_name is not None:
        set_key(str(ENV_PATH), "GEMINI_MODEL", model_name, quote_mode="never")
        os.environ.pop("GEMINI_MODEL", None)


def disconnect():
    if ENV_PATH.exists():
        unset_key(str(ENV_PATH), "GEMINI_API_KEY")
    os.environ.pop("GEMINI_API_KEY", None)


def available_models(key):
    """Ask Google which Gemini text models this key may call (also validates the key)."""
    from google import genai
    client = genai.Client(api_key=key)
    names = []
    for item in client.models.list():
        name = (item.name or "").removeprefix("models/")
        actions = getattr(item, "supported_actions", None) or []
        if not name.startswith("gemini") or "generateContent" not in actions:
            continue
        if re.search(r"image|tts|audio|live|embedding|robotics|computer-use|learnlm", name):
            continue
        names.append(name)
    return sorted(set(names))


def recommended_model(names):
    """Prefer the newest stable 'flash' model: fast, cheap and on the free tier."""
    if not names:
        return DEFAULT_MODEL

    def score(name):
        version = re.search(r"gemini-(\d+(?:\.\d+)?)", name)
        return (
            "flash" in name and "lite" not in name,
            not re.search(r"preview|exp|latest", name),
            float(version.group(1)) if version else 0.0,
            -len(name),
        )
    return max(names, key=score)
