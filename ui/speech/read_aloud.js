(() => {
  const synth = window.speechSynthesis;
  // One message at a time: nothing can be typed or said while an answer is read.
  // Asked of the browser again and again: it doesn't always say when it is done,
  // and the box can be drawn anew meanwhile.
  const lock = (on) => {
    for (const box of document.querySelectorAll('[data-testid="stChatInput"]')) {
      box.inert = on;
      box.style.opacity = on ? "0.5" : "";
    }
  };
  const lockWhile = (isReading) => {
    clearInterval(window.datalystReading);
    window.datalystReading = setInterval(() => {
      const reading = isReading();
      lock(reading);
      if (!reading) clearInterval(window.datalystReading);
    }, 200);
  };

  // Stop what is being read.
  const before = window.datalystSound;
  window.datalystSound = null;
  if (before) before.pause();
  if (synth) synth.cancel();
  clearInterval(window.datalystReading);
  lock(false);

  const text = "TEXT_TO_READ";
  const recording = "SOUND_TO_PLAY";
  if (!text) return;

  const sayWithBrowser = () => {
    if (!synth) return;
    const say = () => {
      const words = new SpeechSynthesisUtterance(text);
      const voices = synth.getVoices().filter((v) => v.lang.startsWith("en"));
      const local = voices.filter((v) => v.localService);
      words.voice = local.find((v) => v.default) || local[0] || voices[0] || null;
      words.lang = words.voice ? words.voice.lang : "en-US";
      synth.speak(words);
      lockWhile(() => synth.speaking || synth.pending);
    };
    // Chrome loads its voices only after the first time they are asked for.
    if (synth.getVoices().length) say();
    else {
      let said = false;
      const once = () => { if (!said) { said = true; say(); } };
      synth.addEventListener("voiceschanged", once, { once: true });
      setTimeout(once, 700);
    }
  };

  if (!recording) return sayWithBrowser();
  const sound = new Audio(`data:audio/wav;base64,${recording}`);
  window.datalystSound = sound;
  lockWhile(() => window.datalystSound === sound && !sound.paused && !sound.ended);
  sound.play().catch(() => {
    // It can't be played here. Unless it was stopped, the browser reads it.
    if (window.datalystSound !== sound) return;
    window.datalystSound = null;
    sayWithBrowser();
  });
})();
