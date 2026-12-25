const leadVoice = {
  live: false,
  call: null,
  userText: "",
  assistantText: "",
  saved: false,
};
let savedLeads = [];
let leadView = "active";

function leadPhone(lead) {
  const digits = String((lead && lead.phone) || "").replace(/\D/g, "");
  if (digits.length === 12 && digits.startsWith("91")) return digits.slice(2);
  return digits.length === 10 ? digits : "";
}

function leadCall(lead) {
  const phone = leadPhone(lead);
  if (phone) {
    return `<a class="call-btn" href="tel:+91${escapeHtml(phone)}" title="Call" aria-label="Call customer">${phoneIcon(false)}</a>`;
  }
  return `<span class="call-btn muted" title="No number yet" aria-label="No number yet">${phoneIcon(true)}</span>`;
}

function leadFacts(lead) {
  if (!lead) return "";
  const rows = [
    ["Language", lead.language_label || lead.language],
    ["Property", lead.use_label || lead.use || lead.property_label],
    ["Looking to", lead.deal_label || lead.deal],
    ["Location", lead.locality],
    ["Size", lead.size || (lead.bhk ? `${lead.bhk} BHK` : "")],
    ["Budget", lead.budget],
    ["Phone", lead.phone],
  ].filter((row) => row[1]);
  if (rows.length) {
    return rows.map((row) => `<p><strong>${escapeHtml(row[0])}</strong> ${escapeHtml(row[1])}</p>`).join("");
  }
  return lead.summary ? `<p>${escapeHtml(lead.summary)}</p>` : "";
}

function visibleLeads() {
  return savedLeads.filter((lead) => leadView === "archived" ? lead.archived : !lead.archived);
}

function paintLeadTabs() {
  document.querySelectorAll("#lead-tabs [data-lead-view]").forEach((button) => {
    button.setAttribute("aria-pressed", button.dataset.leadView === leadView ? "true" : "false");
  });
  const add = document.getElementById("lead-add");
  if (add) add.hidden = leadView === "archived";
}

function paintLeadList() {
  const host = document.getElementById("lead-list");
  if (!host) return;
  paintLeadTabs();
  const rows = visibleLeads();
  if (!rows.length) {
    host.innerHTML = `<p class="lead-empty">${leadView === "archived" ? "No archived leads." : "No saved leads yet."}</p>`;
    return;
  }
  host.innerHTML = rows.map((lead) => {
    const title = leadPhone(lead) || lead.name || "Customer";
    const when = lead.at ? `<p class="lead-when">${escapeHtml(lead.at.replace("T", " ").replace("+00:00", " UTC"))}</p>` : "";
    const archive = lead.archived
      ? `<button type="button" class="archive-btn" data-lead-archive="${escapeHtml(lead.id)}" data-archived="0">Unarchive</button>`
      : `<button type="button" class="archive-btn" data-lead-archive="${escapeHtml(lead.id)}" data-archived="1">Archive</button>`;
    return `<div class="lead-saved"><div>${`<p><strong>${escapeHtml(title)}</strong></p>`}${leadFacts(lead)}${when}${archive}</div>${leadCall(lead)}</div>`;
  }).join("");
}

function leadFormError(text) {
  const node = document.getElementById("lead-form-error");
  if (!node) return;
  node.hidden = !text;
  node.textContent = text || "";
}

function showLeadForm(open) {
  const form = document.getElementById("lead-form");
  if (!form) return;
  form.hidden = !open;
  leadFormError("");
  if (open) form.querySelector("[name=language]")?.focus();
}

async function saveBrokerLead(form) {
  const data = Object.fromEntries(new FormData(form).entries());
  if (data.use === "residential" && !String(data.size || "").trim()) {
    leadFormError("What area, size, or BHK does the customer want?");
    return;
  }
  const res = await fetch("/api/leads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    leadFormError(payload.error || "The lead could not be saved.");
    return;
  }
  form.reset();
  showLeadForm(false);
  leadView = "active";
  await loadSavedLeads();
}

async function setLeadArchived(id, archived) {
  const res = await fetch("/api/leads/archive", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, archived }),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    alert(payload.error || (archived ? "The lead could not be archived." : "The lead could not be unarchived."));
    return;
  }
  leadView = archived ? "archived" : "active";
  await loadSavedLeads();
}

function leadStatus(text) {
  const node = document.getElementById("lead-voice-status");
  if (node) node.textContent = text || "";
}

function paintLeadCaptions() {
  const user = document.getElementById("lead-user-line");
  const assistant = document.getElementById("lead-assistant-line");
  if (user) user.textContent = leadVoice.userText || "";
  if (assistant) assistant.textContent = leadVoice.assistantText || "";
}

function setLeadLevel(level) {
  const orb = document.getElementById("lead-orb");
  if (!orb) return;
  const scale = 1 + Math.max(0, Math.min(1, Number(level) || 0)) * 0.28;
  orb.style.transform = `scale(${scale.toFixed(3)})`;
}

function setLeadTalk(live) {
  const button = document.getElementById("lead-talk");
  const stage = document.querySelector(".lead-voice");
  if (button) button.textContent = live ? "End" : "Start";
  if (stage) stage.classList.toggle("listening", Boolean(live));
  window.leadVoiceLive = Boolean(live);
}

