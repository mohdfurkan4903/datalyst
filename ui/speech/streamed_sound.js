// Plays a sound (WAV, one channel, 16 bits) while the rest of it still arrives, so the
// first word comes at once. `ask` starts the request; `finished` fails when the sound
// can't be had or played to its end.
window.datalystPlayStream = (ask) => {
  const HEADER_LENGTH = 44;
  const LONGEST_WAIT = 3;
  const request = new AbortController();
  let audio = null;
  let isStopped = false;
  let isReading = true;

  const joined = (first, second) => {
    const both = new Uint8Array(first.length + second.length);
    both.set(first);
    both.set(second, first.length);
    return both;
  };

  // Else an iPhone set to silent stays silent. Not kept: it would block recording.
  const setSession = (type) => {
    if (navigator.audioSession) navigator.audioSession.type = type;
  };

  const open = async (header) => {
    const format = new DataView(header.buffer, header.byteOffset, HEADER_LENGTH);
    if (format.getUint32(0) !== 0x52494646) throw new Error("Not a sound");  // "RIFF"
    setSession("playback");
    audio = new AudioContext({ sampleRate: format.getUint32(24, true) });
    // A browser that doesn't allow sound yet leaves this waiting for ever.
    await Promise.race([audio.resume(), new Promise((go) => setTimeout(go, 500))]);
    if (audio.state !== "running") throw new Error("Sound is not allowed");
  };

  const close = () => {
    isReading = false;
    request.abort();
    setSession("auto");
    if (audio && audio.state !== "closed") audio.close();
  };

  const schedule = (samples, startsAt) => {
    const piece = audio.createBuffer(1, samples.length / 2, audio.sampleRate);
    const values = piece.getChannelData(0);
    const view = new DataView(samples.buffer, samples.byteOffset, samples.length);
    for (let i = 0; i < values.length; i++) values[i] = view.getInt16(2 * i, true) / 32768;
    const source = audio.createBufferSource();
    source.buffer = piece;
    source.connect(audio.destination);
    source.start(startsAt);
    return new Promise((ended) => { source.onended = ended; });
  };

  const play = async () => {
    const reply = await ask(request.signal);
    if (!reply.ok) throw new Error(`Status ${reply.status}`);
    const parts = reply.body.getReader();
    let waiting = new Uint8Array(0);
    let secondsToCollect = 0.1;
    let endsAt = 0;
    let lastPiece = null;
    for (let isAll = false; !isAll;) {
      const { done, value } = await parts.read();
      isAll = done;
      if (value) waiting = joined(waiting, value);
      if (!audio) {
        if (waiting.length < HEADER_LENGTH) continue;
        await open(waiting);
        waiting = waiting.slice(HEADER_LENGTH);
      }
      if (isStopped) return;
      const samples = waiting.subarray(0, waiting.length - (waiting.length % 2));
      const isSilent = endsAt <= audio.currentTime;
      const seconds = samples.length / 2 / audio.sampleRate;
      if (!samples.length || (isSilent && !isAll && seconds < secondsToCollect)) continue;
      if (isSilent) {
        // A voice slower than speech: collect more each time, for fewer pauses.
        secondsToCollect = Math.min(secondsToCollect * 3, LONGEST_WAIT);
        endsAt = audio.currentTime + 0.02;
      }
      lastPiece = schedule(samples, endsAt);
      endsAt += seconds;
      waiting = waiting.slice(samples.length);
    }
    if (!lastPiece) throw new Error("No sound came");
    await lastPiece;
    isReading = false;
    // Headphones are a little behind: closing now would cut off the last word.
    await new Promise((go) => setTimeout(go, 500));
  };

  return {
    finished: play().finally(close),
    isReading: () => isReading && (!audio || audio.state === "running"),
    stop: () => {
      isStopped = true;
      close();
    },
  };
};
