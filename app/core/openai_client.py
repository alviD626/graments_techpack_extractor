# from openai import OpenAI
# from app.core.config import OPENAI_API_KEY

# client = OpenAI(api_key=OPENAI_API_KEY)


import os
from openai import OpenAI

from app.core.config import OPENAI_API_KEY


def _get_key() -> str:
    key = os.getenv("OPENAI_API_KEY") or OPENAI_API_KEY
    if not key or not str(key).strip():
        raise RuntimeError("OPENAI_API_KEY is missing (env var or app.core.config).")
    return str(key).strip()


client = OpenAI(api_key=_get_key())
