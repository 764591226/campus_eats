/* 首页：筛选 → 转盘抽签 → 评价 / 个人历史 / 发起投票。负责人：D（前端）。
   业务筛选、权重和最近去重均由后端决定；本文件只负责收集条件、调用接口和展示。 */
const $ = (sel) => document.querySelector(sel);

const STORAGE_AVAILABLE = storageIsAvailable();
const clientId = getOrCreateClientId();
const feedbackStoragePrefix = "campus_eats_feedback_";

function readStringArray(key) {
  const raw = storageGet(key);
  if (!raw) return [];
  try {
    const value = JSON.parse(raw);
    return Array.isArray(value)
      ? value.filter((item) => typeof item === "string").slice(0, 100)
      : [];
  } catch {
    return [];
  }
}

function writeStringArray(key, values) {
  storageSet(key, JSON.stringify([...new Set(values)].slice(0, 100)));
}

const state = {
  meta: null,
  venues: [],
  excluded: readStringArray(STORAGE_KEYS.excludedDishes),
  personalDecisionIds: readStringArray(STORAGE_KEYS.personalDecisions),
  current: null,
  rating: 5,
  spinning: false,
  feedbackBusy: false,
  rotation: 0,
  lastWeightMode: "WEIGHTED",
  lastDecisionMode: "WHEEL",
};

const els = {
  campus: $("#campus"),
  meal: $("#mealPeriod"),
  budget: $("#budget"),
  weightModes: [...document.querySelectorAll("input[name='weightMode']")],
  decisionModes: [...document.querySelectorAll("input[name='decisionMode']")],
  weightModeHint: $("#weightModeHint"),
  storageNote: $("#storageNote"),
  tags: $("#tagChips"),
  spicy: $("#excludeSpicy"),
  recent: $("#avoidRecent"),
  spin: $("#spinBtn"),
  clearExcluded: $("#clearExcluded"),
  excludedHint: $("#excludedHint"),
  filterMessage: $("#filterMessage"),
  wheelStage: $("#wheelStage"),
  wheel: $("#wheel"),
  lottery: $("#lottery"),
  lotteryLabel: $("#lotteryLabel"),
  resultPanel: $(".panel-result"),
  resultEmpty: $("#resultEmpty"),
  resultCard: $("#resultCard"),
  resultName: $("#resultName"),
  resultMeta: $("#resultMeta"),
  resultPrice: $("#resultPrice"),
  resultTags: $("#resultTags"),
  resultRating: $("#resultRating"),
  resultReason: $("#resultReason"),
  resultModeNotice: $("#resultModeNotice"),
  resultAlts: $("#resultAlternatives"),
  reroll: $("#rerollBtn"),
  eatFeedback: $("#eatFeedback"),
  feedbackActions: $("#feedbackActions"),
  feedbackMessage: $("#feedbackMessage"),
  reviewForm: $("#reviewForm"),
  reviewSubmit: $("#reviewForm button[type='submit']"),
  reviewAuthor: $("#reviewAuthor"),
  reviewComment: $("#reviewComment"),
  reviewMessage: $("#reviewMessage"),
  ratingStars: $("#ratingStars"),
  historyHint: $("#historyHint"),
  history: $("#historyList"),
  voteTitle: $("#voteTitle"),
  voteMinutes: $("#voteMinutes"),
  voteCreator: $("#voteCreator"),
  voteVenues: $("#voteVenues"),
  createVote: $("#createVoteBtn"),
  voteMessage: $("#voteMessage"),
  shareBox: $("#shareBox"),
  shareLink: $("#shareLink"),
  copyLink: $("#copyLinkBtn"),
  openLink: $("#openLink"),
};

function selectedTags() {
  return [...els.tags.querySelectorAll("[aria-pressed='true']")].map((button) => button.dataset.tag);
}

function selectedWeightMode() {
  return els.weightModes.find((input) => input.checked)?.value || "WEIGHTED";
}

