const voice = {
  live: false,
  call: null,
  userText: "",
  assistantText: "",
};

function voiceStatus(text) {
  const node = document.getElementById("ask-voice-status");
  if (node) node.textContent = text || "";
}

function setTalkLabel(text, live) {
  const button = document.getElementById("ask-talk");
  if (button) {
    button.classList.toggle("live", Boolean(live));
    button.setAttribute("aria-pressed", live ? "true" : "false");
  }
  const stage = document.getElementById("voice-stage");
  if (stage) stage.classList.toggle("listening", Boolean(live));
  const end = document.getElementById("voice-end");
  if (end) end.textContent = live ? "End" : "Close";
  window.voiceLive = Boolean(live);
}

function showVoiceStage(open) {
  const stage = document.getElementById("voice-stage");
  if (stage) stage.hidden = !open;
}

function paintVoiceCaptions() {
  const user = document.getElementById("voice-user-line");
  const assistant = document.getElementById("voice-assistant-line");
  if (user) user.textContent = voice.userText || "";
  if (assistant) assistant.textContent = voice.assistantText || "";
}

function setVoiceLevel(level) {
  const orb = document.getElementById("voice-orb");
  if (!orb) return;
  const scale = 1 + Math.max(0, Math.min(1, Number(level) || 0)) * 0.28;
  orb.style.transform = `scale(${scale.toFixed(3)})`;
}

function pushUserSpeech(text) {
  const clean = String(text || "").trim();
  if (!clean) return;
  voice.userText = clean;
  paintVoiceCaptions();
}

function pushAssistantSpeech(text) {
  const clean = String(text || "").trim();
  if (!clean) return;
  if (voice.assistantText && clean.startsWith(voice.assistantText)) {
    voice.assistantText = clean;
  } else if (voice.assistantText && voice.assistantText.startsWith(clean)) {
    return;
  } else {
    voice.assistantText = voice.assistantText ? `${voice.assistantText} ${clean}`.trim() : clean;
  }
  paintVoiceCaptions();
}

function paintTranscript() {
  if (!voice.call || typeof voice.call.getTranscript !== "function") return;
  const lines = voice.call.getTranscript() || [];
  for (const line of lines) {
    if (line.removed || line.interim) continue;
    if (line.role === "user") pushUserSpeech(line.text);
    else pushAssistantSpeech(line.text);
  }
}

function stopVoice(keepStatus) {
  const call = voice.call;
  voice.live = false;
  voice.call = null;
  setTalkLabel("Talk", false);
  setVoiceLevel(0);
  if (!keepStatus) {
    voice.userText = "";
    voice.assistantText = "";
    paintVoiceCaptions();
    voiceStatus("");
    showVoiceStage(false);
  } else {
    const end = document.getElementById("voice-end");
    if (end) end.textContent = "Close";
  }
  if (call) call.stop().catch(() => {});
}

function voiceError(error, action) {
  const again = action || "Talk";
  const code = error && error.code;
  if (code === "microphone_denied") return `Allow the microphone for parramato.com, then tap ${again} again.`;
  if (code === "at_capacity") return "The voice desk is busy. Try again shortly.";
  if (code === "autoplay_blocked") return `The browser blocked the spoken reply. Tap ${again} again.`;
  if (code === "mint_failed") return "The voice desk could not start.";
  return (error && error.message) || "The voice desk could not continue.";
}

function microphoneMessage(error, action) {
  const again = action || "Talk";
  const name = error && error.name;
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "No microphone was found on this device.";
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return `The microphone is busy. Close other apps using it, then tap ${again} again.`;
  }
  if (error && error.code === "microphone_missing") {
    return "This browser cannot use the microphone.";
  }
  if (/iPhone|iPad|iPod/.test(navigator.userAgent)) {
    return `The iPhone did not open the microphone. Open Settings, tap Chrome, turn Microphone on, then reload this page and tap ${again}.`;
  }
  return `Allow the microphone for parramato.com, then tap ${again} again.`;
}

function spokenAudio() {
  let node = document.getElementById("ask-voice-audio");
  if (!node) {
    node = document.createElement("audio");
    node.id = "ask-voice-audio";
    node.autoplay = true;
    node.setAttribute("playsinline", "true");
    node.playsInline = true;
    node.style.display = "none";
    document.body.appendChild(node);
  }
  return node;
}

