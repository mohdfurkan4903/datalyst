import streamlit as st

from ui.session import upload_limit_mb, voice_ready
from ui.speech import watch_microphone

FILE_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm", "parquet", "parq", "pq", "pdf"]
INPUT_HINT = "Ask, or attach a file with +"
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
    entry = st.chat_input(
        INPUT_HINT,
        accept_file="multiple",
        file_type=FILE_TYPES,
        max_upload_size=upload_limit_mb(),
        accept_audio=has_voice,
        disabled=locked,
    )
    if not entry:
        return None
    # Without voice the entry has no audio at all, and asking for it is an error.
    recording = entry.audio if has_voice else None
    return {
        "text": entry.text or None,
        "files": [(file.name, file.getvalue()) for file in entry.files],
        "said": None if recording is None else recording.getvalue(),
    }


def put_cursor_in_question_box(chat: dict) -> None:
    with st.container(key=f"ready-{len(chat['messages'])}"):
        st.html(_READY_TO_TYPE, unsafe_allow_javascript=True)
