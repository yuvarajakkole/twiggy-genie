/* Genie's web client: chat over SSE, live cart panel, order tracking.
   No framework on purpose: every line is small enough to defend in a walkthrough. */

const state = {
  token: localStorage.getItem("twiggy_token") || "",
  sessionId: localStorage.getItem("twiggy_session") || crypto.randomUUID(),
  busy: false,
  orderPoll: null,
};
localStorage.setItem("twiggy_session", state.sessionId);

const $ = (id) => document.getElementById(id);
const money = (n) => "\u20b9" + Number(n || 0).toLocaleString("en-IN");

/* ------------------------------------------------------------------ api */

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(state.token ? { Authorization: "Bearer " + state.token } : {}),
      ...(options.headers || {}),
    },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    const message = typeof detail === "string" ? detail : (detail && (detail.message || detail.code)) || "request failed";
    throw new Error(message);
  }
  return body;
}

/* ------------------------------------------------------------------ auth */

function setToken(token) {
  state.token = token;
  localStorage.setItem("twiggy_token", token);
}

async function loadProfile() {
  const me = await api("/api/me");
  const p = me.profile;
  $("profile").innerHTML = `
    <span class="pill">${p.diet}</span>
    <span class="pill neutral">${p.allergens.length ? "no " + p.allergens.join(", ") : "no allergens"}</span>
    <span class="pill neutral">${money(p.default_budget)} budget</span>
    <button class="link-button" id="logoutBtn">Log out</button>`;
  $("logoutBtn").onclick = () => {
    localStorage.removeItem("twiggy_token");
    location.reload();
  };
  $("authOverlay").hidden = true;
  await refreshCart();
}

async function login(email, password) {
  const body = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
  setToken(body.token);
  await loadProfile();
}

async function signup(form) {
  const data = Object.fromEntries(new FormData(form).entries());
  data.allergens = (data.allergens || "").split(",").map((s) => s.trim()).filter(Boolean);
  data.default_budget = Number(data.default_budget || 500);
  const body = await api("/api/auth/signup", { method: "POST", body: JSON.stringify(data) });
  setToken(body.token);
  await loadProfile();
}

async function demoLogin() {
  const body = await api("/api/eval/token", {
    method: "POST",
    body: JSON.stringify({ diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 500 }),
  });
  setToken(body.token);
  await loadProfile();
}

/* ------------------------------------------------------------------ cart */

async function refreshCart() {
  try {
    renderCart(await api("/api/cart"));
  } catch (error) {
    /* not signed in yet */
  }
}

function renderCart(cart) {
  const body = $("cartBody");
  if (!cart || cart.empty) {
    body.innerHTML = '<p class="muted">Nothing yet. Ask Genie for something.</p>';
    return;
  }
  const lines = cart.items
    .map((item) => `<div class="line"><span><span class="qty">${item.quantity}\u00d7</span>${escapeHtml(item.name)}</span><span>${money(item.line_total)}</span></div>`)
    .join("");
  body.innerHTML = `
    <div class="cart-restaurant">${escapeHtml(cart.restaurant_name || "")}</div>
    ${lines}
    <div class="totals">
      <div class="line"><span>Subtotal</span><span>${money(cart.subtotal)}</span></div>
      <div class="line"><span>Delivery</span><span>${cart.delivery_fee ? money(cart.delivery_fee) : "free"}</span></div>
      <div class="line total"><span>Total</span><span>${money(cart.total)}</span></div>
    </div>
    <p class="note">Genie shows this again before placing the order and waits for your yes.</p>`;
}

/* ------------------------------------------------------------------ order tracking */

function renderOrder(order) {
  const card = $("order");
  card.hidden = false;
  const cancelled = order.status === "CANCELLED";
  const delivered = order.status === "DELIVERED";
  const steps = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
  const reached = new Set((order.timeline || []).map((entry) => entry.status));
  reached.add(order.status);
  const timeline = steps
    .map((step) => `<li class="${step === order.status ? "current" : ""}">${step.replaceAll("_", " ").toLowerCase()}</li>`)
    .join("");
  $("orderBody").innerHTML = `
    <div class="line"><span class="status-pill ${delivered ? "done" : cancelled ? "cancelled" : ""}">${order.status.replaceAll("_", " ")}</span>
      <span>${order.order_id.slice(0, 8)}</span></div>
    <div class="line"><span>${escapeHtml(order.restaurant_name)}</span><span>${money(order.total)}</span></div>
    <div class="line"><span>${order.minutes_remaining === null ? "arrived" : order.minutes_remaining + " min left"}</span>
      <span>ETA ${order.eta_minutes} min</span></div>
    <ul class="timeline">${timeline}</ul>`;
}

