/* 投票页：分享码从 URL 读取，进行中的结果每 3 秒刷新。负责人：D（前端）。
   是否截止、票数和是否平票均由后端判断；前端只负责展示和发起操作。 */
const $ = (sel) => document.querySelector(sel);

const code = decodeURIComponent(window.location.pathname.split("/").filter(Boolean).pop() || "");
const token = getOrCreateVoterToken();
const choiceKey = `campus_eats_vote_${code}`;

const els = {
  title: $("#roomTitle"),
  meta: $("#roomMeta"),
  countdown: $("#roomCountdown"),
  status: $("#roomStatus"),
  winner: $("#winnerBox"),
  resolution: $("#resolutionBox"),
  options: $("#voteOptions"),
  message: $("#voteMessage"),
  total: $("#voteTotal"),
  refresh: $("#refreshBtn"),
  tieActions: $("#tieActions"),
  extendMinutes: $("#extendMinutes"),
  extendTie: $("#extendTieBtn"),
  rematch: $("#rematchBtn"),
  tiebreak: $("#tiebreakBtn"),
  tieMessage: $("#tieMessage"),
  operator: $("#operator"),
  close: $("#closeBtn"),
};

const state = {
  current: null,
  loading: false,
  manualLoading: false,
  actionBusy: false,
  deadlineRefreshStarted: false,
  renderSignature: "",
};

function myChoice() {
  return storageGet(choiceKey);
}

function setChoice(optionId) {
  storageSet(choiceKey, optionId);
}

function currentRoom() {
  return state.current?.room || null;
}

function setResult(result) {
  const signature = JSON.stringify(result);
  const changed = signature !== state.renderSignature;
  state.current = result;
  state.renderSignature = signature;
  if (changed) render();
  return changed;
}

function isOpen() {
  return currentRoom()?.status === "OPEN";
}

function tallyFor(optionId) {
  return state.current?.tallies?.find((tally) => tally.option_id === optionId) || null;
}

function labelFor(optionId) {
  return tallyFor(optionId)?.label || optionId;
}

function updateCountdown() {
  const room = currentRoom();
  if (!room) {
    els.countdown.textContent = "";
    els.countdown.classList.remove("is-urgent");
    return;
  }
  const closes = formatTime(room.closes_at);
  if (room.status !== "OPEN") {
    els.countdown.textContent = `已于 ${closes} 截止`;
    els.countdown.classList.remove("is-urgent");
    return;
  }

  const remaining = Number(room.closes_at) - Date.now();
  els.countdown.textContent = `${formatRemaining(remaining)} · ${closes} 截止`;
  els.countdown.classList.toggle("is-urgent", remaining > 0 && remaining <= 60_000);

  if (remaining <= 0 && !state.deadlineRefreshStarted) {
    state.deadlineRefreshStarted = true;
    els.message.textContent = "已到截止时间，正在向服务器确认结果……";
    els.message.className = "message";
    load();
  }
}

function renderWinner() {
  const result = state.current;
  const room = result.room;
  const resolution = result.resolution || null;

  els.winner.className = "result-reason";
  if (resolution?.method === "RANDOM") {
    els.winner.classList.add("winner-random");
    els.winner.textContent = `随机裁决：${labelFor(resolution.decided_option_id)}。这不是实际票数获胜。`;
    return;
  }

  if (resolution?.method === "REMATCH") {
    els.winner.classList.add("winner-tie");
    els.winner.textContent = "平票已处理：已用并列项创建新一轮投票。";
    return;
  }

  if (room.status === "CLOSED") {
    if (!result.winners?.length) {
      els.winner.textContent = "投票结束，没有人投票。";
    } else if (result.tie) {
      els.winner.classList.add("winner-tie");
      const labels = result.tallies
        .filter((tally) => result.winners.includes(tally.option_id))
        .map((tally) => `${tally.label}（${tally.count} 票）`);
      els.winner.textContent = `平票：${labels.join("、")}。请选择下方后续操作。`;
    } else {
      const winner = tallyFor(result.winners[0]);
      els.winner.textContent = `结果：${winner?.label || result.winners[0]}（${winner?.count || 0} 票）`;
    }
    return;
  }

  if (!result.total_votes) {
    els.winner.textContent = "还没有人投票，先把链接发到群里吧。";
  } else if (result.tie) {
    els.winner.classList.add("winner-tie");
    els.winner.textContent = "当前平票，还差一票就能定下来。";
  } else {
    const leader = tallyFor(result.winners[0]);
    els.winner.textContent = `当前领先：${leader?.label || result.winners[0]}（${leader?.count || 0} 票）`;
  }
}

