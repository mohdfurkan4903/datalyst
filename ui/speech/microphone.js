(() => {
  // The question box and the recorder don't say why they can't record: only the
  // browser's own answer tells.
  const show = (text) => {
    document.getElementById("datalyst-mic")?.remove();
    const note = document.createElement("div");
    note.id = "datalyst-mic";
    note.setAttribute("role", "alert");
    note.textContent = text;
    note.style.cssText = "position:fixed;left:50%;bottom:7rem;z-index:1000000;" +
      "transform:translateX(-50%);max-width:min(30rem,90vw);padding:.75rem 1rem;" +
      "border-radius:.5rem;background:#7f1d1d;color:#fff;font-size:.9rem;" +
      "box-shadow:0 4px 16px rgba(0,0,0,.3)";
    document.body.append(note);
    setTimeout(() => note.remove(), 9000);
  };
  const REFUSED = "The microphone is blocked. Allow it for this site in the " +
    "browser's address bar, and for the browser in the computer's privacy settings.";
  const why = (error) => ({
    NotAllowedError: REFUSED,
    SecurityError: REFUSED,
    NotFoundError: "No microphone was found. Connect one and try again.",
    NotReadableError: "The microphone is in use by another app, or not working.",
  })[error?.name] || "The microphone could not be started.";
  // On the prototype: Safari drops what is set on navigator.mediaDevices itself.
  const devices = window.MediaDevices?.prototype;
  if (devices && !devices.datalystWatched) {
    devices.datalystWatched = true;
    const start = devices.getUserMedia;
    devices.getUserMedia = async function (wanted) {
      try {
        return await start.call(this, wanted);
      } catch (error) {
        if (wanted?.audio) show(why(error));
        throw error;
      }
    };
  }
  if (!window.datalystMicClicks) {
    window.datalystMicClicks = true;
    document.addEventListener("click", async (event) => {
      const buttons = '[data-testid="stChatInputMicButton"], ' +
        '[data-testid="stAudioInputActionButton"]';
      if (!event.target.closest?.(buttons)) return;
      if (!navigator.mediaDevices) {
        show("Browsers only record on a secure (https) address. Ask an admin.");
        return;
      }
      try {
        const state = await navigator.permissions.query({ name: "microphone" });
        if (state.state === "denied") show(REFUSED);
      } catch { /* this browser can't be asked; recording itself will tell */ }
    }, true);
  }
})();