function unlockSpokenAudio() {
  spokenAudio();
  const node = document.createElement("audio");
  node.setAttribute("playsinline", "true");
  node.playsInline = true;
  node.muted = true;
  node.src = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAAB9AAACABAAZGF0YQAAAAA=";
  const play = node.play();
  if (play && typeof play.catch === "function") play.catch(() => {});
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return;
  if (!voice.audioCtx) voice.audioCtx = new AudioCtx();
  if (voice.audioCtx.state === "suspended") voice.audioCtx.resume().catch(() => {});
}

function requestMicrophone() {
  if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
    const err = new Error("This browser cannot use the microphone.");
    err.code = "microphone_missing";
    return Promise.reject(err);
  }
  return navigator.mediaDevices.getUserMedia({ audio: true, video: false });
}

function releaseMicrophone(stream) {
  if (!stream) return;
  stream.getTracks().forEach((track) => track.stop());
}

async function startVoice() {
  if (voice.live) {
    stopVoice();
    return;
  }
  const micReady = requestMicrophone();
  showVoiceStage(true);
  voice.userText = "";
  voice.assistantText = "";
  paintVoiceCaptions();
  setTalkLabel("Starting", false);
  const end = document.getElementById("voice-end");
  if (end) end.textContent = "End";
  if (!window.BolnaWebCall) {
    micReady.then(releaseMicrophone).catch(() => {});
    voiceStatus("The voice library did not load.");
    if (end) end.textContent = "Close";
    return;
  }
  voiceStatus("Allow the microphone, then speak.");
  let micStream = null;
  try {
    micStream = await micReady;
  } catch (error) {
    setTalkLabel("Talk", false);
    voiceStatus(microphoneMessage(error));
    if (end) end.textContent = "Close";
    return;
  }
  unlockSpokenAudio();
  const call = new BolnaWebCall({
    transcript: "final",
    audioElement: spokenAudio(),
    getSession: async () => {
      const res = await fetch("/api/bolna-session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const payload = await res.json().catch(() => ({}));
      if (!res.ok) {
        const err = new Error(payload.error || "The voice desk could not start.");
        err.code = res.status === 429 ? "at_capacity" : "mint_failed";
        throw err;
      }
      return payload;
    },
  });
  voice.call = call;
  voice.live = true;
  window.voiceLive = true;
  call.on("state-change", (state) => {
    if (state === "connecting" || state === "ringing") voiceStatus("Connecting.");
    if (state === "active") {
      setTalkLabel("End", true);
      voiceStatus("Listening. Speak in Assamese, Bengali, Hindi, or English.");
    }
    if (state === "ended" && voice.live) stopVoice();
  });
  call.on("call-start", () => {
    setTalkLabel("End", true);
    voiceStatus("Listening. Speak in Assamese, Bengali, Hindi, or English.");
  });
  call.on("transcript", () => paintTranscript());
  call.on("volume-level", (level) => setVoiceLevel(level));
  call.on("error", (error) => {
    const text = voiceError(error);
    stopVoice(true);
    voiceStatus(text);
  });
  call.on("call-end", ({ reason } = {}) => {
    if (!voice.live) return;
    stopVoice(reason === "failed");
    if (reason === "failed") {
      showVoiceStage(true);
      voiceStatus("The voice call ended before it connected.");
      const close = document.getElementById("voice-end");
      if (close) close.textContent = "Close";
    }
  });
  try {
    await call.start();
  } catch (error) {
    const text = voiceError(error);
    stopVoice(true);
    voiceStatus(text);
  } finally {
    releaseMicrophone(micStream);
  }
}

const talk = document.getElementById("ask-talk");
if (talk) talk.addEventListener("click", () => startVoice());

const voiceEnd = document.getElementById("voice-end");
if (voiceEnd) {
  voiceEnd.addEventListener("click", () => {
    if (voice.live) stopVoice();
    else {
      voiceStatus("");
      showVoiceStage(false);
    }
  });
}

const originalNew = document.getElementById("ask-new");
if (originalNew) {
  originalNew.addEventListener("click", () => {
    if (voice.live) stopVoice();
    else showVoiceStage(false);
  });
}

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const stage = document.getElementById("voice-stage");
  if (!stage || stage.hidden) return;
  if (voice.live) stopVoice();
  else {
    voiceStatus("");
    showVoiceStage(false);
  }
});