function renderResolution() {
  const resolution = state.current?.resolution;
  clear(els.resolution);
  if (!resolution) {
    els.resolution.classList.add("hidden");
    return;
  }

  const methodLabels = {
    EXTEND: "已延长投票",
    REMATCH: "已发起新一轮",
    RANDOM: "随机裁决",
  };
  const header = el("div", "resolution-head");
  header.appendChild(el("strong", null, methodLabels[resolution.method] || "平票处理结果"));
  header.appendChild(el("span", "hint", formatTime(resolution.at)));
  els.resolution.appendChild(header);

  const detail = el("p", "hint");
  if (resolution.method === "RANDOM" && resolution.decided_option_id) {
    detail.textContent = `裁决选项：${labelFor(resolution.decided_option_id)}；票数未被改写。`;
  } else if (resolution.method === "EXTEND") {
    detail.textContent = "原选票已保留，投票将在新的截止时间结束。";
  } else if (resolution.method === "REMATCH") {
    detail.textContent = "旧房间保持已结束，原票不会自动带入新一轮。";
  }
  els.resolution.appendChild(detail);

  if (resolution.new_room_code) {
    const link = el("a", "btn btn-primary btn-small", "打开新一轮");
    link.href = `/vote/${encodeURIComponent(resolution.new_room_code)}`;
    els.resolution.appendChild(link);
  }

  if (resolution.operator) {
    els.resolution.appendChild(el("span", "hint", `操作人：${resolution.operator}`));
  }
  els.resolution.classList.remove("hidden");
}

function renderTieActions() {
  const result = state.current;
  const shouldShow = Boolean(
    result
    && result.room.status === "CLOSED"
    && result.tie
    && !result.resolution,
  );
  els.tieActions.classList.toggle("hidden", !shouldShow);
  if (!shouldShow) {
    setMessage(els.tieMessage, "");
  }
}

function render() {
  const result = state.current;
  if (!result?.room) return;
  const room = result.room;

  document.title = `${room.title} · 聚餐投票`;
  els.title.textContent = room.title;
  els.meta.textContent = `发起人 ${room.creator} · 共 ${room.options.length} 个候选地点`;
  els.status.textContent = room.status === "OPEN" ? "进行中" : "已结束";
  els.status.className = room.status === "OPEN"
    ? "badge badge-green"
    : result.tie
      ? "badge badge-amber"
      : "badge";
  els.total.textContent = room.status === "OPEN"
    ? `共 ${result.total_votes} 票 · 结果每 3 秒刷新`
    : `共 ${result.total_votes} 票`;

  renderWinner();
  renderResolution();
  renderTieActions();
  updateCountdown();

  const mine = myChoice();
  clear(els.options);
  const top = Math.max(0, ...result.tallies.map((tally) => Number(tally.count) || 0));
  for (const tally of result.tallies) {
    const card = el("div", "vote-option");
    const head = el("div", "vote-option-head");
    const name = el("div", "vote-option-name");
    name.appendChild(el("strong", null, tally.label));
    if (tally.option_id === mine) {
      name.appendChild(el("span", "badge badge-green", "我已投"));
    }
    head.appendChild(name);

    const count = el("span", "badge", `${tally.count} 票`);
    if (tally.count === top && top > 0) count.classList.add("badge-accent");
    head.appendChild(count);
    card.appendChild(head);

    const percent = result.total_votes
      ? Math.round((Number(tally.count) / Number(result.total_votes)) * 100)
      : 0;
    const barWrap = el("div", "vote-bar");
    barWrap.setAttribute("role", "progressbar");
    barWrap.setAttribute("aria-label", `${tally.label}得票比例`);
    barWrap.setAttribute("aria-valuemin", "0");
    barWrap.setAttribute("aria-valuemax", "100");
    barWrap.setAttribute("aria-valuenow", String(percent));
    const bar = el("div", "vote-bar-fill");
    bar.style.width = `${percent}%`;
    barWrap.appendChild(bar);
    card.appendChild(barWrap);

    const actions = el("div", "vote-option-actions");
    const voteButton = el(
      "button",
      "btn btn-primary btn-small",
      tally.option_id === mine ? "已投这一项" : mine ? "改投它" : "投它",
    );
    voteButton.type = "button";
    voteButton.dataset.option = tally.option_id;
    voteButton.setAttribute("aria-pressed", String(tally.option_id === mine));
    voteButton.disabled = !isOpen() || state.actionBusy || tally.option_id === mine;
    voteButton.addEventListener("click", () => cast(tally.option_id));
    actions.appendChild(voteButton);
    actions.appendChild(el("span", "hint", `${percent}%`));
    card.appendChild(actions);
    els.options.appendChild(card);
  }
  syncControls();
}

