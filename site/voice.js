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
  if (code === "microphone_denied") return "The microphone was not allowed.";
  if (code === "at_capacity") return "The voice desk is busy. Try again shortly.";
  if (code === "autoplay_blocked") return "The browser blocked the spoken reply. Tap Talk again.";
  if (code === "mint_failed") return "The voice desk could not start.";
  return (error && error.message) || "The voice desk could not continue.";
}

async function startVoice() {
  if (voice.live) {
    stopVoice();
    return;
  }
  if (!window.BolnaWebCall) {
    voiceStatus("The voice library did not load.");
    return;
  }
  setTalkLabel("Starting", false);
  voiceStatus("Allow the microphone, then speak.");
  const call = new BolnaWebCall({
    transcript: "final",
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
