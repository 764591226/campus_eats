/* 前后端之间的薄封装与通用页面工具。负责人：D（前端）。
   只负责请求、存储和展示，不在前端计算筛选、权重或投票业务规则。 */

const STORAGE_KEYS = Object.freeze({
  clientId: "campus_eats_client_id",
  voterToken: "campus_eats_voter",
  excludedDishes: "campus_eats_excluded_dishes",
  personalDecisions: "campus_eats_personal_decisions",
});

const NETWORK_MESSAGE = "网络不太好，检查一下连接再试";
const TIMEOUT_MESSAGE = "请求时间有点久，请稍后重试";

function storageGet(key) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function storageSet(key, value) {
  try {
    window.localStorage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

function storageRemove(key) {
  try {
    window.localStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

function storageIsAvailable() {
  const probe = `campus_eats_probe_${Date.now()}`;
  try {
    window.localStorage.setItem(probe, "1");
    window.localStorage.removeItem(probe);
    return true;
  } catch {
    return false;
  }
}

function randomId(prefix = "id") {
  const cryptoApi = window.crypto;
  if (cryptoApi && typeof cryptoApi.randomUUID === "function") {
    return `${prefix}-${cryptoApi.randomUUID()}`;
  }
  const randomPart = Math.random().toString(36).slice(2, 12);
  return `${prefix}-${Date.now()}-${randomPart}`;
}

function getOrCreateClientId() {
  const saved = storageGet(STORAGE_KEYS.clientId);
  if (saved && saved.length >= 8 && saved.length <= 64) return saved;
  const clientId = randomId("client");
  storageSet(STORAGE_KEYS.clientId, clientId);
  return clientId;
}

function getOrCreateVoterToken() {
  const saved = storageGet(STORAGE_KEYS.voterToken);
  if (saved && saved.length >= 8 && saved.length <= 64) return saved;
  const token = randomId("voter");
  storageSet(STORAGE_KEYS.voterToken, token);
  return token;
}

async function api(path, options = {}) {
  const init = { cache: "no-store", ...options };
  const hasBody = init.body !== undefined && init.body !== null;
  init.headers = {
    Accept: "application/json",
    ...(hasBody ? { "Content-Type": "application/json" } : {}),
    ...(options.headers || {}),
  };
  if (hasBody && typeof init.body !== "string") {
    init.body = JSON.stringify(init.body);
  }

  let controller = init.signal ? null : new AbortController();
  if (controller) init.signal = controller.signal;
  const timeout = controller
    ? window.setTimeout(() => controller.abort(), 15000)
    : null;

  let res;
  try {
    res = await fetch(path, init);
  } catch (cause) {
    const timedOut = cause && cause.name === "AbortError";
    const err = new Error(timedOut ? TIMEOUT_MESSAGE : NETWORK_MESSAGE);
    err.code = timedOut ? "TIMEOUT" : "NETWORK_ERROR";
    err.status = 0;
    err.details = {};
    err.cause = cause;
    throw err;
  } finally {
    if (timeout !== null) window.clearTimeout(timeout);
  }

  let data = null;
  try {
    data = await res.json();
  } catch {
    /* 204 或空响应 */
  }

  if (!res.ok) {
    const info = data && data.error ? data.error : {};
    const err = new Error(info.message || `请求失败（${res.status}）`);
    err.code = info.code || "HTTP_ERROR";
    err.status = res.status;
    err.details = info.details || {};
    throw err;
  }
  return data;
}

function yen(fen) {
  const value = Number(fen);
  if (!Number.isFinite(value)) return "—";
  return `¥${(value / 100).toFixed(2).replace(/\.00$/, "")}`;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function clear(node) {
  if (!node) return;
  while (node.firstChild) node.removeChild(node.firstChild);
}

function setMessage(node, text, kind = "") {
  if (!node) return;
  node.textContent = text || "";
  node.className = `message${kind ? ` ${kind}` : ""}`;
}

function setBusy(button, busy, busyText = "处理中……") {
  if (!button) return;
  if (busy) {
    if (!button.dataset.idleLabel) {
      button.dataset.idleLabel = button.textContent;
    }
    button.disabled = true;
    button.textContent = busyText;
    return;
  }
  button.disabled = false;
  if (button.dataset.idleLabel) {
    button.textContent = button.dataset.idleLabel;
    delete button.dataset.idleLabel;
  }
}

function formatTime(ms) {
  const date = new Date(ms);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatRemaining(ms) {
  const totalSeconds = Math.max(0, Math.ceil(ms / 1000));
  if (!totalSeconds) return "已到截止时间，正在确认结果";
  const days = Math.floor(totalSeconds / 86400);
  const hours = Math.floor((totalSeconds % 86400) / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  if (days) return `剩余 ${days} 天 ${hours} 小时`;
  if (hours) return `剩余 ${hours} 小时 ${minutes} 分`;
  return `剩余 ${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

const MEAL_LABELS = Object.freeze({
  BREAKFAST: "早餐",
  LUNCH: "午餐",
  DINNER: "晚餐",
  LATE_NIGHT: "夜宵",
});

const KIND_LABELS = Object.freeze({
  CANTEEN: "食堂",
  WINDOW: "窗口",
  TAKEOUT: "外卖",
});

const CATEGORY_LABELS = Object.freeze({
  RICE: "盖饭",
  NOODLE: "面食",
  SNACK: "小吃",
  SET: "套餐",
  DRINK: "饮品",
  OTHER: "其他",
});

function stars(average) {
  const rounded = Math.round(Number(average) || 0);
  return "★".repeat(rounded) + "☆".repeat(Math.max(0, 5 - rounded));
}