function selectedDecisionMode() {
  return els.decisionModes.find((input) => input.checked)?.value || "WHEEL";
}

function buildFilters() {
  return {
    campus_id: els.campus.value || null,
    meal_period: els.meal.value || null,
    max_price_fen: els.budget.value ? Number(els.budget.value) : null,
    include_tags: selectedTags(),
    exclude_tags: els.spicy.checked ? ["辣"] : [],
    exclude_dish_ids: [...state.excluded],
    exclude_recent: els.recent.checked,
    recent_days: 7,
  };
}

function renderWeightModeHint() {
  els.weightModeHint.textContent = selectedWeightMode() === "UNIFORM"
    ? "纯随机模式不使用评分和热度，所有候选机会相同。"
    : "按评分和近 30 天抽中次数加权，不保证每道菜概率相同。";
}

function renderDecisionModePreview() {
  const mode = selectedDecisionMode();
  els.wheelStage.dataset.mode = mode;
  els.wheel.classList.toggle("hidden", mode !== "WHEEL");
  els.lottery.classList.toggle("hidden", mode !== "LOTTERY");
  if (!state.spinning) {
    els.spin.textContent = mode === "LOTTERY" ? "摇一签" : "转一下";
  }
}

function persistExcluded() {
  writeStringArray(STORAGE_KEYS.excludedDishes, state.excluded);
  updateExcludedHint();
}

function updateExcludedHint() {
  els.excludedHint.textContent = state.excluded.length
    ? `已排除 ${state.excluded.length} 个菜`
    : "还没排除任何菜";
}

function rememberDecision(decisionId) {
  if (!decisionId) return;
  state.personalDecisionIds = [
    decisionId,
    ...state.personalDecisionIds.filter((id) => id !== decisionId),
  ].slice(0, 100);
  writeStringArray(STORAGE_KEYS.personalDecisions, state.personalDecisionIds);
}

function feedbackKey(decisionId) {
  return `${feedbackStoragePrefix}${decisionId}`;
}

function readFeedback(decisionId) {
  const raw = storageGet(feedbackKey(decisionId));
  if (!raw) return null;
  try {
    const value = JSON.parse(raw);
    return typeof value?.eaten === "boolean" ? value : null;
  } catch {
    return null;
  }
}

function saveFeedback(decisionId, value) {
  storageSet(feedbackKey(decisionId), JSON.stringify(value));
}

function renderFeedback() {
  const decisionId = state.current?.decision?.decision_id;
  if (!decisionId) {
    els.feedbackActions.querySelectorAll("button").forEach((button) => {
      button.disabled = true;
      button.setAttribute("aria-pressed", "false");
      button.classList.remove("is-selected");
    });
    setMessage(els.feedbackMessage, "");
    return;
  }

  const saved = readFeedback(decisionId);
  for (const button of els.feedbackActions.querySelectorAll("button")) {
    const eaten = button.dataset.eaten === "true";
    const selected = saved?.eaten === eaten;
    button.disabled = state.feedbackBusy;
    button.setAttribute("aria-pressed", String(selected));
    button.classList.toggle("is-selected", selected);
  }

  if (!saved) {
    setMessage(
      els.feedbackMessage,
      STATE_HINT(),
    );
  } else if (saved.synced) {
    setMessage(els.feedbackMessage, saved.eaten ? "已记录：我吃了" : "已记录：没吃 / 只是看看", "ok");
  } else {
    setMessage(
      els.feedbackMessage,
      saved.eaten
        ? "已保存在本机：我吃了；后端反馈接口接入后会同步"
        : "已保存在本机：没吃 / 只是看看；后端反馈接口接入后会同步",
    );
  }
}

function STATE_HINT() {
  return STORAGE_AVAILABLE
    ? "可选确认会保存在本浏览器，不收集姓名、学号或手机号。"
    : "本地存储不可用，就餐确认只在当前页面有效。";
}

function setRating(value) {
  state.rating = value;
  for (const button of els.ratingStars.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(Number(button.dataset.rating) <= value));
  }
}

