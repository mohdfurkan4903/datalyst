from typing import Annotated

from fastapi import Depends, Request

FORM_ENCODING = "application/x-www-form-urlencoded"


async def _form(request: Request) -> dict[str, str]:
    # Only the plain form encoding: nothing here takes a file.
    encoding = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if encoding != FORM_ENCODING:
        return {}
    form = await request.form()
    return {name: value for name, value in form.items() if isinstance(value, str)}


Form = Annotated[dict[str, str], Depends(_form)]
