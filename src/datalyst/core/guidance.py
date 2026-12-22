"""Spotting messages in which a user says how to answer."""

import re

# How to answer, as opposed to what to look up. Taking too much for guidance only
# costs a line in the prompt; missing some means not doing what the user said.
GUIDANCE = re.compile(
    r"[=*]|\b(use|using|take|refer to|instead of|rather than|based on|formula|"
    r"calculat\w*|comput\w*|deriv\w*|defin\w*|means|treat|count(ed)? as|"
    r"column|field|table|collection|"
    r"exclud\w*|includ\w*|ignor\w*|leave out|leaving out|skip|without|only count|"
    r"always|never|don'?t|do not|remember|forget|from now on|"
    r"(is|are|stored|found|kept|comes?) (in|from))\b",
    re.IGNORECASE,
)


def gives_guidance(text: str) -> bool:
    return bool(GUIDANCE.search(text))