function leadTranscript() {
  if (!leadVoice.call || typeof leadVoice.call.getTranscript !== "function") return [];
  return (leadVoice.call.getTranscript() || [])
    .filter((line) => line && !line.removed && !line.interim && line.text)
    .map((line) => ({
      role: line.role === "user" ? "user" : "assistant",
      text: String(line.text || "").trim(),
    }));
}

function paintLeadTranscript() {
  const lines = leadTranscript();
  for (const line of lines) {
    if (line.role === "user") leadVoice.userText = line.text;
    else leadVoice.assistantText = line.text;
  }
  paintLeadCaptions();
}

async function loadSavedLeads() {
  try {
    const res = await fetch("/api/leads", { cache: "no-store" });
    const payload = res.ok ? await res.json() : { leads: [] };
    savedLeads = Array.isArray(payload.leads) ? payload.leads : [];
  } catch (err) {
    savedLeads = [];
  }
  paintLeadList();
}

async function finishLeadFromSpeech() {
  const messages = leadTranscript();
  if (!messages.some((message) => message.role === "user")) return;
  try {
    const res = await fetch("/api/qualify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages }),
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) return;
    if (payload.saved) {
      leadVoice.saved = true;
      await loadSavedLeads();
      leadStatus("Lead saved. Open Leads to call the customer.");
    }
  } catch (err) {}
}

function stopLeadVoice(keepStatus) {
  const call = leadVoice.call;
  const hadSpeech = Boolean(leadVoice.userText || leadTranscript().length);
  leadVoice.live = false;
  leadVoice.call = null;
  setLeadTalk(false);
  setLeadLevel(0);
  if (!keepStatus) leadStatus(hadSpeech ? "Saving the lead if the answers are complete." : "Tap Start, allow the microphone, and speak with the customer.");
  if (call) call.stop().catch(() => {});
  if (hadSpeech) finishLeadFromSpeech();
}

async function startLeadVoice() {
  if (leadVoice.live) {
    stopLeadVoice();
    return;
  }
  if (window.voiceLive && typeof stopVoice === "function") stopVoice();
  const micReady = requestMicrophone();
  leadVoice.userText = "";
  leadVoice.assistantText = "";
  leadVoice.saved = false;
  paintLeadCaptions();
  setLeadTalk(false);
  leadStatus("Allow the microphone, then speak.");
  if (!window.BolnaWebCall) {
    micReady.then(releaseMicrophone).catch(() => {});
    leadStatus("The voice library did not load.");
    return;
  }
  let micStream = null;
  try {
    micStream = await micReady;
  } catch (error) {
    leadStatus(microphoneMessage(error, "Start"));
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
        body: JSON.stringify({ mode: "qualify" }),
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
  leadVoice.call = call;
  leadVoice.live = true;
  setLeadTalk(true);
  call.on("state-change", (state) => {
    if (state === "connecting" || state === "ringing") leadStatus("Connecting.");
    if (state === "active") leadStatus("Listening. Speak in Assamese, Bengali, Hindi, or English.");
    if (state === "ended" && leadVoice.live) stopLeadVoice();
  });
  call.on("call-start", () => {
    setLeadTalk(true);
    leadStatus("Listening. Speak in Assamese, Bengali, Hindi, or English.");
  });
  call.on("transcript", () => paintLeadTranscript());
  call.on("volume-level", (level) => setLeadLevel(level));
  call.on("error", (error) => {
    const text = voiceError(error, "Start");
    stopLeadVoice(true);
    leadStatus(text);
  });
  call.on("call-end", ({ reason } = {}) => {
    if (!leadVoice.live) return;
    stopLeadVoice(reason === "failed");
    if (reason === "failed") leadStatus("The voice call ended before it connected.");
  });
  try {
    await call.start();
  } catch (error) {
    stopLeadVoice(true);
    leadStatus(voiceError(error, "Start"));
  } finally {
    releaseMicrophone(micStream);
  }
}

const leadTalk = document.getElementById("lead-talk");
if (leadTalk) leadTalk.addEventListener("click", () => startLeadVoice());

const leadAdd = document.getElementById("lead-add");
if (leadAdd) leadAdd.addEventListener("click", () => showLeadForm(true));

const leadCancel = document.getElementById("lead-cancel");
if (leadCancel) leadCancel.addEventListener("click", () => showLeadForm(false));

const leadForm = document.getElementById("lead-form");
if (leadForm) {
  leadForm.addEventListener("submit", (event) => {
    event.preventDefault();
    saveBrokerLead(leadForm);
  });
}

const leadTabs = document.getElementById("lead-tabs");
if (leadTabs) {
  leadTabs.addEventListener("click", (event) => {
    const button = event.target.closest("[data-lead-view]");
    if (!button) return;
    leadView = button.dataset.leadView;
    paintLeadList();
  });
}

const leadList = document.getElementById("lead-list");
if (leadList) {
  leadList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-lead-archive]");
    if (!button) return;
    setLeadArchived(button.dataset.leadArchive, button.dataset.archived === "1");
  });
}

loadSavedLeads();
