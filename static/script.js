// FabLens front-end: chat, Gemini connect modal, small form helpers. No external libraries.
document.addEventListener("DOMContentLoaded", () => {
  // ---------- busy state for normal forms ----------
  document.querySelectorAll("form:not(#composer):not(#connect-form)").forEach((form) => {
    form.addEventListener("submit", () => {
      const button = form.querySelector("button[data-busy]");
      if (button) { button.dataset.label = button.textContent; button.textContent = button.dataset.busy; button.disabled = true; }
    });
  });

  const chat = document.getElementById("chat");
  if (!chat) return;

  const csrf = chat.dataset.csrf;
  const scroller = document.getElementById("chat-scroll");
  const log = document.getElementById("chat-log");
  const intro = document.getElementById("chat-intro");
  const suggestions = document.getElementById("suggestions");
  const composer = document.getElementById("composer");
  const box = document.getElementById("question");
  const send = document.getElementById("send");
  const modal = document.getElementById("connect-modal");
  let connected = chat.dataset.connected === "1";
  let busy = false;

  const scrollDown = () => { scroller.scrollTop = scroller.scrollHeight; };
  const grow = () => { box.style.height = "auto"; box.style.height = Math.min(box.scrollHeight, 180) + "px"; };
  const escapeHtml = (text) => text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ---------- modal ----------
  const openModal = () => { modal.hidden = false; setTimeout(() => document.getElementById("api-key").focus(), 30); };
  const closeModal = () => { modal.hidden = true; };
  document.querySelectorAll("[data-open-modal]").forEach((b) => b.addEventListener("click", openModal));
  document.querySelectorAll("[data-close-modal]").forEach((b) => b.addEventListener("click", closeModal));
  modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modal.hidden) closeModal(); });

  const setConnected = (model) => {
    connected = true;
    chat.dataset.connected = "1";
    composer.classList.remove("locked");
    box.placeholder = "Ask about runs, variables, failures, missing values…";
    document.querySelectorAll("[data-open-modal]").forEach((b) => { b.textContent = "Change API key"; });
    closeModal();
    box.focus();
  };

  document.getElementById("connect-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = document.getElementById("connect-btn");
    const error = document.getElementById("connect-error");
    error.textContent = "";
    button.disabled = true; button.textContent = "Checking…";
    try {
      const response = await fetch(chat.dataset.connectUrl, {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ api_key: document.getElementById("api-key").value.trim() }),
      });
      const data = await response.json();
      if (data.ok) setConnected(data.model); else error.textContent = data.error || "Could not connect.";
    } catch (e) {
      error.textContent = "Network error. Is FabLens still running?";
    } finally {
      button.disabled = false; button.textContent = "Connect";
    }
  });

  // ---------- chat ----------
  document.querySelectorAll(".chip[data-question]").forEach((chip) => {
    chip.addEventListener("click", () => { box.value = chip.dataset.question; grow(); ask(); });
  });
  box.addEventListener("input", grow);
  box.addEventListener("focus", () => { if (!connected) openModal(); });
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); }
  });
  composer.addEventListener("submit", (e) => { e.preventDefault(); ask(); });

  async function ask() {
    if (!connected) { openModal(); return; }
    const question = box.value.trim();
    if (!question || busy) return;
    busy = true; send.disabled = true;
    intro.hidden = true; suggestions.hidden = true;
    const pending = document.createElement("article");
    pending.className = "msg thinking-msg";
    pending.innerHTML = `<div class="msg-q"><p>${escapeHtml(question)}</p></div>
      <div class="msg-a"><p class="label">Gemini is choosing tools and querying PostgreSQL<span class="dots"></span></p></div>`;
    log.appendChild(pending);
    box.value = ""; grow(); scrollDown();
    try {
      const response = await fetch(chat.dataset.askUrl, {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ question }),
      });
      const data = await response.json();
      if (data.html) { pending.outerHTML = data.html; }
      else { pending.querySelector(".msg-a").innerHTML = `<p class="answer error">${escapeHtml(data.error || "Something went wrong.")}</p>`; }
      if (data.needs_key) { connected = false; composer.classList.add("locked"); openModal(); }
    } catch (e) {
      pending.querySelector(".msg-a").innerHTML = `<p class="answer error">Network error. Is FabLens still running?</p>`;
    } finally {
      busy = false; send.disabled = false; scrollDown(); box.focus();
    }
  }

  grow();
  scrollDown();
});

window.addEventListener("pageshow", () => {
  document.querySelectorAll("button[data-label]").forEach((b) => { b.textContent = b.dataset.label; b.disabled = false; });
});