function syncControls() {
  const hasRoom = Boolean(currentRoom());
  const open = isOpen();
  els.refresh.disabled = state.manualLoading;
  els.operator.disabled = !hasRoom || state.actionBusy;
  els.close.disabled = !hasRoom || !open || state.actionBusy;
  els.extendMinutes.disabled = state.actionBusy;
  els.extendTie.disabled = state.actionBusy;
  els.rematch.disabled = state.actionBusy;
  els.tiebreak.disabled = state.actionBusy;

  const mine = myChoice();
  for (const button of els.options.querySelectorAll("button[data-option]")) {
    const optionId = button.dataset.option;
    button.disabled = !open || state.actionBusy || optionId === mine;
  }
}

function renderNotFound(message) {
  state.current = null;
  state.renderSignature = "";
  document.title = "投票不存在 · 聚餐投票";
  els.title.textContent = "投票不存在";
  els.meta.textContent = "请检查分享链接或让发起人重新生成链接。";
  els.countdown.textContent = "";
  els.status.textContent = "未找到";
  els.status.className = "badge badge-danger";
  els.winner.classList.add("hidden");
  els.resolution.classList.add("hidden");
  els.tieActions.classList.add("hidden");
  els.total.textContent = "";
  clear(els.options);
  setMessage(els.message, message || "投票不存在", "error");
  syncControls();
}

async function load({ background = false } = {}) {
  if (!code || state.loading) return;
  if (background && currentRoom()?.status === "CLOSED") return;

  state.loading = true;
  if (!background) {
    state.manualLoading = true;
    syncControls();
  }
  try {
    const result = await api(`/api/votes/${encodeURIComponent(code)}`);
    setResult(result);
    state.deadlineRefreshStarted = Boolean(
      result.room?.status === "OPEN"
      && Number(result.room?.closes_at) <= Date.now(),
    );
    if (!background || els.message.classList.contains("error")) {
      setMessage(els.message, "");
    }
  } catch (err) {
    if (err.code === "NOT_FOUND" || err.status === 404) {
      renderNotFound(err.message);
    } else if (!background || !state.current) {
      setMessage(els.message, err.message, "error");
    }
    if (!state.current) {
      els.title.textContent = err.code === "NOT_FOUND" ? "投票不存在" : "暂时无法加载投票";
      els.status.textContent = err.code === "NOT_FOUND" ? "未找到" : "加载失败";
      els.status.className = err.code === "NOT_FOUND" ? "badge badge-danger" : "badge badge-amber";
    }
  } finally {
    state.loading = false;
    state.manualLoading = false;
    syncControls();
  }
}

