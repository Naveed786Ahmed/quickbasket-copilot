/* QuickBasket Customer Support — Vanilla JS Client (W1-W8)
 * Communicates exclusively with same-origin FastAPI endpoints.
 * Stores auth token in sessionStorage only. Zero secrets or external calls.
 */
(function () {
  "use strict";

  const SESSION_KEY = "qb_customer_session";
  const TICKETS_POLL_MS = 15000;
  const REQUEST_TIMEOUT_MS = 30000;
  const HANDOVER_MESSAGE = "I want to talk to a real person";

  const STATUS_LABELS = {
    open: "Open",
    in_progress: "In Progress",
    waiting_on_customer: "Waiting on You",
    resolved: "Resolved",
    closed: "Closed",
  };

  const state = {
    token: null,
    customerId: null,
    customerName: null,
    chatId: null,
    view: "chat",
    messages: [],
    tickets: [],
    isSending: false,
    pollTimer: null,
  };

  const el = {
    loginView: document.getElementById("login-view"),
    loginForm: document.getElementById("login-form"),
    loginError: document.getElementById("login-error"),
    loginSubmit: document.getElementById("login-submit"),
    loginBtnLabel: document.querySelector("#login-submit .btn-label"),
    loginSpinner: document.querySelector("#login-submit .btn-spinner"),
    customerIdInput: document.getElementById("customer-id-input"),
    last4Input: document.getElementById("last4-input"),

    appShell: document.getElementById("app-shell"),
    sidebar: document.getElementById("sidebar"),
    sidebarBackdrop: document.getElementById("sidebar-backdrop"),
    sidebarClose: document.getElementById("sidebar-close"),
    menuToggleButtons: document.querySelectorAll(".menu-toggle-btn"),

    newChatBtn: document.getElementById("new-chat-btn"),
    navChat: document.getElementById("nav-chat"),
    navTickets: document.getElementById("nav-tickets"),
    ticketsBadge: document.getElementById("tickets-badge"),
    accountAvatar: document.getElementById("account-avatar"),
    accountName: document.getElementById("account-name"),
    accountId: document.getElementById("account-id"),
    logoutBtn: document.getElementById("logout-btn"),

    chatView: document.getElementById("chat-view"),
    chatThreadLabel: document.getElementById("chat-thread-label"),
    handoverBtn: document.getElementById("handover-btn"),
    chatScroll: document.getElementById("chat-scroll"),
    welcomeState: document.getElementById("welcome-state"),
    welcomeHeading: document.getElementById("welcome-heading"),
    messagesList: document.getElementById("messages-list"),
    typingIndicator: document.getElementById("typing-indicator"),
    promptChips: document.querySelectorAll(".prompt-chip"),

    chatForm: document.getElementById("chat-form"),
    chatInput: document.getElementById("chat-input"),
    sendBtn: document.getElementById("send-btn"),

    ticketsView: document.getElementById("tickets-view"),
    ticketsUpdated: document.getElementById("tickets-updated"),
    refreshTicketsBtn: document.getElementById("refresh-tickets-btn"),
    ticketsError: document.getElementById("tickets-error"),
    ticketsLoading: document.getElementById("tickets-loading"),
    ticketsEmpty: document.getElementById("tickets-empty"),
    ticketsList: document.getElementById("tickets-list"),
    emptyToChatBtn: document.getElementById("empty-to-chat-btn"),
  };

  function generateChatId() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return "chat-" + window.crypto.randomUUID();
    }
    const rand = Math.random().toString(36).slice(2, 10);
    return "chat-" + Date.now() + "-" + rand;
  }

  function formatTime(date) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function getInitials(name, fallbackId) {
    const clean = String(name || "").trim();
    if (!clean) {
      return String(fallbackId || "C").slice(0, 2).toUpperCase();
    }
    const parts = clean.split(/\s+/);
    const first = parts[0] ? parts[0][0] : "";
    const second = parts.length > 1 && parts[parts.length - 1] ? parts[parts.length - 1][0] : "";
    return (first + second).toUpperCase() || "C";
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatInlineMarkdown(escapedLine) {
    return escapedLine
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  function renderSafeRichText(container, rawText) {
    const text = String(rawText || "").replace(/\r\n/g, "\n");
    const blocks = text.split(/\n{2,}/);
    const htmlParts = [];

    for (const block of blocks) {
      const trimmed = block.trim();
      if (!trimmed) continue;
      const lines = trimmed.split("\n");
      const allBullets = lines.every((line) => /^\s*[-*]\s+/.test(line));
      if (allBullets) {
        const items = lines.map((line) => {
          const content = line.replace(/^\s*[-*]\s+/, "");
          return "<li>" + formatInlineMarkdown(escapeHtml(content)) + "</li>";
        });
        htmlParts.push("<ul>" + items.join("") + "</ul>");
      } else {
        const formatted = lines
          .map((line) => formatInlineMarkdown(escapeHtml(line)))
          .join("<br />");
        htmlParts.push("<p>" + formatted + "</p>");
      }
    }

    container.innerHTML = htmlParts.length ? htmlParts.join("") : "<p></p>";
  }

  function formatStatus(status) {
    const key = String(status || "open").toLowerCase();
    return STATUS_LABELS[key] || key.replace(/_/g, " ");
  }

  function statusClass(status) {
    const key = String(status || "open").toLowerCase();
    if (key in STATUS_LABELS) return "status-" + key;
    return "status-open";
  }

  function saveSession() {
    try {
      sessionStorage.setItem(
        SESSION_KEY,
        JSON.stringify({
          token: state.token,
          customerId: state.customerId,
          customerName: state.customerName,
        })
      );
    } catch (_err) {
      // sessionStorage may be blocked in strict private mode; continue in memory.
    }
  }

  function clearSessionStorage() {
    try {
      sessionStorage.removeItem(SESSION_KEY);
    } catch (_err) {
      // Ignore storage errors.
    }
  }

  function loadSession() {
    try {
      const raw = sessionStorage.getItem(SESSION_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed.token === "string" && parsed.token && parsed.customerId) {
        return parsed;
      }
    } catch (_err) {
      clearSessionStorage();
    }
    return null;
  }

  function stopPolling() {
    if (state.pollTimer !== null) {
      window.clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function startPolling() {
    stopPolling();
    if (!state.token || state.view !== "tickets") return;
    state.pollTimer = window.setInterval(function () {
      if (state.token && state.view === "tickets" && document.visibilityState === "visible") {
        fetchTickets(true);
      }
    }, TICKETS_POLL_MS);
  }

  function setError(target, message) {
    if (!message) {
      target.textContent = "";
      target.classList.add("hidden");
      return;
    }
    target.textContent = message;
    target.classList.remove("hidden");
  }

  function setLoginLoading(loading) {
    el.loginSubmit.disabled = loading;
    el.customerIdInput.disabled = loading;
    el.last4Input.disabled = loading;
    el.loginBtnLabel.textContent = loading ? "Signing in…" : "Continue to Support";
    el.loginSpinner.classList.toggle("hidden", !loading);
  }

  function setSendingState(sending) {
    state.isSending = sending;
    el.sendBtn.disabled = sending;
    el.handoverBtn.disabled = sending;
    el.chatInput.disabled = sending;
    el.promptChips.forEach(function (chip) {
      chip.disabled = sending;
    });
    el.typingIndicator.classList.toggle("hidden", !sending);
    if (sending) {
      scrollChatToBottom(true);
    }
  }

  function scrollChatToBottom(force) {
    const scroller = el.chatScroll;
    const distance = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight;
    if (force || distance < 140) {
      scroller.scrollTop = scroller.scrollHeight;
    }
  }

  function autoResizeTextarea() {
    el.chatInput.style.height = "auto";
    const maxHeight = 140;
    const nextHeight = Math.min(el.chatInput.scrollHeight, maxHeight);
    el.chatInput.style.height = nextHeight + "px";
    el.chatInput.style.overflowY = el.chatInput.scrollHeight > maxHeight ? "auto" : "hidden";
  }

  function openSidebar() {
    el.sidebar.classList.add("open");
    el.sidebarBackdrop.classList.remove("hidden");
  }

  function closeSidebar() {
    el.sidebar.classList.remove("open");
    el.sidebarBackdrop.classList.add("hidden");
  }

  function resetToLogin(noticeMessage) {
    stopPolling();
    clearSessionStorage();
    closeSidebar();

    state.token = null;
    state.customerId = null;
    state.customerName = null;
    state.chatId = null;
    state.messages = [];
    state.tickets = [];
    state.view = "chat";
    state.isSending = false;

    setSendingState(false);
    setLoginLoading(false);
    el.messagesList.innerHTML = "";
    el.ticketsList.innerHTML = "";
    el.ticketsBadge.classList.add("hidden");
    el.chatInput.value = "";
    autoResizeTextarea();
    el.customerIdInput.value = "";
    el.last4Input.value = "";

    el.appShell.classList.add("hidden");
    el.loginView.classList.remove("hidden");
    setError(el.loginError, noticeMessage || "");
    el.customerIdInput.focus();
  }

  async function apiFetch(path, options) {
    const opts = options || {};
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (opts.auth !== false && state.token) {
      headers.Authorization = "Bearer " + state.token;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(function () {
      controller.abort();
    }, REQUEST_TIMEOUT_MS);

    try {
      const response = await fetch(path, {
        method: opts.method || "GET",
        headers: headers,
        body: opts.body ? JSON.stringify(opts.body) : undefined,
        signal: controller.signal,
      });

      let data = null;
      const contentType = response.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        try {
          data = await response.json();
        } catch (_parseErr) {
          data = null;
        }
      }

      if (response.status === 401 && opts.auth !== false) {
        resetToLogin("Your session has expired. Please sign in again.");
        return { ok: false, status: 401, data: data, expired: true };
      }

      return { ok: response.ok, status: response.status, data: data, expired: false };
    } catch (err) {
      const isTimeout = err && err.name === "AbortError";
      return {
        ok: false,
        status: 0,
        data: null,
        expired: false,
        networkError: true,
        timeout: isTimeout,
      };
    } finally {
      window.clearTimeout(timer);
    }
  }

  function showAuthenticatedApp() {
    el.loginView.classList.add("hidden");
    el.appShell.classList.remove("hidden");
    setError(el.loginError, "");

    const displayName = state.customerName || state.customerId || "Customer";
    el.accountName.textContent = displayName;
    el.accountId.textContent = state.customerId || "—";
    el.accountAvatar.textContent = getInitials(state.customerName, state.customerId);

    const firstName = displayName.split(/\s+/)[0];
    el.welcomeHeading.textContent = firstName ? "How can we help, " + firstName + "?" : "How can we help today?";

    if (!state.chatId) {
      startNewChat();
    }
    switchView("chat");
    fetchTickets(true);
  }

  function updateChatHeader() {
    const shortId = state.chatId ? state.chatId.slice(-6) : "";
    el.chatThreadLabel.textContent = state.messages.length ? "Active thread · " + shortId : "New conversation";
  }

  function switchView(nextView) {
    state.view = nextView;
    const isChat = nextView === "chat";

    el.chatView.classList.toggle("active", isChat);
    el.chatView.classList.toggle("hidden", !isChat);
    el.ticketsView.classList.toggle("active", !isChat);
    el.ticketsView.classList.toggle("hidden", isChat);

    el.navChat.classList.toggle("active", isChat);
    el.navTickets.classList.toggle("active", !isChat);
    el.navChat.setAttribute("aria-current", isChat ? "page" : "false");
    el.navTickets.setAttribute("aria-current", !isChat ? "page" : "false");

    closeSidebar();

    if (isChat) {
      stopPolling();
      el.chatInput.focus();
      scrollChatToBottom(false);
    } else {
      fetchTickets(false);
      startPolling();
    }
  }

  function startNewChat() {
    state.chatId = generateChatId();
    state.messages = [];
    el.messagesList.innerHTML = "";
    el.welcomeState.classList.remove("hidden");
    el.chatInput.value = "";
    autoResizeTextarea();
    updateChatHeader();
    if (state.view !== "chat") {
      switchView("chat");
    } else {
      closeSidebar();
      el.chatInput.focus();
    }
  }

  function updateTicketBadge(count) {
    if (count > 0) {
      el.ticketsBadge.textContent = String(count);
      el.ticketsBadge.classList.remove("hidden");
    } else {
      el.ticketsBadge.classList.add("hidden");
    }
  }

  function appendMessageElement(msg) {
    el.welcomeState.classList.add("hidden");

    const row = document.createElement("div");
    row.className = "message-row message-" + (msg.role === "user" ? "user" : "assistant");

    if (msg.role !== "user") {
      const avatar = document.createElement("div");
      avatar.className = "msg-avatar";
      avatar.setAttribute("aria-hidden", "true");
      avatar.textContent = "QB";
      row.appendChild(avatar);
    }

    const body = document.createElement("div");
    body.className = "message-body";

    const bubble = document.createElement("div");
    if (msg.error) {
      bubble.className = "bubble bubble-error";
      const errText = document.createElement("span");
      errText.textContent = msg.text;
      bubble.appendChild(errText);

      if (msg.retryText) {
        const retryBtn = document.createElement("button");
        retryBtn.type = "button";
        retryBtn.className = "retry-btn";
        retryBtn.textContent = "Try again";
        retryBtn.addEventListener("click", function () {
          if (!state.isSending) {
            row.remove();
            sendChatMessage(msg.retryText, true);
          }
        });
        bubble.appendChild(retryBtn);
      }
    } else if (msg.role === "user") {
      bubble.className = "bubble bubble-user";
      bubble.textContent = msg.text;
    } else {
      bubble.className = "bubble bubble-assistant";
      renderSafeRichText(bubble, msg.text);
    }
    body.appendChild(bubble);

    if (msg.role !== "user" && !msg.error && Array.isArray(msg.sources) && msg.sources.length > 0) {
      const sourcesBox = document.createElement("div");
      sourcesBox.className = "sources-box";

      const label = document.createElement("div");
      label.className = "sources-label";
      label.innerHTML =
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" />' +
        '<path d="M14 2v6h6" />' +
        "</svg><span>Sources</span>";
      sourcesBox.appendChild(label);

      const list = document.createElement("div");
      list.className = "sources-list";
      for (const src of msg.sources) {
        const pill = document.createElement("span");
        pill.className = "source-pill";
        pill.textContent = String(src);
        list.appendChild(pill);
      }
      sourcesBox.appendChild(list);
      body.appendChild(sourcesBox);
    }

    if (msg.role !== "user" && !msg.error && msg.ticket && msg.ticket.ticket_id) {
      const callout = document.createElement("div");
      callout.className = "ticket-callout";

      const info = document.createElement("div");
      info.className = "ticket-callout-info";

      const idSpan = document.createElement("span");
      idSpan.className = "ticket-id-mono";
      idSpan.textContent = String(msg.ticket.ticket_id);
      info.appendChild(idSpan);

      const statusPill = document.createElement("span");
      statusPill.className = "status-pill " + statusClass(msg.ticket.status);
      statusPill.textContent = formatStatus(msg.ticket.status);
      info.appendChild(statusPill);

      const linkBtn = document.createElement("button");
      linkBtn.type = "button";
      linkBtn.className = "ticket-link-btn";
      linkBtn.textContent = "View in My Tickets";
      linkBtn.addEventListener("click", function () {
        switchView("tickets");
      });

      callout.appendChild(info);
      callout.appendChild(linkBtn);
      body.appendChild(callout);
    }

    const meta = document.createElement("span");
    meta.className = "msg-meta";
    meta.textContent = msg.time || formatTime(new Date());
    body.appendChild(meta);

    row.appendChild(body);
    el.messagesList.appendChild(row);
    scrollChatToBottom(true);
  }

  async function sendChatMessage(rawText, isRetry) {
    const text = String(rawText || "").trim();
    if (!text || state.isSending || !state.token) return;

    if (!state.chatId) {
      state.chatId = generateChatId();
    }
    if (state.view !== "chat") {
      switchView("chat");
    }

    if (!isRetry) {
      const userMsg = { role: "user", text: text, time: formatTime(new Date()) };
      state.messages.push(userMsg);
      appendMessageElement(userMsg);
      el.chatInput.value = "";
      autoResizeTextarea();
      updateChatHeader();
    }

    setSendingState(true);
    const result = await apiFetch("/api/chat", {
      method: "POST",
      body: { chat_id: state.chatId, message: text },
    });
    setSendingState(false);

    if (result.expired) {
      return;
    }

    if (!result.ok) {
      let friendly = "We could not reach support right now. Please try again in a moment.";
      if (result.status === 429 && result.data && typeof result.data.detail === "string") {
        friendly = result.data.detail;
      } else if (result.timeout) {
        friendly = "The request took too long to respond. Please try again.";
      }
      appendMessageElement({
        role: "assistant",
        text: friendly,
        error: true,
        retryText: result.status === 429 ? null : text,
        time: formatTime(new Date()),
      });
      return;
    }

    const payload = result.data || {};
    const assistantMsg = {
      role: "assistant",
      text: typeof payload.reply === "string" ? payload.reply : "Sorry, I could not generate a reply.",
      sources: Array.isArray(payload.sources) ? payload.sources : [],
      ticket: payload.ticket && typeof payload.ticket === "object" ? payload.ticket : null,
      time: formatTime(new Date()),
    };
    state.messages.push(assistantMsg);
    appendMessageElement(assistantMsg);
    updateChatHeader();

    if (assistantMsg.ticket && assistantMsg.ticket.ticket_id) {
      fetchTickets(true);
    }
    el.chatInput.focus();
  }

  function renderTickets(tickets) {
    el.ticketsList.innerHTML = "";
    updateTicketBadge(tickets.length);

    if (!tickets.length) {
      el.ticketsEmpty.classList.remove("hidden");
      return;
    }
    el.ticketsEmpty.classList.add("hidden");

    for (const ticket of tickets) {
      const card = document.createElement("article");
      card.className = "ticket-card";

      const header = document.createElement("div");
      header.className = "ticket-card-header";

      const meta = document.createElement("div");
      meta.className = "ticket-card-meta";

      const idEl = document.createElement("span");
      idEl.className = "ticket-id-mono";
      idEl.textContent = String(ticket.ticket_id || "—");
      meta.appendChild(idEl);

      if (ticket.order_id) {
        const orderEl = document.createElement("span");
        orderEl.className = "order-tag";
        orderEl.textContent = String(ticket.order_id);
        meta.appendChild(orderEl);
      }

      const statusEl = document.createElement("span");
      statusEl.className = "status-pill " + statusClass(ticket.status);
      statusEl.textContent = formatStatus(ticket.status);

      header.appendChild(meta);
      header.appendChild(statusEl);
      card.appendChild(header);

      const summaryEl = document.createElement("h3");
      summaryEl.className = "ticket-summary";
      summaryEl.textContent = String(ticket.summary || "Support ticket");
      card.appendChild(summaryEl);

      const replyText = typeof ticket.staff_reply === "string" ? ticket.staff_reply.trim() : "";
      if (replyText) {
        const replyBlock = document.createElement("div");
        replyBlock.className = "ticket-reply-block";

        const replyLabel = document.createElement("span");
        replyLabel.className = "ticket-reply-label";
        replyLabel.textContent = "Support team reply";
        replyBlock.appendChild(replyLabel);

        const replyBody = document.createElement("p");
        replyBody.className = "ticket-reply-text";
        replyBody.textContent = replyText;
        replyBlock.appendChild(replyBody);

        card.appendChild(replyBlock);
      } else {
        const waiting = document.createElement("p");
        waiting.className = "ticket-no-reply";
        waiting.textContent = "No staff reply yet. Our team replies within 24 hours.";
        card.appendChild(waiting);
      }

      el.ticketsList.appendChild(card);
    }
  }

  async function fetchTickets(silent) {
    if (!state.token) return;
    if (!silent) {
      setError(el.ticketsError, "");
      el.ticketsLoading.classList.remove("hidden");
      el.ticketsEmpty.classList.add("hidden");
    }
    el.refreshTicketsBtn.disabled = true;

    const result = await apiFetch("/api/tickets", { method: "GET" });

    el.refreshTicketsBtn.disabled = false;
    el.ticketsLoading.classList.add("hidden");

    if (result.expired) {
      return;
    }
    if (!result.ok) {
      if (!silent) {
        setError(el.ticketsError, "Could not load your tickets right now. Please try refreshing.");
      }
      return;
    }

    const tickets = result.data && Array.isArray(result.data.tickets) ? result.data.tickets : [];
    state.tickets = tickets;
    setError(el.ticketsError, "");
    renderTickets(tickets);
    el.ticketsUpdated.textContent = "Updated at " + formatTime(new Date());
  }

  async function handleLoginSubmit(event) {
    event.preventDefault();
    setError(el.loginError, "");

    const customerId = el.customerIdInput.value.trim();
    const last4 = el.last4Input.value.trim();

    if (!customerId) {
      setError(el.loginError, "Please enter your customer ID.");
      el.customerIdInput.focus();
      return;
    }
    if (!/^\d{4}$/.test(last4)) {
      setError(el.loginError, "Please enter the last 4 digits of your phone number.");
      el.last4Input.focus();
      return;
    }

    setLoginLoading(true);
    const result = await apiFetch("/api/login", {
      method: "POST",
      auth: false,
      body: { customer_id: customerId, last4: last4 },
    });
    setLoginLoading(false);

    if (!result.ok) {
      if (result.status === 401) {
        setError(el.loginError, "Wrong customer ID or digits.");
      } else if (result.status === 429) {
        setError(el.loginError, "Too many failed attempts. Please try again in 10 minutes.");
      } else {
        setError(el.loginError, "Unable to sign in right now. Please check your connection and try again.");
      }
      return;
    }

    const data = result.data || {};
    if (typeof data.token !== "string" || !data.token) {
      setError(el.loginError, "Unable to sign in right now. Please try again.");
      return;
    }

    state.token = data.token;
    state.customerId = String(data.customer_id || customerId);
    state.customerName = String(data.name || state.customerId);
    state.chatId = null;
    state.messages = [];
    saveSession();
    el.last4Input.value = "";
    showAuthenticatedApp();
  }

  async function handleLogout() {
    stopPolling();
    if (state.token) {
      await apiFetch("/api/logout", { method: "POST" });
    }
    resetToLogin("");
  }

  function bindEvents() {
    el.loginForm.addEventListener("submit", handleLoginSubmit);

    el.last4Input.addEventListener("input", function () {
      const cleaned = el.last4Input.value.replace(/\D/g, "").slice(0, 4);
      if (el.last4Input.value !== cleaned) {
        el.last4Input.value = cleaned;
      }
    });

    el.chatForm.addEventListener("submit", function (event) {
      event.preventDefault();
      sendChatMessage(el.chatInput.value, false);
    });

    el.chatInput.addEventListener("input", autoResizeTextarea);

    el.chatInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendChatMessage(el.chatInput.value, false);
      }
    });

    el.promptChips.forEach(function (chip) {
      chip.addEventListener("click", function () {
        const prompt = chip.getAttribute("data-prompt");
        if (prompt) {
          sendChatMessage(prompt, false);
        }
      });
    });

    el.handoverBtn.addEventListener("click", function () {
      sendChatMessage(HANDOVER_MESSAGE, false);
    });

    el.newChatBtn.addEventListener("click", startNewChat);
    el.navChat.addEventListener("click", function () {
      switchView("chat");
    });
    el.navTickets.addEventListener("click", function () {
      switchView("tickets");
    });
    el.emptyToChatBtn.addEventListener("click", function () {
      switchView("chat");
    });
    el.refreshTicketsBtn.addEventListener("click", function () {
      fetchTickets(false);
    });
    el.logoutBtn.addEventListener("click", handleLogout);

    el.menuToggleButtons.forEach(function (btn) {
      btn.addEventListener("click", openSidebar);
    });
    el.sidebarClose.addEventListener("click", closeSidebar);
    el.sidebarBackdrop.addEventListener("click", closeSidebar);

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        closeSidebar();
      }
    });

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "hidden") {
        stopPolling();
      } else if (state.token && state.view === "tickets") {
        fetchTickets(true);
        startPolling();
      }
    });
  }

  function init() {
    bindEvents();
    const saved = loadSession();
    if (saved) {
      state.token = saved.token;
      state.customerId = saved.customerId;
      state.customerName = saved.customerName || saved.customerId;
      showAuthenticatedApp();
    } else {
      el.customerIdInput.focus();
    }
  }

  init();
})();
