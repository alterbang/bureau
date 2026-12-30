const LIMIT_LABELS = {
  primary: "usage.limits.primary",
  secondary: "usage.limits.secondary",
  five_hour: "usage.limits.five_hour",
  seven_day: "usage.limits.seven_day",
  seven_day_opus: "usage.limits.seven_day_opus",
  seven_day_sonnet: "usage.limits.seven_day_sonnet",
};

export function createStatistics({
  document, window, fetch, providerDefinition, providerDisplayName, getProviders,
  isProviderAvailable, getListedChats,
  statisticsMonth, statisticsChart, statisticsDaysTable, statisticsModelsTable,
  statisticsSessionsTable, statisticsPricesTable, sessionStatisticsDetails,
  onSummary = () => {},
}) {
let statisticsPage = 1;
let statisticsModelsLoaded = false;
let statisticsLocalRequest = 0;
let statisticsAccountRequest = 0;
let statisticsProvider = null;
function statisticsAmount(item) {
  return item.credits;
}

function statisticsUnit() {
  return "AI Credits";
}

function meter(label, percent, detail) {
  const formatted = new Intl.NumberFormat(window.bureauI18n.language, {
    style: "percent", maximumFractionDigits: 1,
  }).format(percent / 100);
  const element = document.createElement("div");
  element.className = "usage-meter";
  const heading = document.createElement("p");
  const name = document.createElement("span");
  name.textContent = label;
  const value = document.createElement("strong");
  value.textContent = formatted;
  heading.append(name, value);
  const track = document.createElement("div");
  track.className = "usage-meter-track";
  const fill = document.createElement("i");
  fill.style.width = `${Math.min(100, Math.max(0, percent))}%`;
  track.append(fill);
  const note = document.createElement("small");
  note.textContent = detail;
  element.append(heading, track, note);
  if (percent >= 80) element.classList.add("is-high");
  return element;
}

// Providers that declare some statistics; the enabled ones come first.
function statisticsProviders() {
  return getProviders().filter((provider) => provider.statistics?.length)
    .sort((left, right) => isProviderAvailable(right.id) - isProviderAvailable(left.id));
}

// A window that has already reset no longer describes the current usage.
function currentWindows(limits) {
  return (limits?.windows || []).filter((item) => item.resets_at === null
    || item.resets_at * 1000 > Date.now());
}

function limitLabel(item) {
  const { t } = window.bureauI18n;
  const duration = item.duration_minutes && ["primary", "secondary"].includes(item.id)
    ? t("usage.limits.minutes", { minutes: item.duration_minutes })
    : t(LIMIT_LABELS[item.id]);
  return item.name ? `${item.name} · ${duration}` : duration;
}

async function loadCodexAccountStatistics() {
  const status = document.getElementById("codexAccountStatisticsStatus");
  const summary = document.getElementById("codexAccountStatisticsSummary");
  summary.replaceChildren();
  status.textContent = window.bureauI18n.t("stats.codex.loading");
  try {
    const data = await statisticsRequest("/api/statistics/codex/account");
    const values = [
      [window.bureauI18n.t("stats.codex.total_tokens"), data.summary?.lifetimeTokens],
      [window.bureauI18n.t("stats.codex.peak_daily"), data.summary?.peakDailyTokens],
      [window.bureauI18n.t("stats.codex.current_streak"), data.summary?.currentStreakDays],
      [window.bureauI18n.t("stats.codex.longest_streak"), data.summary?.longestStreakDays],
    ];
    for (const [label, value] of values) {
      const item = document.createElement("div");
      const heading = document.createElement("span");
      heading.textContent = label;
      const amount = document.createElement("strong");
      amount.textContent = value === null || value === undefined
        ? window.bureauI18n.t("common.unavailable")
        : new Intl.NumberFormat(window.bureauI18n.language).format(value);
      item.append(heading, amount);
      summary.appendChild(item);
    }
    const daily = Array.isArray(data.dailyUsageBuckets) ? data.dailyUsageBuckets : null;
    status.textContent = daily
      ? window.bureauI18n.t("stats.codex.daily_days", { count: daily.length })
      : window.bureauI18n.t("stats.codex.daily_unavailable");
  } catch (error) {
    status.textContent = window.bureauI18n.t(
      "stats.codex.error", { error: error.message },
    );
  }
}

async function loadPlanLimits() {
  const { t, language } = window.bureauI18n;
  const provider = statisticsProvider;
  const status = document.getElementById("planLimitsStatus");
  const summary = document.getElementById("planLimitsSummary");
  summary.replaceChildren();
  status.textContent = t("common.loading");
  const time = (seconds) => new Date(seconds * 1000).toLocaleString(language, {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
  try {
    const { usage_limits: limits } = await statisticsRequest(
      `/api/statistics/${encodeURIComponent(provider)}/limits`,
    );
    if (provider !== statisticsProvider) return;
    const windows = currentWindows(limits);
    summary.replaceChildren(...windows.map((item) => meter(
      limitLabel(item), item.used_percent,
      item.resets_at === null ? "" : t("usage.limits.reset", { time: time(item.resets_at) }),
    )));
    status.textContent = windows.length
      ? `${t("usage.limits.updated")}: ${time(limits.updated_at)}` : t("common.unavailable");
  } catch (error) {
    if (provider !== statisticsProvider) return;
    status.textContent = error.message;
  }
}

function formatStatisticsAmount(value) {
  return formatStatisticsCredits(value);
}

function formatStatisticsCredits(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) {
    return window.bureauI18n.t("stats.notAvailable");
  }
  return new Intl.NumberFormat(window.bureauI18n.language, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Number(value));
}

function formatStatisticsTokens(value) {
  return Number.isSafeInteger(value)
    ? new Intl.NumberFormat(window.bureauI18n.language).format(value)
    : window.bureauI18n.t("stats.notAvailable");
}

async function statisticsRequest(url) {
  const response = await fetch(url, { cache: "no-store" });
  if (response.status === 401) {
    window.location.href = "/login.html";
    throw new Error(window.bureauI18n.t("app.session.expired"));
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || window.bureauI18n.t("common.httpError", { status: response.status }));
  return result;
}

function statisticsCell(row, value, className = "") {
  const cell = document.createElement("td");
  cell.textContent = value;
  if (className) cell.className = className;
  row.appendChild(cell);
  return cell;
}

function populateStatisticsMonths(selectedMonth) {
  if (statisticsMonth.value) return;
  const [year, month] = selectedMonth.split("-").map(Number);
  const options = [];
  for (let offset = 0; offset < 13; offset += 1) {
    const date = new Date(Date.UTC(year, month - 1 - offset, 1));
    const value = `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}`;
    options.push(value);
  }
  statisticsMonth.replaceChildren();
  for (const value of options) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = new Intl.DateTimeFormat(window.bureauI18n.language, {
      month: "long", year: "numeric", timeZone: "UTC",
    }).format(new Date(`${value}-01T00:00:00Z`));
    statisticsMonth.appendChild(option);
  }
  statisticsMonth.value = selectedMonth;
}

function renderStatisticsSummary(total) {
  const summary = document.getElementById("localStatisticsSummary");
  summary.replaceChildren();
  const items = [
    [statisticsUnit(), statisticsAmount(total), total.cost_partial],
    [window.bureauI18n.t("stats.token.input"), total.tokens.input, total.tokens_partial.input],
    [window.bureauI18n.t("stats.token.output"), total.tokens.output, total.tokens_partial.output],
    [window.bureauI18n.t("stats.token.cacheRead"), total.tokens.cache_read, total.tokens_partial.cache_read],
    [window.bureauI18n.t("stats.token.cacheWrite"), total.tokens.cache_write, total.tokens_partial.cache_write],
  ];
  for (const [label, value, partial] of items) {
    const card = document.createElement("div");
    const title = document.createElement("span");
    title.textContent = label;
    const amount = document.createElement("strong");
    amount.textContent = label === statisticsUnit()
      ? formatStatisticsAmount(value)
      : formatStatisticsTokens(value);
    if (partial) {
      amount.textContent += ` · ${window.bureauI18n.t("stats.partial")}`;
    }
    card.append(title, amount);
    summary.appendChild(card);
  }
}

function renderStatisticsChart(days) {
  statisticsChart.replaceChildren();
  statisticsChart.style.gridTemplateColumns = `repeat(${Math.max(days.length, 1)}, minmax(0, 1fr))`;
  if (!days.length) {
    statisticsChart.textContent = window.bureauI18n.t("stats.noDays");
    return;
  }
  const values = days.map((day) => statisticsAmount(day) === null ? 0 : Number(statisticsAmount(day)));
  const max = Math.max(0, ...values);
  for (const [index, day] of days.entries()) {
    const column = document.createElement("div");
    column.className = "statistics-day";
    const value = statisticsAmount(day) === null ? null : Number(statisticsAmount(day));
    if (value && value === max) column.classList.add("is-max");
    const number = document.createElement("span");
    number.className = "statistics-day-value";
    number.textContent = formatStatisticsAmount(statisticsAmount(day));
    const bar = document.createElement("button");
    bar.type = "button";
    bar.className = "statistics-bar";
    const dayNumber = Number(day.date.slice(-2));
    bar.setAttribute("aria-label", window.bureauI18n.t("stats.chartDay", {
      date: day.date,
      value: number.textContent,
      unit: statisticsUnit(),
      partial: day.cost_partial ? `, ${window.bureauI18n.t("stats.partial")}` : "",
    }));
    const fill = document.createElement("span");
    fill.className = "statistics-bar-fill";
    const height = value === null || value === 0 || max === 0
      ? 0 : Math.max(3, (value / max) * 100);
    fill.style.height = `${height}%`;
    if (value === null) bar.classList.add("is-unavailable");
    bar.appendChild(fill);
    const dayLabel = document.createElement("span");
    dayLabel.className = "statistics-day-label";
    dayLabel.textContent = String(dayNumber);
    column.append(number, bar, dayLabel);
    statisticsChart.appendChild(column);

    const row = document.createElement("tr");
    statisticsCell(row, day.date);
    statisticsCell(row, formatStatisticsAmount(statisticsAmount(day)));
    statisticsCell(row, String(day.events));
    statisticsCell(row, statisticsAmount(day) === null
      ? window.bureauI18n.t("stats.costUnavailable")
      : day.cost_partial
        ? window.bureauI18n.t("stats.partial")
        : window.bureauI18n.t("stats.recorded"));
    statisticsDaysTable.appendChild(row);
  }
}

function renderStatisticsModels(models) {
  statisticsModelsTable.replaceChildren();
  for (const model of models) {
    const row = document.createElement("tr");
    statisticsCell(row, model.model || window.bureauI18n.t("stats.modelUnavailable"));
    statisticsCell(row, formatStatisticsAmount(statisticsAmount(model)));
    statisticsCell(row, formatStatisticsTokens(model.tokens.input));
    statisticsCell(row, formatStatisticsTokens(model.tokens.output));
    statisticsCell(row, String(model.events));
    const partial = model.cost_partial
      || Object.values(model.tokens_partial).some(Boolean);
    statisticsCell(row, window.bureauI18n.t(partial ? "stats.partial" : "stats.complete"));
    statisticsModelsTable.appendChild(row);
  }
}

function renderStatisticsSessions(sessions, pagination) {
  statisticsSessionsTable.replaceChildren();
  const titlesById = new Map(getListedChats().map((chat) => [chat.id, chat.title]));
  for (const item of sessions) {
    const row = document.createElement("tr");
    const title = item.title || titlesById.get(item.session_id);
    statisticsCell(
      row,
      typeof title === "string" && title.trim()
        ? title : window.bureauI18n.t("stats.titleUnavailable"),
      "statistics-session-title",
    );
    statisticsCell(row, formatStatisticsAmount(statisticsAmount(item)));
    statisticsCell(row, String(item.events));
    statisticsCell(row, window.bureauI18n.t(item.cost_partial ? "stats.partial" : "stats.complete"));
    const detailCell = document.createElement("td");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = window.bureauI18n.t("stats.sdkDetails");
    button.disabled = !item.session_id;
    button.addEventListener("click", () => loadSessionStatistics(item.session_id));
    detailCell.appendChild(button);
    row.appendChild(detailCell);
    statisticsSessionsTable.appendChild(row);
  }
  const status = document.getElementById("statisticsPageStatus");
  const pages = pagination.pages;
  status.textContent = window.bureauI18n.t("stats.sessions.pagination", {
    page: pagination.page,
    pages: Math.max(pages, 1),
    count: pagination.total,
  });
  document.getElementById("statisticsPreviousPage").disabled = pagination.page <= 1;
  document.getElementById("statisticsNextPage").disabled =
    pagination.page >= pages || pages === 0;
}

async function loadLocalStatistics(refresh = false) {
  const requestId = ++statisticsLocalRequest;
  const status = document.getElementById("localStatisticsStatus");
  status.textContent = window.bureauI18n.t("stats.local.loading");
  statisticsDaysTable.replaceChildren();
  const params = new URLSearchParams({ page: String(statisticsPage), page_size: "20" });
  if (statisticsMonth.value) params.set("month", statisticsMonth.value);
  if (refresh) params.set("refresh", "1");
  try {
    const data = await statisticsRequest(`/api/statistics/local?${params}`);
    if (requestId !== statisticsLocalRequest) return;
    populateStatisticsMonths(data.period.month);
    renderStatisticsSummary(data.total);
    const coverageLabels = {
      parziale: window.bureauI18n.t("stats.local.coverage.partial"),
      non_disponibile: window.bureauI18n.t("stats.local.coverage.unavailable"),
    };
    document.getElementById("localStatisticsCoverage").textContent =
      data.coverage.invalid_timestamps
        ? window.bureauI18n.t("stats.local.coverage.invalid", {
          scope: data.scope,
          timezone: data.timezone,
          status: coverageLabels[data.coverage.status] || data.coverage.status,
          message: data.coverage.message,
          count: data.coverage.invalid_timestamps,
        })
        : window.bureauI18n.t("stats.local.coverage", {
          scope: data.scope,
          timezone: data.timezone,
          status: coverageLabels[data.coverage.status] || data.coverage.status,
          message: data.coverage.message,
        });
    renderStatisticsChart(data.days);
    renderStatisticsModels(data.models);
    renderStatisticsSessions(data.sessions, data.pagination);
    if (data.events === 0 && data.coverage.invalid_timestamps > 0) {
      status.textContent = window.bureauI18n.t("stats.local.invalid_timestamps");
    } else if (data.events === 0) {
      status.textContent = window.bureauI18n.t("stats.local.empty");
    } else if (data.total.cost_partial) {
      status.textContent = window.bureauI18n.t(
        "stats.local.partial_cost", { count: data.events },
      );
    } else {
      status.textContent = window.bureauI18n.t(
        "stats.local.events", { count: data.events },
      );
    }
  } catch (error) {
    if (requestId !== statisticsLocalRequest) return;
    status.textContent = window.bureauI18n.t(
      "stats.local.error", { error: error.message },
    );
    document.getElementById("localStatisticsCoverage").textContent = "";
    document.getElementById("localStatisticsSummary").replaceChildren();
    statisticsChart.replaceChildren();
    statisticsModelsTable.replaceChildren();
    statisticsSessionsTable.replaceChildren();
    statisticsDaysTable.replaceChildren();
    document.getElementById("statisticsPageStatus").textContent = "";
  }
}

function renderAccountStatistics(data) {
  const container = document.getElementById("accountStatisticsQuotas");
  container.replaceChildren();
  const labels = {
    premium_interactions: window.bureauI18n.t("stats.quota.premiumInteractions"),
    premium_models: window.bureauI18n.t("stats.quota.premiumModels"),
  };
  for (const quota of data.quotas.filter(
    (item) => item.type !== "chat" && item.type !== "completions",
  )) {
    const card = document.createElement("section");
    const label = labels[quota.type] || quota.type;
    const usage = quota.unlimited
      ? window.bureauI18n.t("stats.quota.unlimitedUsage", {
        used: formatStatisticsTokens(quota.used),
      })
      : window.bureauI18n.t("stats.quota.usage", {
        used: formatStatisticsTokens(quota.used),
        entitlement: formatStatisticsTokens(quota.entitlement),
      });
    if (!quota.unlimited && quota.entitlement > 0) {
      card.appendChild(meter(label, 100 - quota.remaining_percentage, usage));
    } else {
      const title = document.createElement("h4");
      title.textContent = label;
      const amount = document.createElement("p");
      amount.textContent = usage;
      card.append(title, amount);
    }
    const remaining = document.createElement("p");
    remaining.textContent = quota.unlimited
      ? window.bureauI18n.t("stats.quota.noLimit")
      : quota.entitlement === 0
        ? window.bureauI18n.t("stats.quota.noneIncluded")
        : window.bureauI18n.t("stats.quota.remaining", {
          percentage: formatStatisticsCredits(quota.remaining_percentage),
        });
    card.appendChild(remaining);
    const reset = document.createElement("p");
    const date = quota.reset_date ? new Date(quota.reset_date) : null;
    reset.textContent = date && Number.isFinite(date.getTime())
      ? window.bureauI18n.t("stats.quota.renewal", {
        date: date.toLocaleDateString(window.bureauI18n.language),
      })
      : window.bureauI18n.t("stats.quota.renewalUnavailable");
    card.appendChild(reset);
    const overage = document.createElement("p");
    overage.textContent = window.bureauI18n.t("stats.quota.overage", {
      count: formatStatisticsCredits(quota.overage),
      allowed: window.bureauI18n.t(
        quota.overage_allowed ? "stats.quota.overageAllowed" : "stats.quota.overageDenied",
      ),
      usage: quota.usage_allowed
        ? window.bureauI18n.t("stats.quota.usageAllowed")
        : "",
    });
    card.appendChild(overage);
    container.appendChild(card);
  }
}

async function loadAccountStatistics() {
  const requestId = ++statisticsAccountRequest;
  const status = document.getElementById("accountStatisticsStatus");
  status.textContent = window.bureauI18n.t("stats.account.loading");
  document.getElementById("accountStatisticsQuotas").replaceChildren();
  try {
    const data = await statisticsRequest("/api/statistics/account");
    if (requestId !== statisticsAccountRequest) return;
    renderAccountStatistics(data);
    status.textContent = data.message;
  } catch (error) {
    if (requestId !== statisticsAccountRequest) return;
    status.textContent = window.bureauI18n.t(
      "stats.account.error", { error: error.message },
    );
  }
}

async function loadModelPrices(refresh = false) {
  if (statisticsModelsLoaded && !refresh) return;
  const status = document.getElementById("statisticsPricesStatus");
  status.textContent = window.bureauI18n.t("stats.models.loading");
  statisticsPricesTable.replaceChildren();
  try {
    const data = await statisticsRequest(
      `/api/statistics/models${refresh ? "?refresh=1" : ""}`,
    );
    for (const model of data.models) {
      const row = document.createElement("tr");
      const prices = model.billing.token_prices;
      statisticsCell(row, model.name || model.id);
      statisticsCell(row, formatStatisticsCredits(prices.input_price));
      statisticsCell(row, formatStatisticsCredits(prices.output_price));
      statisticsCell(row, formatStatisticsCredits(
        prices.cache_read_price ?? prices.cache_price,
      ));
      statisticsCell(row, formatStatisticsTokens(prices.batch_size));
      statisticsCell(row, formatStatisticsCredits(model.billing.multiplier));
      statisticsPricesTable.appendChild(row);
    }
    statisticsModelsLoaded = true;
    status.textContent = data.models.length
      ? window.bureauI18n.t("stats.models.loaded", {
        count: data.models.length,
        date: new Date(data.observed_at).toLocaleString(window.bureauI18n.language),
      })
      : window.bureauI18n.t("stats.models.empty");
  } catch (error) {
    status.textContent = window.bureauI18n.t(
      "stats.models.error", { error: error.message },
    );
  }
}

function renderSessionStatistics(data) {
  const content = document.getElementById("sessionStatisticsContent");
  content.replaceChildren();
  const summary = document.createElement("p");
  summary.textContent = window.bureauI18n.t("stats.session.summary", {
    credits: formatStatisticsCredits(data.credits),
    input: formatStatisticsTokens(data.tokens.input),
    output: formatStatisticsTokens(data.tokens.output),
  });
  content.appendChild(summary);
  const list = document.createElement("ul");
  for (const model of data.models) {
    const item = document.createElement("li");
    item.textContent = window.bureauI18n.t("stats.session.model", {
      model: model.model || window.bureauI18n.t("stats.modelUnavailable"),
      credits: formatStatisticsCredits(model.credits),
      input: formatStatisticsTokens(model.input_tokens),
      output: formatStatisticsTokens(model.output_tokens),
    });
    list.appendChild(item);
  }
  if (data.models.length) content.appendChild(list);
  const context = document.createElement("p");
  if (data.context.status === "disponibile") {
    const value = data.context.data;
    context.textContent = window.bureauI18n.t("stats.context.available", {
      model: value.model ? ` (${value.model})` : "",
      used: formatStatisticsTokens(value.total_tokens),
      limit: formatStatisticsTokens(value.limit),
    });
  } else if (data.context.status === "non_inizializzato") {
    context.textContent = window.bureauI18n.t("stats.context.uninitialized");
  } else {
    context.textContent = window.bureauI18n.t("stats.context.unavailable");
  }
  content.appendChild(context);
}

async function loadSessionStatistics(sessionId) {
  sessionStatisticsDetails.hidden = false;
  document.getElementById("sessionStatisticsTitle").focus();
  const status = document.getElementById("sessionStatisticsStatus");
  status.textContent = window.bureauI18n.t("stats.session.loading");
  document.getElementById("sessionStatisticsContent").replaceChildren();
  try {
    const data = await statisticsRequest(
      `/api/statistics/sessions/${encodeURIComponent(sessionId)}`,
    );
    renderSessionStatistics(data);
    status.textContent = window.bureauI18n.t("stats.session.observed", {
      session: sessionId,
      date: new Date(data.observed_at).toLocaleString(window.bureauI18n.language),
    });
  } catch (error) {
    status.textContent = window.bureauI18n.t(
      "stats.session.error", { error: error.message },
    );
  }
}

async function refreshStatistics(refresh = false) {
  const updated = document.getElementById("statisticsUpdatedAt");
  const statistics = providerDefinition(statisticsProvider)?.statistics || [];
  await Promise.all([
    ...(statistics.includes("copilot_account") ? [loadAccountStatistics()] : []),
    ...(statistics.includes("codex_account") ? [loadCodexAccountStatistics()] : []),
    ...(statistics.includes("plan_limits") ? [loadPlanLimits()] : []),
    ...(statistics.includes("local") ? [loadLocalStatistics(refresh)] : []),
  ]);
  updated.textContent = window.bureauI18n.t("stats.updated", {
    date: new Date().toLocaleString(window.bureauI18n.language),
  });
  if (statistics.includes("model_prices")
      && document.getElementById("statisticsPricesDetails").open && refresh) {
    await loadModelPrices(true);
  }
}

// The index shows the weekly limit when known, otherwise who has statistics.
async function loadUsageSummary() {
  const { t, language } = window.bureauI18n;
  const providers = statisticsProviders();
  onSummary(providers.filter((provider) => isProviderAvailable(provider.id))
    .map((provider) => providerDisplayName(provider.id)).join(", "));
  const limited = providers.find((provider) => provider.statistics.includes("plan_limits")
    && isProviderAvailable(provider.id));
  if (!limited) return;
  try {
    const { usage_limits: limits } = await statisticsRequest(
      `/api/statistics/${encodeURIComponent(limited.id)}/limits`,
    );
    const windows = currentWindows(limits);
    const item = windows.find((entry) => entry.id === "seven_day") || windows[0];
    if (!item) return;
    onSummary(t("usage.limits.summary", {
      provider: providerDisplayName(limited.id),
      window: limitLabel(item),
      percent: new Intl.NumberFormat(language, { style: "percent" }).format(item.used_percent / 100),
    }));
  } catch (error) {
    // The page itself reports the error; the index keeps the provider names.
    console.warn(error);
  }
}

function showStatistics() {
  const providers = statisticsProviders();
  const provider = providers.find((item) => item.id === statisticsProvider) || providers[0];
  if (provider) openStatistics(provider.id);
}

function openStatistics(provider) {
  if (provider !== statisticsProvider) {
    statisticsPage = 1;
    statisticsMonth.replaceChildren();
    statisticsMonth.value = "";
  }
  statisticsProvider = provider;
  const definition = providerDefinition(provider);
  const statistics = definition?.statistics || [];
  statisticsLocalRequest += 1;
  statisticsAccountRequest += 1;
  document.querySelectorAll("[data-statistics-provider]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.statisticsProvider === provider));
  });
  document.getElementById("accountStatisticsTitle").textContent =
    window.bureauI18n.t("stats.account.monthlyQuota");
  document.getElementById("accountStatisticsQuotas").replaceChildren();
  document.getElementById("accountStatisticsStatus").textContent =
    window.bureauI18n.t("stats.account.loading");
  document.getElementById("codexAccountStatisticsCard").hidden =
    !statistics.includes("codex_account");
  document.getElementById("planLimitsCard").hidden =
    !statistics.includes("plan_limits");
  document.getElementById("accountStatisticsCard").hidden =
    !statistics.includes("copilot_account");
  document.getElementById("localStatisticsCard").hidden =
    !statistics.includes("local");
  document.getElementById("statisticsPricesCard").hidden =
    !statistics.includes("model_prices");
  sessionStatisticsDetails.hidden = true;
  for (const id of [
    "localStatisticsSummary", "localStatisticsCoverage", "statisticsPageStatus",
  ]) {
    document.getElementById(id).replaceChildren();
  }
  for (const table of [statisticsChart, statisticsDaysTable, statisticsModelsTable, statisticsSessionsTable]) {
    table.replaceChildren();
  }
  for (const id of ["statisticsDaysTable", "statisticsModelsTable", "statisticsSessionsTable"]) {
    document.getElementById(id).querySelectorAll("th")[1].textContent = statisticsUnit();
  }
  document.querySelector("#statisticsModelsTable caption").textContent =
    window.bureauI18n.t("stats.models.caption", { unit: statisticsUnit() });
  statisticsChart.setAttribute("aria-label", window.bureauI18n.t(
    "stats.chart.aria", { unit: statisticsUnit() },
  ));
  void refreshStatistics();
}

document.getElementById("statisticsRefreshBtn").addEventListener("click", () => {
  void refreshStatistics(true);
});
statisticsMonth.addEventListener("change", () => {
  statisticsPage = 1;
  void loadLocalStatistics();
});
document.getElementById("statisticsPreviousPage").addEventListener("click", () => {
  statisticsPage = Math.max(1, statisticsPage - 1);
  void loadLocalStatistics();
});
document.getElementById("statisticsNextPage").addEventListener("click", () => {
  statisticsPage += 1;
  void loadLocalStatistics();
});
document.getElementById("statisticsPricesDetails").addEventListener("toggle", (event) => {
  if (event.currentTarget.open) void loadModelPrices();
});
document.getElementById("statisticsPricesRefresh").addEventListener("click", () => {
  void loadModelPrices(true);
});


  return { openStatistics, showStatistics, loadUsageSummary };
}