function renderTags(tags) {
  clear(els.tags);
  for (const tag of tags) {
    const button = el("button", "chip", tag);
    button.type = "button";
    button.dataset.tag = tag;
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => {
      button.setAttribute(
        "aria-pressed",
        button.getAttribute("aria-pressed") === "true" ? "false" : "true",
      );
    });
    els.tags.appendChild(button);
  }
}

function renderVoteVenues() {
  clear(els.voteVenues);
  for (const venue of state.venues) {
    const label = el("label", "check");
    const box = document.createElement("input");
    const detail = venue.location || KIND_LABELS[venue.kind] || "";
    box.type = "checkbox";
    box.value = venue.id;
    box.dataset.label = `${venue.name}（${detail}）`;
    label.appendChild(box);
    label.appendChild(document.createTextNode(
      `${venue.name} · ${detail} ${KIND_LABELS[venue.kind] || ""}`.trim(),
    ));
    els.voteVenues.appendChild(label);
  }
}

async function loadMeta() {
  const [meta, venues] = await Promise.all([api("/api/meta"), api("/api/venues")]);
  state.meta = meta;
  state.venues = Array.isArray(venues) ? venues : [];

  clear(els.campus);
  const all = el("option", null, "全部校区");
  all.value = "";
  els.campus.appendChild(all);
  for (const campus of meta.campuses || []) {
    const option = el("option", null, campus.name);
    option.value = campus.id;
    els.campus.appendChild(option);
  }

  renderTags(meta.tags || []);
  renderVoteVenues();
}

function renderEmpty(title, description) {
  clear(els.resultEmpty);
  els.resultEmpty.appendChild(el("strong", null, title));
  els.resultEmpty.appendChild(document.createTextNode(description));
  els.resultEmpty.classList.remove("hidden");
  els.resultCard.classList.add("hidden");
}

function normalizeCopy(text) {
  return String(text || "")
    .replaceAll("最近都吃过了", "最近都抽到过")
    .replaceAll("最近吃过了", "最近抽到过")
    .replaceAll("最近吃过", "最近抽到过");
}

function addSourceBadge(source) {
  const labels = {
    DEMO: "演示数据",
    SURVEY: "调研数据",
    TAKEOUT: "外卖样例",
  };
  if (labels[source]) {
    els.resultTags.appendChild(el("span", "badge", labels[source]));
  }
}

function renderModeNotice(result) {
  const requestedMode = state.lastWeightMode;
  const reason = normalizeCopy(result.reason);
  const backendMode = result.weight_mode || result.decision?.weight_mode;
  const reasonConfirmsUniform = /纯随机|未使用评分|未使用.*热度/.test(reason);

  els.resultModeNotice.className = "result-mode";
  if (requestedMode === "UNIFORM") {
    if (backendMode === "UNIFORM" || reasonConfirmsUniform) {
      els.resultModeNotice.textContent = "本次为纯随机（未使用评分和热度）。";
    } else {
      els.resultModeNotice.textContent = "当前后端尚未识别纯随机模式，本次结果仍按后端现有规则生成。";
      els.resultModeNotice.classList.add("warning");
    }
  } else {
    els.resultModeNotice.textContent = backendMode === "UNIFORM"
      ? "后端返回纯随机模式；评分与热度未参与本次抽签。"
      : "本次按评分和近 30 天抽中次数加权。";
  }
  els.resultModeNotice.hidden = false;
}