async function cast(optionId) {
  if (!isOpen() || state.actionBusy || optionId === myChoice()) return;
  const changing = Boolean(myChoice());
  state.actionBusy = true;
  syncControls();
  setMessage(els.message, "正在提交选票……");
  try {
    const result = await api(`/api/votes/${encodeURIComponent(code)}/ballots`, {
      method: "POST",
      body: { voter_token: token, option_id: optionId },
    });
    setChoice(optionId);
    setResult(result);
    setMessage(els.message, changing ? "改票成功，总票数不变" : "投票成功", "ok");
  } catch (err) {
    setMessage(els.message, err.message, "error");
    if (err.code === "INVALID_STATE") load({ background: true });
  } finally {
    state.actionBusy = false;
    syncControls();
  }
}

function operatorValue() {
  const value = els.operator.value.trim();
  if (!value) {
    setMessage(els.message, "请填写操作人", "error");
    els.operator.focus();
    return "";
  }
  return value;
}

async function closeRoom() {
  if (!isOpen() || state.actionBusy) return;
  const operator = operatorValue();
  if (!operator) return;
  if (!window.confirm("确定结束这次投票吗？结束后不能再投票。")) return;

  state.actionBusy = true;
  syncControls();
  setMessage(els.message, "正在结束投票……");
  try {
    const result = await api(`/api/votes/${encodeURIComponent(code)}/close`, {
      method: "POST",
      body: { operator },
    });
    setResult(result);
    setMessage(els.message, "投票已结束", "ok");
  } catch (err) {
    setMessage(els.message, err.message, "error");
    if (err.code === "INVALID_STATE") await load({ background: true });
  } finally {
    state.actionBusy = false;
    syncControls();
  }
}

async function resolveTie(method) {
  if (!state.current || state.actionBusy) return;
  if (state.current.room.status !== "CLOSED" || !state.current.tie) {
    setMessage(els.tieMessage, "当前投票不是可处理的平票状态", "error");
    return;
  }

  const operator = operatorValue();
  if (!operator) return;
  const extensionMinutes = Number(els.extendMinutes.value) || 10;
  const extensionLabel = `${extensionMinutes} 分钟`;

  const configs = {
    EXTEND: {
      path: "extend",
      body: { operator, minutes: extensionMinutes },
      confirmText: `确定延长 ${extensionLabel}吗？原选票会保留。`,
    },
    REMATCH: {
      path: "rematch",
      body: { operator },
      confirmText: "确定只用并列项创建新一轮吗？旧房间会保持已结束。",
    },
    RANDOM: {
      path: "tiebreak",
      body: { operator, method: "RANDOM" },
      confirmText: "确定从并列项中随机裁决吗？结果会标注为“随机裁决”。",
    },
  };
  const config = configs[method];
  if (!config || !window.confirm(config.confirmText)) return;

  state.actionBusy = true;
  syncControls();
  setMessage(els.tieMessage, "正在处理平票……");
  try {
    const result = await api(`/api/votes/${encodeURIComponent(code)}/${config.path}`, {
      method: "POST",
      body: config.body,
    });
    setResult(result);
    const successText = {
      EXTEND: `投票已延长 ${extensionLabel}，原票数保留`,
      REMATCH: result.resolution?.new_room_code
        ? `新一轮已创建，分享码 ${result.resolution.new_room_code}`
        : "新一轮已创建",
      RANDOM: `随机裁决：${labelFor(result.resolution?.decided_option_id)}`,
    }[method];
    setMessage(els.message, successText, "ok");
  } catch (err) {
    const message = err.code === "NOT_FOUND" || err.status === 404 || err.status === 405
      ? "当前后端尚未接入平票后续接口，请先完成 v0.3 后端联调"
      : err.message;
    setMessage(els.tieMessage, message, "error");
  } finally {
    state.actionBusy = false;
    syncControls();
  }
}

els.refresh.addEventListener("click", () => load());
els.close.addEventListener("click", closeRoom);
els.extendTie.addEventListener("click", () => resolveTie("EXTEND"));
els.rematch.addEventListener("click", () => resolveTie("REMATCH"));
els.tiebreak.addEventListener("click", () => resolveTie("RANDOM"));

if (!code) {
  renderNotFound("链接里没有投票码");
} else {
  syncControls();
  load();
  window.setInterval(() => {
    if (!state.current || currentRoom()?.status === "OPEN") {
      load({ background: true });
    }
  }, 3000);
  window.setInterval(updateCountdown, 1000);
}