function startOrderPolling(orderId) {
  if (state.orderPoll) clearInterval(state.orderPoll);
  const tick = async () => {
    try {
      const order = await api("/api/orders/" + orderId);
      renderOrder(order);
      if (order.status === "DELIVERED" || order.status === "CANCELLED") {
        clearInterval(state.orderPoll);
        state.orderPoll = null;
      }
    } catch (error) {
      clearInterval(state.orderPoll);
      state.orderPoll = null;
    }
  };
  tick();
  state.orderPoll = setInterval(tick, 10000);
}

/* ------------------------------------------------------------------ chat */

function escapeHtml(text) {
  return String(text || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function addMessage(role, text) {
  const wrap = document.createElement("div");
  wrap.className = "msg " + role;
  wrap.innerHTML = `<span class="who">${role === "user" ? "You" : "Genie"}</span>
    <div class="bubble"></div><div class="tools"></div>`;
  wrap.querySelector(".bubble").textContent = text || "";
  $("messages").appendChild(wrap);
  $("messages").scrollTop = $("messages").scrollHeight;
  return wrap;
}

function addTool(wrap, name, args) {
  const row = document.createElement("div");
  row.className = "tool";
  const detail = args && Object.keys(args).length ? " " + JSON.stringify(args) : "";
  row.innerHTML = `<span class="dot"></span><span class="name">${name}</span><span class="summary">${escapeHtml(detail)}</span>`;
  wrap.querySelector(".tools").appendChild(row);
  const list = $("traceList");
  $("traceCard").hidden = false;
  const item = document.createElement("li");
  item.innerHTML = `<code>${name}</code><span class="muted">running</span>`;
  list.appendChild(item);
  $("messages").scrollTop = $("messages").scrollHeight;
  return { row, item };
}

function finishTool(handles, ok, summary) {
  handles.row.classList.add(ok ? "ok" : "bad");
  handles.row.querySelector(".summary").textContent = summary;
  handles.item.querySelector(".muted").textContent = summary;
  if (!ok) handles.item.querySelector(".muted").style.color = "var(--bad)";
}

async function sendMessage(text) {
  if (state.busy || !text.trim()) return;
  state.busy = true;
  $("send").disabled = true;
  $("welcome")?.remove();

  addMessage("user", text);
  const assistant = addMessage("assistant", "");
  const bubble = assistant.querySelector(".bubble");
  const pending = new Map();

  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + state.token },
      body: JSON.stringify({ message: text, session_id: state.sessionId }),
    });
    if (!response.ok || !response.body) throw new Error("the chat stream did not start");

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let split;
      while ((split = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, split);
        buffer = buffer.slice(split + 2);
        if (!frame.startsWith("data: ")) continue;
        handleEvent(JSON.parse(frame.slice(6)), { bubble, pending, assistant });
      }
    }
  } catch (error) {
    bubble.textContent = "Something went wrong: " + error.message;
  } finally {
    state.busy = false;
    $("send").disabled = false;
    $("input").focus();
  }
}

function handleEvent(event, ctx) {
  if (event.type === "token") {
    ctx.bubble.textContent += event.text;
    $("messages").scrollTop = $("messages").scrollHeight;
  } else if (event.type === "tool_call") {
    ctx.pending.set(event.name + ":" + event.step, addTool(ctx.assistant, event.name, event.arguments));
  } else if (event.type === "tool_result") {
    const key = [...ctx.pending.keys()].find((k) => k.startsWith(event.name + ":"));
    const handles = key ? ctx.pending.get(key) : null;
    if (handles) {
      finishTool(handles, event.ok, event.summary);
      ctx.pending.delete(key);
    }
  } else if (event.type === "cart") {
    renderCart(event.cart);
  } else if (event.type === "order") {
    renderOrder(event.order);
    startOrderPolling(event.order.order_id);
  } else if (event.type === "error") {
    ctx.bubble.textContent += (ctx.bubble.textContent ? "\n\n" : "") + event.message;
  }
}

/* ------------------------------------------------------------------ wiring */

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("input");
  const text = input.value;
  input.value = "";
  sendMessage(text);
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => sendMessage(chip.dataset.prompt));
});

document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
    $("loginForm").hidden = tab.dataset.tab !== "login";
    $("signupForm").hidden = tab.dataset.tab !== "signup";
  });
});

$("loginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target).entries());
  try {
    await login(data.email, data.password);
  } catch (error) {
    showAuthError(error.message);
  }
});

$("signupForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await signup(event.target);
  } catch (error) {
    showAuthError(error.message);
  }
});

$("demoBtn").addEventListener("click", async () => {
  try {
    await demoLogin();
  } catch (error) {
    showAuthError(error.message);
  }
});

function showAuthError(message) {
  const box = $("authError");
  box.textContent = message;
  box.hidden = false;
}

(async function init() {
  if (!state.token) return;
  try {
    await loadProfile();
    const orders = await api("/api/orders?limit=1");
    if (orders.orders && orders.orders.length) {
      startOrderPolling(orders.orders[0].order_id);
    }
  } catch (error) {
    localStorage.removeItem("twiggy_token");
    state.token = "";
  }
})();
