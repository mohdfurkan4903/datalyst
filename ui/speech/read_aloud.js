(() => {
  const synth = window.speechSynthesis;
  if (!synth) return;
  synth.cancel();
  // One message at a time: nothing can be typed or said while an answer is read.
  // Asked of the browser again and again: it doesn't always say when it is done,
  // and the box can be drawn anew meanwhile.
  const lock = (on) => {
    for (const box of document.querySelectorAll('[data-testid="stChatInput"]')) {
      box.inert = on;
      box.style.opacity = on ? "0.5" : "";
    }
  };
  clearInterval(window.datalystReading);
  lock(false);
  const text = "TEXT_TO_READ";
  if (!text) return;
  const say = () => {
    const words = new SpeechSynthesisUtterance(text);
    const voices = synth.getVoices().filter((v) => v.lang.startsWith("en"));
    const local = voices.filter((v) => v.localService);
    words.voice = local.find((v) => v.default) || local[0] || voices[0] || null;
    words.lang = words.voice ? words.voice.lang : "en-US";
    synth.speak(words);
    window.datalystReading = setInterval(() => {
      const reading = synth.speaking || synth.pending;
      lock(reading);
      if (!reading) clearInterval(window.datalystReading);
    }, 200);
  };
  // Chrome loads its voices only after the first time they are asked for.
  if (synth.getVoices().length) say();
  else {
    let said = false;
    const once = () => { if (!said) { said = true; say(); } };
    synth.addEventListener("voiceschanged", once, { once: true });
    setTimeout(once, 700);
  }
})();