function showResult(result) {
  state.current = result;
  rememberDecision(result.decision?.decision_id);

  const winner = result.winner;
  els.resultEmpty.classList.add("hidden");
  els.resultCard.classList.remove("hidden");

  els.resultName.textContent = winner.dish.name;
  els.resultMeta.textContent = [
    winner.campus.name,
    winner.venue.name,
    winner.venue.location,
    KIND_LABELS[winner.venue.kind],
  ].filter(Boolean).join(" · ");
  els.resultPrice.textContent = yen(winner.dish.price_fen);

  clear(els.resultTags);
  for (const tag of winner.dish.tags || []) {
    els.resultTags.appendChild(el("span", "badge", tag));
  }
  if (winner.recent) {
    els.resultTags.appendChild(el("span", "badge badge-amber", "最近抽到过 · 兜底"));
  }
  addSourceBadge(winner.dish.source);
  if (!winner.dish.available) {
    els.resultTags.appendChild(el("span", "badge badge-danger", "已下架"));
  }

  const rating = winner.rating || {};
  els.resultRating.textContent = Number(rating.count)
    ? `${stars(rating.average)} ${Number(rating.average || 0).toFixed(1)} · ${rating.count} 条评价`
    : "☆☆☆☆☆ 暂无评分 · 还没有评价，抽完可以当第一个打分的人";

  els.resultReason.textContent = normalizeCopy(result.reason) || "本次结果由后端按当前筛选条件生成。";
  renderModeNotice(result);
  if (state.lastDecisionMode === "LOTTERY") {
    els.lotteryLabel.textContent = "已揭晓";
  }

  clear(els.resultAlts);
  const alternatives = Array.isArray(result.alternatives) ? result.alternatives : [];
  if (alternatives.length) {
    els.resultAlts.appendChild(el("p", "alt-title", "其他备选"));
  }
  for (const alternative of alternatives) {
    const row = el("div", "alt-item");
    row.appendChild(el("span", null, `${alternative.dish.name} · ${alternative.venue.name}`));
    row.appendChild(el("span", null, yen(alternative.dish.price_fen)));
    els.resultAlts.appendChild(row);
  }

  els.reviewForm.classList.remove("hidden");
  els.reviewComment.value = "";
  setRating(5);
  setMessage(els.reviewMessage, "");
  renderFeedback();
}

function spinWheel() {
  state.rotation += 900 + Math.floor(Math.random() * 480);
  els.wheel.style.transform = `rotate(${state.rotation}deg)`;
}

function animateDecision() {
  if (state.lastDecisionMode === "LOTTERY") {
    els.lotteryLabel.textContent = "摇签中……";
    els.lottery.classList.remove("is-shuffling");
    void els.lottery.offsetWidth;
    els.lottery.classList.add("is-shuffling");
    return;
  }
  spinWheel();
}

