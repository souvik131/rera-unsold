const leadThread = [];
const FIRST_LEAD_QUESTION = "What type of property is the customer interested in? A new flat, a resale home, resale commercial, a home for rent, commercial for rent, or land.";
let savedLeads = [];
let currentLead = null;

function leadFacts(lead) {
  if (!lead) return "";
  const rows = [
    ["Type", lead.property_label || lead.property_type],
    ["Bedrooms", lead.bhk ? `${lead.bhk} BHK` : ""],
    ["Budget", lead.budget],
    ["Locality", lead.locality],
    ["Move", lead.move],
    ["Payment", lead.finance],
    ["Site visit", lead.site_visit],
    ["Name", lead.name],
    ["Phone", lead.phone],
  ].filter((row) => row[1]);
  return rows.map((row) => `<p><strong>${escapeHtml(row[0])}</strong> ${escapeHtml(row[1])}</p>`).join("");
}

function paintLeadNow() {
  const host = document.getElementById("lead-now");
  if (!host) return;
  const facts = leadFacts(currentLead);
  host.innerHTML = facts ? `<div class="lead-card"><p><strong>This lead</strong></p>${facts}</div>` : "";
}

function paintLeadList() {
  const host = document.getElementById("lead-list");
  if (!host) return;
  if (!savedLeads.length) {
    host.innerHTML = `<p class="lead-empty">No saved leads yet.</p>`;
    return;
  }
  host.innerHTML = savedLeads.slice().reverse().map((lead) => {
    const title = lead.name || "Customer";
    return `<div class="lead-saved"><p><strong>${escapeHtml(title)}</strong></p><p>${escapeHtml(lead.summary || "")}</p><p>${escapeHtml(lead.phone || "")}</p></div>`;
  }).join("");
}

function paintLeadChat() {
  const log = document.getElementById("lead-log");
  if (!log) return;
  log.innerHTML = leadThread.map((message) => {
    if (message.role === "user") return `<div class="ask-msg user"><p>${escapeHtml(message.text)}</p></div>`;
    const now = message.pending ? `<p class="ask-now">Reading the answer.</p>` : "";
    const answer = message.text ? `<p>${escapeHtml(message.text)}</p>` : "";
    return `<div class="ask-msg assistant">${now}${answer}</div>`;
  }).join("");
  log.scrollTop = log.scrollHeight;
}

function startLeadChat() {
  leadThread.splice(0, leadThread.length);
  currentLead = null;
  leadThread.push({ role: "assistant", text: FIRST_LEAD_QUESTION, pending: false });
  paintLeadChat();
  paintLeadNow();
  const input = document.getElementById("lead-q");
  if (input) input.focus();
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

document.getElementById("lead-new").addEventListener("click", () => startLeadChat());

document.getElementById("lead-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.getElementById("lead-q");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  leadThread.push({ role: "user", text, pending: false });
  const reply = { role: "assistant", text: "", pending: true };
  leadThread.push(reply);
  paintLeadChat();
  const send = document.getElementById("lead-send");
  send.disabled = true;
  send.textContent = "Working";
  try {
    const res = await fetch("/api/qualify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages: leadThread.filter((message) => message !== reply).map((message) => ({
          role: message.role,
          text: message.text,
        })),
      }),
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(payload.error || "The lead could not be read. Please try again.");
    reply.pending = false;
    reply.text = payload.reply || "Please answer the next question.";
    currentLead = payload.lead || currentLead;
    if (payload.saved) {
      savedLeads.push(payload.saved);
      paintLeadList();
    }
  } catch (error) {
    reply.pending = false;
    reply.text = error.message;
  }
  paintLeadChat();
  paintLeadNow();
  send.disabled = false;
  send.textContent = "Send";
  input.focus();
});

startLeadChat();
loadSavedLeads();
