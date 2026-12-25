const voice = {
  live: false,
  socket: null,
  capture: null,
  play: null,
  playTime: 0,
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

function downsample(input, fromRate, toRate) {
  if (fromRate === toRate) return input;
  const ratio = fromRate / toRate;
  const length = Math.max(1, Math.round(input.length / ratio));
  const output = new Float32Array(length);
  for (let i = 0; i < length; i += 1) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j += 1) sum += input[j];
    output[i] = sum / Math.max(1, end - start);
  }
  return output;
}

function floatToPcm16(float32) {
  const pcm = new Int16Array(float32.length);
  for (let i = 0; i < float32.length; i += 1) {
    const sample = Math.max(-1, Math.min(1, float32[i]));
    pcm[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
  }
  return pcm;
}

function playPcm(buffer) {
  if (!voice.play) return;
  const pcm = new Int16Array(buffer);
  const floats = new Float32Array(pcm.length);
  for (let i = 0; i < pcm.length; i += 1) floats[i] = pcm[i] / 0x8000;
  const node = voice.play.createBuffer(1, floats.length, 24000);
  node.copyToChannel(floats, 0);
  const source = voice.play.createBufferSource();
  source.buffer = node;
  source.connect(voice.play.destination);
  const now = voice.play.currentTime;
  if (voice.playTime < now) voice.playTime = now + 0.02;
  source.start(voice.playTime);
  voice.playTime += node.duration;
}

function stopPlayback() {
  if (!voice.play) return;
  voice.play.close().catch(() => {});
  voice.play = new AudioContext({ sampleRate: 24000 });
  voice.playTime = 0;
}

async function startCapture() {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
  });
  const context = new AudioContext();
  const source = context.createMediaStreamSource(stream);
  const processor = context.createScriptProcessor(4096, 1, 1);
  processor.onaudioprocess = (event) => {
    if (!voice.socket || voice.socket.readyState !== WebSocket.OPEN) return;
    const input = event.inputBuffer.getChannelData(0);
    const sampled = downsample(input, context.sampleRate, 16000);
    const pcm = floatToPcm16(sampled);
    voice.socket.send(pcm.buffer);
  };
  const mute = context.createGain();
  mute.gain.value = 0;
  source.connect(processor);
  processor.connect(mute);
  mute.connect(context.destination);
  voice.capture = { stream, context, processor, source, mute };
}

function stopCapture() {
  if (!voice.capture) return;
  voice.capture.processor.disconnect();
  voice.capture.source.disconnect();
  voice.capture.mute.disconnect();
  voice.capture.stream.getTracks().forEach((track) => track.stop());
  voice.capture.context.close().catch(() => {});
  voice.capture = null;
}

function stopVoice() {
  voice.live = false;
  stopCapture();
  if (voice.play) {
    voice.play.close().catch(() => {});
    voice.play = null;
  }
  if (voice.socket) {
    try {
      if (voice.socket.readyState === WebSocket.OPEN) {
        voice.socket.send(JSON.stringify({ type: "stop" }));
      }
      voice.socket.close();
    } catch (err) {}
    voice.socket = null;
  }
  if (voice.reply) {
    voice.reply.pending = false;
    rememberAsk();
  }
  voice.reply = null;
  voice.userText = "";
  voice.assistantText = "";
  setTalkLabel("Talk", false);
  voiceStatus("");
}

function handleVoiceEvent(event) {
  if (event.type === "ready") {
    voiceStatus("Listening. Speak in Assamese, Bengali, Hindi, or English.");
    setTalkLabel("End", true);
    return;
  }
  if (event.type === "status") {
    const reply = ensureVoiceReply();
    addStep(reply, event.text);
    paintAsk();
    voiceStatus(event.text);
    return;
  }
  if (event.type === "user") {
    pushUserSpeech(event.text);
    return;
  }
  if (event.type === "assistant") {
    pushAssistantSpeech(event.text);
    voiceStatus("Speaking.");
    return;
  }
  if (event.type === "picks") {
    const reply = ensureVoiceReply();
    reply.picks = event.picks || [];
    paintAsk();
    return;
  }
  if (event.type === "proposal" && event.proposal) {
    const reply = ensureVoiceReply();
    reply.proposals.push(event.proposal);
    paintAsk();
    return;
  }
  if (event.type === "interrupted") {
    stopPlayback();
    voiceStatus("Listening. Speak in Assamese, Bengali, Hindi, or English.");
    return;
  }
  if (event.type === "turn_complete") {
    if (voice.reply) {
      voice.reply.pending = false;
      rememberAsk();
    }
    voice.reply = null;
    voice.userText = "";
    voice.assistantText = "";
    voiceStatus("Listening. Speak in Assamese, Bengali, Hindi, or English.");
    return;
  }
  if (event.type === "error") {
    voiceStatus(event.text || "The voice desk could not continue.");
    stopVoice();
  }
}

async function startVoice() {
  if (voice.live) {
    stopVoice();
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    voiceStatus("This browser cannot use the microphone.");
    return;
  }
  setTalkLabel("Starting", false);
  voiceStatus("Allow the microphone, then speak.");
  try {
    await startCapture();
  } catch (err) {
    setTalkLabel("Talk", false);
    voiceStatus("The microphone was not allowed.");
    return;
  }
  voice.play = new AudioContext({ sampleRate: 24000 });
  voice.playTime = 0;
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${protocol}//${location.host}/api/voice`);
  socket.binaryType = "arraybuffer";
  voice.socket = socket;
  voice.live = true;
  socket.addEventListener("open", () => {
    socket.send(JSON.stringify({ type: "start", mode: "desk", rate: 16000, conversation: conversationId() }));
  });
  socket.addEventListener("message", (event) => {
    if (typeof event.data === "string") {
      try {
        handleVoiceEvent(JSON.parse(event.data));
      } catch (err) {}
      return;
    }
    playPcm(event.data);
  });
  socket.addEventListener("close", () => {
    if (voice.live) stopVoice();
  });
  socket.addEventListener("error", () => {
    voiceStatus("The voice desk could not connect.");
    stopVoice();
  });
}

const talk = document.getElementById("ask-talk");
if (talk) talk.addEventListener("click", () => startVoice());

const originalNew = document.getElementById("ask-new");
if (originalNew) {
  originalNew.addEventListener("click", () => {
    if (voice.live) stopVoice();
  });
}
