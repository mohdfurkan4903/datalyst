import json
import re
from typing import Any

_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def read_json_object(text: str) -> dict[str, Any]:
    """The object in a model's reply, whatever is written around it. Raises ValueError
    with a reason the model can act on."""
    match = _JSON_OBJECT.search(text)
    if match is None:
        raise ValueError("no JSON object found")
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON ({e})") from e