function wait(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

async function spin() {
  if (state.spinning) return;
  state.spinning = true;
  state.lastWeightMode = selectedWeightMode();
  state.lastDecisionMode = selectedDecisionMode();
  els.spin.disabled = true;
  els.reroll.disabled = true;
  for (const input of [...els.weightModes, ...els.decisionModes]) input.disabled = true;
  els.resultPanel.setAttribute("aria-busy", "true");
  setMessage(els.filterMessage, "正在筛选并抽取……");
  animateDecision();

  const animation = wait(1150);
  try {
    const [result] = await Promise.all([
      api("/api/decisions", {
        method: "POST",
        body: {
          client_id: clientId,
          weight_mode: state.lastWeightMode,
          filters: buildFilters(),
          mode: state.lastDecisionMode,
        },
      }),
      animation,
    ]);
    showResult(result);
    setMessage(els.filterMessage, "");
    if (window.matchMedia("(max-width: 900px)").matches) {
      els.resultCard.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    await loadHistory({ silent: true });
  } catch (err) {
    await animation;
    state.current = null;
    if (state.lastDecisionMode === "LOTTERY") {
      els.lotteryLabel.textContent = "这次没抽成";
    }
    renderEmpty("这次没有抽成", err.message || NETWORK_MESSAGE);
    setMessage(els.filterMessage, err.message || NETWORK_MESSAGE, "error");
  } finally {
    state.spinning = false;
    els.spin.disabled = false;
    els.reroll.disabled = !state.current;
    for (const input of [...els.weightModes, ...els.decisionModes]) input.disabled = false;
    els.resultPanel.removeAttribute("aria-busy");
    els.lottery.classList.remove("is-shuffling");
  }
}

function isMyDecision(row) {
  const decision = row?.decision || {};
  const hasClientId = Object.prototype.hasOwnProperty.call(decision, "client_id")
    || Object.prototype.hasOwnProperty.call(row, "client_id");
  if (hasClientId) {
    return (decision.client_id ?? row.client_id) === clientId;
  }
  // v0.1 后端尚未返回 client_id：用本机记录的 decision_id 做兼容过滤。
  return state.personalDecisionIds.includes(decision.decision_id);
}

async function loadHistory({ silent = false } = {}) {
  try {
    const query = new URLSearchParams({
      limit: "50",
      client_id: clientId,
    });
    const response = await api(`/api/decisions?${query.toString()}`);
    const rows = (Array.isArray(response) ? response : [])
      .filter(isMyDecision)
      .slice(0, 8);

    clear(els.history);
    if (!rows.length) {
      els.history.appendChild(el("p", "hint", "还没抽过。下一顿可以从上面开始。"));
      return;
    }
    for (const row of rows) {
      const item = el("div", "history-item");
      const decisionId = row.decision?.decision_id;
      const saved = decisionId ? readFeedback(decisionId) : null;
      const main = el("div", "history-main");
      main.appendChild(el("strong", null, `${row.dish.name} · ${row.venue.name}`));
      if (saved) {
        main.appendChild(el("span", "badge", saved.eaten ? "已吃过" : "只是看看"));
      }
      item.appendChild(main);
      item.appendChild(el("span", "history-time", formatTime(row.decision?.created_at)));
      els.history.appendChild(item);
    }
  } catch (err) {
    if (silent) return;
    clear(els.history);
    els.history.appendChild(el("p", "hint", "加载失败，请刷新页面重试。"));
    setMessage(els.filterMessage, err.message, "error");
  }
}

async function submitReview(event) {
  event.preventDefault();
  if (!state.current) return;
  const dishId = state.current.winner.dish.id;
  setBusy(els.reviewSubmit, true, "提交中……");
  setMessage(els.reviewMessage, "提交中……");
  try {
    await api("/api/reviews", {
      method: "POST",
      body: {
        dish_id: dishId,
        rating: state.rating,
        comment: els.reviewComment.value,
        author: els.reviewAuthor.value,
      },
    });
    els.reviewComment.value = "";
    setMessage(els.reviewMessage, "评价已提交，谢谢！", "ok");

    try {
      const detail = await api(`/api/dishes/${encodeURIComponent(dishId)}`);
      const rating = detail.rating;
      state.current.winner.rating = rating;
      els.resultRating.textContent = Number(rating.count)
        ? `${stars(rating.average)} ${Number(rating.average || 0).toFixed(1)} · ${rating.count} 条评价`
        : "☆☆☆☆☆ 暂无评分 · 还没有评价";
    } catch {
      setMessage(els.reviewMessage, "评价已提交，但评分刷新失败，请稍后刷新页面", "ok");
    }
  } catch (err) {
    setMessage(els.reviewMessage, err.message, "error");
  } finally {
    setBusy(els.reviewSubmit, false);
  }
}

function truncateLabel(text, maxLength) {
  const chars = Array.from(String(text || "").trim());
  return chars.slice(0, maxLength).join("");
}

async function createVote() {
  setMessage(els.voteMessage, "");
  const checked = [...els.voteVenues.querySelectorAll("input:checked")];
  if (checked.length < 2 || checked.length > 8) {
    setMessage(els.voteMessage, "请选择 2–8 个候选地点", "error");
    return;
  }

  const options = checked.map((box) => ({
    option_id: box.value,
    label: truncateLabel(box.dataset.label, 30),
  }));

  setBusy(els.createVote, true, "创建中……");
  try {
    const room = await api("/api/votes", {
      method: "POST",
      body: {
        title: els.voteTitle.value,
        options,
        minutes: Number(els.voteMinutes.value),
        creator: els.voteCreator.value,
      },
    });
    const link = `${window.location.origin}/vote/${encodeURIComponent(room.code)}`;
    els.shareLink.value = link;
    els.openLink.href = `/vote/${encodeURIComponent(room.code)}`;
    els.shareBox.classList.remove("hidden");
    setMessage(els.voteMessage, `投票已创建，分享码 ${room.code}`, "ok");
  } catch (err) {
    setMessage(els.voteMessage, err.message, "error");
  } finally {
    setBusy(els.createVote, false);
  }
}

async function copyLink() {
  els.shareLink.focus();
  els.shareLink.select();
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(els.shareLink.value);
      setMessage(els.voteMessage, "链接已复制", "ok");
      return;
    }
    const copied = document.execCommand("copy");
    setMessage(
      els.voteMessage,
      copied ? "链接已复制" : "已选中链接，请手动复制",
      copied ? "ok" : "",
    );
  } catch {
    setMessage(els.voteMessage, "已选中链接，请手动复制", "");
  }
}

