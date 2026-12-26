import streamlit as st

from ui.session import upload_limit_mb, voice_ready
from ui.speech import watch_microphone
from ui.views.ask.current_chat import current_chat

FILE_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm", "parquet", "parq", "pq", "pdf"]
WRONG_TYPE = (
    "That file can't be read here. Attach CSV, Excel (.xlsx), Parquet or PDF files."
)
HINT = "Ask a question"
HINT_WITH_FILES = "Ask, or attach a file with +"
# A locked box loses the cursor. Give it back, unless the user has moved on to
# something else, or it would open a phone's keyboard over the answer.
_READY_TO_TYPE = """<script>
(() => {
  if (!window.matchMedia("(pointer: fine)").matches) return;
  let tries = 0;
  const timer = setInterval(() => {
    const box = document.querySelector('[data-testid="stChatInput"] textarea');
    const at = document.activeElement;
    const elsewhere = at && at.matches("input, textarea, button, a");
    if (elsewhere || ++tries > 20) clearInterval(timer);
    else if (box && !box.disabled) { box.focus(); clearInterval(timer); }
  }, 100);
})();
</script>"""


def question_box(locked: bool = False) -> dict | None:
    """What was asked: typed, spoken, attached, or a mix of them."""
    has_voice = voice_ready()
    if has_voice:
        watch_microphone()
    can_attach = current_chat()["can_attach"]
    entry = st.chat_input(
        HINT_WITH_FILES if can_attach else HINT,
        accept_file="multiple" if can_attach else False,
        file_type=FILE_TYPES,
        max_upload_size=upload_limit_mb(),
        accept_audio=has_voice,
        disabled=locked,
    )
    if not entry:
        return None
    if isinstance(entry, str):  # a box for text only
        return {"text": entry, "files": [], "said": None}
    # The entry has no audio without voice, and no files if none can be attached:
    # asking for them is an error.
    recording = entry.audio if has_voice else None
    files = entry.files if can_attach else []
    if not (entry.text or files or recording):
        # The browser sends an entry without the files of other types.
        st.warning(WRONG_TYPE)
        return None
    return {
        "text": entry.text or None,
        "files": [(file.name, file.getvalue()) for file in files],
        "said": None if recording is None else recording.getvalue(),
    }


def put_cursor_in_question_box(chat: dict) -> None:
    with st.container(key=f"ready-{len(chat['messages'])}"):
        st.html(_READY_TO_TYPE, unsafe_allow_javascript=True)
