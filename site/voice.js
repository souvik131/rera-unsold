const voice = {
  live: false,
  call: null,
  userText: "",
  assistantText: "",
  reply: null,
};

function voiceStatus(text) {
  const node = document.getElementById("ask-voice-status");
  if (node) node.textContent = text || "";
}

function setTalkLabel(text, live) {
  const button = document.getElementById("ask-talk");
  if (!button) return;
  button.textContent = text;
  button.classList.toggle("live", Boolean(live));
  button.setAttribute("aria-pressed", live ? "true" : "false");
  const ask = document.getElementById("ask");
  if (ask) ask.classList.toggle("live", Boolean(live));
}

function ensureVoiceReply() {
  if (voice.reply && voice.reply.pending) return voice.reply;
  voice.reply = {
    role: "assistant",
    text: "",
    picks: [],
    proposals: [],
    steps: [],
    pending: true,
  };
  askThread.push(voice.reply);
  return voice.reply;
}

function pushUserSpeech(text) {
  const clean = String(text || "").trim();
  if (!clean) return;
  if (voice.userText && clean.startsWith(voice.userText)) {
    const last = [...askThread].reverse().find((message) => message.role === "user");
    if (last) last.text = clean;
    voice.userText = clean;
    paintAsk();
    return;
  }
  voice.userText = clean;
  askThread.push({ role: "user", text: clean, picks: [], proposals: [], steps: [], pending: false });
  voice.reply = null;
  paintAsk();
}

function pushAssistantSpeech(text) {
  const clean = String(text || "").trim();
  if (!clean) return;
  const reply = ensureVoiceReply();
  if (voice.assistantText && clean.startsWith(voice.assistantText)) {
    voice.assistantText = clean;
  } else if (voice.assistantText && voice.assistantText.startsWith(clean)) {
    return;
  } else {
    voice.assistantText = voice.assistantText ? `${voice.assistantText} ${clean}`.trim() : clean;
  }
  reply.text = voice.assistantText;
  paintAsk();
}

function paintTranscript() {
  if (!voice.call || typeof voice.call.getTranscript !== "function") return;
  const lines = voice.call.getTranscript() || [];
  for (const line of lines) {
    if (line.removed || line.interim) continue;
    if (line.role === "user") pushUserSpeech(line.text);
    else pushAssistantSpeech(line.text);
  }
  rememberAsk();
}

function stopVoice(keepStatus) {
  const call = voice.call;
  voice.live = false;
  voice.call = null;
  if (voice.reply) voice.reply.pending = false;
  voice.reply = null;
  voice.userText = "";
  voice.assistantText = "";
  setTalkLabel("Talk", false);
  if (!keepStatus) voiceStatus("");
  paintAsk();
  rememberAsk();
  if (call) call.stop().catch(() => {});
}

function voiceError(error) {
  const code = error && error.code;
  if (code === "microphone_denied") return "Allow the microphone for parramato.com, then tap Talk again.";
  if (code === "at_capacity") return "The voice desk is busy. Try again shortly.";
  if (code === "autoplay_blocked") return "The browser blocked the spoken reply. Tap Talk again.";
  if (code === "mint_failed") return "The voice desk could not start.";
  return (error && error.message) || "The voice desk could not continue.";
}

function microphoneMessage(error) {
  const name = error && error.name;
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "No microphone was found on this device.";
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return "The microphone is busy. Close other apps using it, then tap Talk again.";
  }
  if (error && error.code === "microphone_missing") {
    return "This browser cannot use the microphone.";
  }
  if (/iPhone|iPad|iPod/.test(navigator.userAgent)) {
    return "The iPhone did not open the microphone. Open Settings, tap Chrome, turn Microphone on, then reload this page and tap Talk.";
  }
  return "Allow the microphone for parramato.com, then tap Talk again.";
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
  if (!window.BolnaWebCall) {
    micReady.then(releaseMicrophone).catch(() => {});
    voiceStatus("The voice library did not load.");
    return;
  }
  setTalkLabel("Starting", false);
  voiceStatus("Allow the microphone, then speak.");
  let micStream = null;
  try {
    micStream = await micReady;
  } catch (error) {
    setTalkLabel("Talk", false);
    voiceStatus(microphoneMessage(error));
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
  call.on("error", (error) => {
    const text = voiceError(error);
    stopVoice(true);
    voiceStatus(text);
  });
  call.on("call-end", ({ reason } = {}) => {
    if (!voice.live) return;
    stopVoice(reason === "failed");
    if (reason === "failed") voiceStatus("The voice call ended before it connected.");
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

const originalNew = document.getElementById("ask-new");
if (originalNew) {
  originalNew.addEventListener("click", () => {
    if (voice.live) stopVoice();
  });
}