async function markEaten(eaten) {
  const decisionId = state.current?.decision?.decision_id;
  if (!decisionId || state.feedbackBusy) return;
  state.feedbackBusy = true;
  saveFeedback(decisionId, { eaten, synced: false });
  renderFeedback();
  setMessage(els.feedbackMessage, "正在记录……");

  let finalMessage = "";
  let finalKind = "";
  try {
    await api(`/api/decisions/${encodeURIComponent(decisionId)}/feedback`, {
      method: "POST",
      body: { eaten },
    });
    saveFeedback(decisionId, { eaten, synced: true });
    finalMessage = eaten ? "已记录：我吃了" : "已记录：没吃 / 只是看看";
    finalKind = "ok";
  } catch (err) {
    if (err.code === "NOT_FOUND" || err.status === 404 || err.status === 405) {
      finalMessage = "已保存在本机；后端就餐确认接口尚未接入";
    } else {
      finalMessage = `已保存在本机；同步失败：${err.message}`;
    }
  } finally {
    state.feedbackBusy = false;
    renderFeedback();
    setMessage(els.feedbackMessage, finalMessage, finalKind);
  }
}

function bindEvents() {
  els.spin.addEventListener("click", spin);
  els.reroll.addEventListener("click", () => {
    if (!state.current) return;
    const dishId = state.current.winner.dish.id;
    if (!state.excluded.includes(dishId)) state.excluded.push(dishId);
    persistExcluded();
    spin();
  });
  els.clearExcluded.addEventListener("click", () => {
    state.excluded = [];
    persistExcluded();
    setMessage(els.filterMessage, "已清空排除列表");
  });

  for (const input of els.weightModes) {
    input.addEventListener("change", renderWeightModeHint);
  }
  for (const input of els.decisionModes) {
    input.addEventListener("change", renderDecisionModePreview);
  }

  els.reviewForm.addEventListener("submit", submitReview);
  els.ratingStars.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-rating]");
    if (button) setRating(Number(button.dataset.rating));
  });
  els.feedbackActions.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-eaten]");
    if (button) markEaten(button.dataset.eaten === "true");
  });

  els.createVote.addEventListener("click", createVote);
  els.copyLink.addEventListener("click", copyLink);
}

async function init() {
  bindEvents();
  updateExcludedHint();
  renderWeightModeHint();
  renderDecisionModePreview();
  setRating(5);
  els.historyHint.textContent = STORAGE_AVAILABLE
    ? "本浏览器最近 8 条"
    : "当前页面最近 8 条";

  if (!STORAGE_AVAILABLE) {
    els.storageNote.textContent = "浏览器本地存储不可用：匿名身份、排除记录和历史只在当前页面有效。";
    els.storageNote.classList.remove("hidden");
  }

  try {
    await loadMeta();
  } catch (err) {
    setMessage(els.filterMessage, err.message, "error");
  }
  await loadHistory();
}

init();
