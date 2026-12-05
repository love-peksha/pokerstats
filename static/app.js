const state = {
  players: readStoredPlayers(),
  selectedBuyIns: new Set(),
  selectedMultipliers: new Set(),
  selectedWeekdays: new Set(),
  selectedTimeSlots: new Set(),
  startedAtFrom: "",
  startedAtTo: "",
  rakebackMultiplier: 1.5,
  gemsPerDollar: 1000,
  dashboard: null,
  filters: emptyFilterOptions(),
};

let dashboardRequestId = 0;
let dashboardController = null;

function readStoredPlayers() {
  try {
    const saved = localStorage.getItem("poker-history-players");
    return ["3", "18"].includes(saved) ? Number(saved) : 6;
  } catch {
    return 6;
  }
}

function emptyFilterOptions() {
  return {
    buy_ins_cents: [],
    multipliers: [],
    weekdays: [],
    time_slots: [],
    prize_pools_cents: [],
    started_at_min: null,
    started_at_max: null,
  };
}

const WEEKDAY_META = [
  { value: 1, shortLabel: "Пн", fullLabel: "Понедельник" },
  { value: 2, shortLabel: "Вт", fullLabel: "Вторник" },
  { value: 3, shortLabel: "Ср", fullLabel: "Среда" },
  { value: 4, shortLabel: "Чт", fullLabel: "Четверг" },
  { value: 5, shortLabel: "Пт", fullLabel: "Пятница" },
  { value: 6, shortLabel: "Сб", fullLabel: "Суббота" },
  { value: 7, shortLabel: "Вс", fullLabel: "Воскресенье" },
];

const TIME_SLOT_META = [
  { value: "night", label: "Ночь" },
  { value: "morning", label: "Утро" },
  { value: "day", label: "День" },
  { value: "evening", label: "Вечер" },
];

const DECLARED_RAKE_PCT = 7;
const RAKEBACK_MULTIPLIER_OPTIONS = [1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5];
const GEMS_PER_DOLLAR_OPTIONS = [1000, 950, 920, 910, 900, 880, 840, 800, 750, 720, 660, 650];
const DEFAULT_RAKEBACK_MULTIPLIER = RAKEBACK_MULTIPLIER_OPTIONS[0];
const DEFAULT_GEMS_PER_DOLLAR = GEMS_PER_DOLLAR_OPTIONS[0];

const weekdayMetaByValue = new Map(WEEKDAY_META.map((item) => [item.value, item]));
const timeSlotMetaByValue = new Map(TIME_SLOT_META.map((item) => [item.value, item]));
const timeSlotOrder = new Map(TIME_SLOT_META.map((item, index) => [item.value, index]));

const wholeCurrencyFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
});
const exactCurrencyFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const decimalFormatter = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});
const integerFormatter = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
});
const dateTimeFormatter = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});
const shortDateFormatter = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
});
const shortDateYearFormatter = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  year: "numeric",
});

function centsToCurrency(cents, { signed = false } = {}) {
  const raw = Number(cents) || 0;
  const roundedAbsCents = Math.round(Math.abs(raw));
  const isNegative = raw < 0 && roundedAbsCents > 0;
  const absDollars = roundedAbsCents / 100;
  const formatted = roundedAbsCents % 100 === 0
    ? wholeCurrencyFormatter.format(absDollars)
    : exactCurrencyFormatter.format(absDollars);
  if (isNegative) return `-${formatted}`;
  if (signed && roundedAbsCents > 0) return `+${formatted}`;
  return formatted;
}

function formatDecimal(value) {
  return decimalFormatter.format(Number(value) || 0);
}

function formatInteger(value) {
  return integerFormatter.format(Number(value) || 0);
}

function formatPercent(value, { signed = false } = {}) {
  const num = Number(value) || 0;
  const sign = signed && num > 0 ? "+" : "";
  return `${sign}${formatDecimal(num)}%`;
}

function formatDelta(delta) {
  if (delta === null || delta === undefined) {
    return "—";
  }
  const sign = delta > 0 ? "+" : "";
  return `${sign}${formatDecimal(delta)} п.п.`;
}

function comparisonClass(delta) {
  if (delta === null || delta === undefined) {
    return "is-neutral";
  }
  if (delta > 0.01) {
    return "is-above";
  }
  if (delta < -0.01) {
    return "is-below";
  }
  return "is-neutral";
}

function moneyToneClass(cents) {
  if (cents > 0.0001) {
    return "is-positive";
  }
  if (cents < -0.0001) {
    return "is-negative";
  }
  return "is-neutral";
}

function moneyTextClass(cents) {
  if (cents > 0.0001) return "tone-pos";
  if (cents < -0.0001) return "tone-neg";
  return "";
}

function placeBadgeClass(place, { battle = false } = {}) {
  if (place === 1) return "place-1";
  if (place === 2) return "place-2";
  if (place === 3) return "place-3";
  if (battle && place <= 9) return "place-ft";
  return "";
}

function benchmarkPosition(percentage) {
  return Math.min(Math.max(percentage, 0), 99.5);
}

function scaledPosition(value, scaleMax) {
  if (!scaleMax || scaleMax <= 0) {
    return 0;
  }
  return (Number(value || 0) / scaleMax) * 100;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function toDateTimeLocalValue(value) {
  if (!value) {
    return "";
  }
  return value.replace(" ", "T").slice(0, 16);
}

function parseDateValue(value) {
  if (!value) return null;
  const date = new Date(String(value).replace(" ", "T"));
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatDateTime(value) {
  if (!value) {
    return "—";
  }
  const date = parseDateValue(value);
  if (!date) {
    return String(value).replace("T", " ");
  }
  return dateTimeFormatter.format(date).replace(" г.,", ",");
}

function formatCompactDateRange(minValue, maxValue) {
  const minDate = parseDateValue(minValue);
  const maxDate = parseDateValue(maxValue);
  if (!minDate || !maxDate) {
    return "";
  }
  const sameYear = minDate.getFullYear() === maxDate.getFullYear();
  const left = (sameYear ? shortDateFormatter : shortDateYearFormatter).format(minDate).replace(" г.", "");
  const right = shortDateYearFormatter.format(maxDate).replace(" г.", "");
  return `${left} – ${right}`;
}

function getEmptyStateHtml() {
  return document.getElementById("empty-state-template").innerHTML;
}

function formatLabel() {
  return state.players === 18 ? "Battle Royale" : `${state.players}-max`;
}

function buildQueryString() {
  const params = new URLSearchParams();
  if (state.players === 18) params.set("game", "battle_royale");
  else params.set("players", String(state.players));
  [...state.selectedBuyIns]
    .sort((left, right) => left - right)
    .forEach((value) => params.append("buy_in", (value / 100).toString()));
  [...state.selectedMultipliers]
    .sort((left, right) => left - right)
    .forEach((value) => params.append("multiplier", value.toString()));
  [...state.selectedWeekdays]
    .sort((left, right) => left - right)
    .forEach((value) => params.append("weekday", value.toString()));
  [...state.selectedTimeSlots]
    .sort((left, right) => (timeSlotOrder.get(left) ?? 0) - (timeSlotOrder.get(right) ?? 0))
    .forEach((value) => params.append("time_slot", value));

  if (state.startedAtFrom !== "") {
    params.set("started_at_from", state.startedAtFrom);
  }
  if (state.startedAtTo !== "") {
    params.set("started_at_to", state.startedAtTo);
  }

  const query = params.toString();
  return query ? `?${query}` : "";
}

async function fetchDashboard(signal) {
  const response = await fetch(`/api/dashboard${buildQueryString()}`, { signal });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload.error || "Не удалось загрузить статистику.");
  }
  return response.json();
}

function calculateRakeback(summary) {
  const totalBuyInsCents = Number(summary.total_buy_ins_cents || 0);
  const declaredRakeCents = summary.total_rake_cents ?? totalBuyInsCents * (DECLARED_RAKE_PCT / 100);
  const gemsFarmed = declaredRakeCents * state.rakebackMultiplier;
  const rakebackCents = state.gemsPerDollar > 0
    ? (gemsFarmed * 100) / state.gemsPerDollar
    : 0;
  const profitWithoutRakebackCents = Number(summary.net_profit_cents || 0);
  const profitWithRakebackCents = profitWithoutRakebackCents + rakebackCents;
  const roiWithRakebackPct = totalBuyInsCents > 0
    ? (profitWithRakebackCents / totalBuyInsCents) * 100
    : 0;

  return {
    declaredRakeCents,
    gemsFarmed,
    rakebackCents,
    profitWithoutRakebackCents,
    profitWithRakebackCents,
    roiWithRakebackPct,
  };
}

function renderRakebackControls() {
  const multiplierInput = document.getElementById("rakeback-multiplier");
  const gemsPerDollarInput = document.getElementById("gems-per-dollar");
  const multiplierValue = document.getElementById("rakeback-multiplier-value");
  const gemsPerDollarValue = document.getElementById("gems-per-dollar-value");
  const rateBadge = document.getElementById("rakeback-rate-badge");

  multiplierInput.value = String(
    Math.max(RAKEBACK_MULTIPLIER_OPTIONS.indexOf(state.rakebackMultiplier), 0)
  );
  gemsPerDollarInput.value = String(
    Math.max(GEMS_PER_DOLLAR_OPTIONS.indexOf(state.gemsPerDollar), 0)
  );
  multiplierValue.textContent = `${formatDecimal(state.rakebackMultiplier)}x`;
  gemsPerDollarValue.textContent = `${formatInteger(state.gemsPerDollar)} / $1`;

  const effectiveRakePct = state.gemsPerDollar > 0
    ? (state.rakebackMultiplier * 10000) / state.gemsPerDollar
    : 0;
  rateBadge.textContent = `${formatPercent(effectiveRakePct)} рейка`;
}

function getActiveFilterItems() {
  const items = [];
  [...state.selectedBuyIns]
    .sort((left, right) => left - right)
    .forEach((value) => items.push({
      label: centsToCurrency(value),
      remove: () => state.selectedBuyIns.delete(value),
    }));
  [...state.selectedMultipliers]
    .sort((left, right) => left - right)
    .forEach((value) => items.push({
      label: `${value}x`,
      remove: () => state.selectedMultipliers.delete(value),
    }));
  [...state.selectedWeekdays]
    .sort((left, right) => left - right)
    .forEach((value) => items.push({
      label: weekdayMetaByValue.get(value)?.shortLabel || String(value),
      remove: () => state.selectedWeekdays.delete(value),
    }));
  [...state.selectedTimeSlots]
    .sort((left, right) => (timeSlotOrder.get(left) ?? 0) - (timeSlotOrder.get(right) ?? 0))
    .forEach((value) => items.push({
      label: timeSlotMetaByValue.get(value)?.label || value,
      remove: () => state.selectedTimeSlots.delete(value),
    }));
  if (state.startedAtFrom) {
    items.push({
      label: `От ${formatDateTime(state.startedAtFrom)}`,
      remove: () => {
        state.startedAtFrom = "";
        const input = document.getElementById("started-at-from");
        if (input) input.value = "";
      },
    });
  }
  if (state.startedAtTo) {
    items.push({
      label: `До ${formatDateTime(state.startedAtTo)}`,
      remove: () => {
        state.startedAtTo = "";
        const input = document.getElementById("started-at-to");
        if (input) input.value = "";
      },
    });
  }
  return items;
}

function renderActiveFilters() {
  const container = document.getElementById("active-filters");
  const countBadge = document.getElementById("filter-count-badge");
  const resetButton = document.getElementById("reset-filters");
  const items = getActiveFilterItems();
  const rakebackChanged = state.rakebackMultiplier !== DEFAULT_RAKEBACK_MULTIPLIER
    || state.gemsPerDollar !== DEFAULT_GEMS_PER_DOLLAR;

  countBadge.textContent = String(items.length);
  countBadge.hidden = items.length === 0;
  resetButton.classList.toggle("has-changes", items.length > 0 || rakebackChanged);

  if (!items.length) {
    container.hidden = true;
    container.innerHTML = "";
    return;
  }

  container.hidden = false;
  container.innerHTML = `
    ${items
      .map(
        (item, index) => `
          <button type="button" class="active-filter-chip" data-filter-index="${index}" title="Убрать фильтр">
            <span>${escapeHtml(item.label)}</span>
            <span class="chip-x" aria-hidden="true">×</span>
          </button>
        `
      )
      .join("")}
    ${items.length > 1 ? `<button type="button" class="active-filter-clear" id="clear-active-filters">Сбросить всё</button>` : ""}
  `;

  container.querySelectorAll("[data-filter-index]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const idx = Number(btn.dataset.filterIndex);
      items[idx]?.remove();
      await refreshDashboard();
    });
  });

  const clearBtn = document.getElementById("clear-active-filters");
  if (clearBtn) {
    clearBtn.addEventListener("click", async () => {
      resetDataFilters();
      await refreshDashboard();
    });
  }
}

function renderFormatControls() {
  document.querySelectorAll("input[name='tournament-format']").forEach((input) => {
    input.checked = Number(input.value) === state.players;
  });
  const battle = state.players === 18;
  document.getElementById("battle-panels").hidden = !battle;
  document.getElementById("spin-insight-grid").hidden = battle;
  document.getElementById("spin-split-grid").hidden = battle;
  document.getElementById("frequency-panel").hidden = battle;
  document.getElementById("recent-panel").hidden = battle;
  document.getElementById("multiplier-filter-group").hidden = battle;
  document.getElementById("frequency-caption").textContent = state.players === 6
    ? "Ожидание внутри видимых"
    : "Эталоны для $0.25, $1 и $3";
}

function renderShellMeta(filters) {
  const rangeLabel = document.getElementById("data-range-label");
  rangeLabel.textContent = formatCompactDateRange(filters.started_at_min, filters.started_at_max);
}

function renderSummary(summary) {
  const rakeback = calculateRakeback(summary);
  const totalPayoutCents = summary.total_payout_cents
    ?? (Number(summary.total_buy_ins_cents || 0) + Number(summary.net_profit_cents || 0));
  const expectedPlace = (state.players + 1) / 2;
  const expectedWinPct = 100 / state.players;
  const winDelta = summary.total_tournaments ? summary.win_rate - expectedWinPct : null;

  document.getElementById("summary-grid").innerHTML = `
    <div class="kpi-hero-row">
      <article class="kpi-card is-hero ${moneyToneClass(rakeback.profitWithRakebackCents)}">
        <div class="kpi-top">
          <span class="kpi-label">Профит с РБ</span>
        </div>
        <div class="kpi-main">
          <strong class="kpi-value">${escapeHtml(centsToCurrency(rakeback.profitWithRakebackCents, { signed: true }))}</strong>
        </div>
        <div class="kpi-sub">
          <span>Без РБ <b>${escapeHtml(centsToCurrency(rakeback.profitWithoutRakebackCents, { signed: true }))}</b></span>
          <span>РБ <b>${escapeHtml(centsToCurrency(rakeback.rakebackCents, { signed: true }))}</b></span>
        </div>
      </article>

      <article class="kpi-card is-hero ${moneyToneClass(rakeback.roiWithRakebackPct)}">
        <div class="kpi-top">
          <span class="kpi-label">ROI с РБ</span>
        </div>
        <div class="kpi-main">
          <strong class="kpi-value">${escapeHtml(formatPercent(rakeback.roiWithRakebackPct, { signed: true }))}</strong>
        </div>
        <div class="kpi-sub">
          <span>Без РБ <b>${escapeHtml(formatPercent(summary.roi_pct, { signed: true }))}</b></span>
          <span>Рейк факт <b>${escapeHtml(formatPercent(summary.actual_rake_pct))}</b></span>
        </div>
      </article>

      <article class="kpi-card is-hero">
        <div class="kpi-top">
          <span class="kpi-label">Турниры · ${escapeHtml(formatLabel())}</span>
        </div>
        <div class="kpi-main">
          <strong class="kpi-value">${escapeHtml(formatInteger(summary.total_tournaments))}</strong>
        </div>
        <div class="kpi-sub">
          <span>Бай-ины <b>${escapeHtml(centsToCurrency(summary.total_buy_ins_cents))}</b></span>
          <span>Выплаты <b>${escapeHtml(centsToCurrency(totalPayoutCents))}</b></span>
        </div>
      </article>
    </div>

    <div class="kpi-strip cols-5">
      <article class="kpi-card">
        <div class="kpi-top">
          <span class="kpi-label">Победы</span>
          ${winDelta !== null ? `<span class="kpi-badge ${comparisonClass(winDelta)}">${escapeHtml(formatDelta(winDelta))}</span>` : ""}
        </div>
        <strong class="kpi-value">${escapeHtml(formatPercent(summary.win_rate))}</strong>
        <div class="kpi-sub"><span>${escapeHtml(formatInteger(summary.wins))} · норма ${escapeHtml(formatPercent(expectedWinPct))}</span></div>
      </article>

      <article class="kpi-card">
        <span class="kpi-label">Топ-2</span>
        <strong class="kpi-value">${escapeHtml(formatPercent(summary.top_two_rate))}</strong>
        <div class="kpi-sub"><span>${escapeHtml(formatInteger(summary.top_two))} финишей</span></div>
      </article>

      <article class="kpi-card">
        <span class="kpi-label">ITM</span>
        <strong class="kpi-value">${escapeHtml(formatPercent(summary.in_the_money_rate))}</strong>
        <div class="kpi-sub"><span>${escapeHtml(formatInteger(summary.in_the_money))} с выплатой</span></div>
      </article>

      <article class="kpi-card">
        <span class="kpi-label">Ср. место</span>
        <strong class="kpi-value">${summary.total_tournaments ? escapeHtml(formatDecimal(summary.average_place)) : "—"}</strong>
        <div class="kpi-sub"><span>норма ${escapeHtml(formatDecimal(expectedPlace))}</span></div>
      </article>

      <article class="kpi-card">
        <span class="kpi-label">Доля призпула</span>
        <strong class="kpi-value">${escapeHtml(formatPercent(summary.average_prize_pool_share_pct))}</strong>
        <div class="kpi-sub"><span>норма ${escapeHtml(formatPercent(expectedWinPct))}</span></div>
      </article>
    </div>
  `;
}

function renderFinanceLedger(summary) {
  const rakeback = calculateRakeback(summary);
  const totalPayoutCents = summary.total_payout_cents
    ?? (Number(summary.total_buy_ins_cents || 0) + Number(summary.net_profit_cents || 0));
  const rows = [
    {
      label: "Бай-ины",
      value: centsToCurrency(summary.total_buy_ins_cents),
      detail: `${formatInteger(summary.total_tournaments)} турниров`,
    },
    {
      label: "Выплаты",
      value: centsToCurrency(totalPayoutCents),
      detail: `Доля призпула ${formatPercent(summary.average_prize_pool_share_pct)}`,
    },
    {
      label: "Профит без РБ",
      value: centsToCurrency(rakeback.profitWithoutRakebackCents, { signed: true }),
      detail: `ROI ${formatPercent(summary.roi_pct, { signed: true })}`,
      tone: moneyToneClass(rakeback.profitWithoutRakebackCents),
    },
    {
      label: "Рейкбек",
      value: centsToCurrency(rakeback.rakebackCents, { signed: true }),
      detail: `${formatDecimal(rakeback.gemsFarmed)} gems · ${formatDecimal(state.rakebackMultiplier)}x · ${formatInteger(state.gemsPerDollar)}/$1`,
      tone: "is-positive",
    },
    {
      label: "Профит с РБ",
      value: centsToCurrency(rakeback.profitWithRakebackCents, { signed: true }),
      detail: `ROI ${formatPercent(rakeback.roiWithRakebackPct, { signed: true })}`,
      tone: moneyToneClass(rakeback.profitWithRakebackCents),
      highlight: true,
    },
    {
      label: "Фактический рейк",
      value: formatPercent(summary.actual_rake_pct),
      detail: `${centsToCurrency(summary.total_entry_buy_ins_cents)} собрано → ${centsToCurrency(summary.total_prize_pools_cents)} призпулы`,
    },
  ];

  document.getElementById("finance-ledger").innerHTML = rows
    .map(
      (row) => `
        <div class="ledger-row ${row.tone || ""} ${row.highlight ? "is-highlight" : ""}">
          <span class="ledger-label">
            <strong>${escapeHtml(row.label)}</strong>
            <small>${escapeHtml(row.detail)}</small>
          </span>
          <b class="ledger-value">${escapeHtml(row.value)}</b>
        </div>
      `
    )
    .join("");
}

function renderDistribution(distribution, totalTournaments) {
  const container = document.getElementById("distribution-table");
  const caption = document.getElementById("distribution-caption");
  const expected = 100 / state.players;

  caption.innerHTML = totalTournaments
    ? `<span class="benchmark-legend"><i></i>Норма ${escapeHtml(formatPercent(expected))}</span>`
    : "";

  if (!distribution.length) {
    container.innerHTML = getEmptyStateHtml();
    return;
  }

  const maxPercentage = Math.max(expected, ...distribution.map((row) => row.percentage), 1);

  container.innerHTML = `
    <div class="dist-list">
      <div class="dist-head">
        <span>Место</span>
        <span>Частота</span>
        <span>Факт</span>
        <span>Δ</span>
      </div>
      ${distribution
        .map((row) => {
          const expectedCount = totalTournaments / state.players;
          return `
            <div class="dist-row" title="Место ${row.place}: ${formatInteger(row.count)} из ${formatInteger(totalTournaments)} (норма ${formatDecimal(expectedCount)})">
              <span class="place-badge ${placeBadgeClass(row.place)}">${row.place}</span>
              <div class="bar-track" aria-hidden="true">
                <div class="bar-fill ${comparisonClass(row.delta_percentage_points)}" style="width: ${Math.max(scaledPosition(row.percentage, maxPercentage), 2)}%"></div>
                <div class="bar-benchmark" style="left: ${benchmarkPosition(scaledPosition(row.expected_percentage, maxPercentage))}%"></div>
              </div>
              <span class="dist-metric">
                <strong>${formatPercent(row.percentage)}</strong>
                <small>${formatInteger(row.count)}</small>
              </span>
              <span class="delta-pill ${comparisonClass(row.delta_percentage_points)}">${formatDelta(row.delta_percentage_points)}</span>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

function renderPrizePoolFrequency(groups) {
  const container = document.getElementById("prize-pool-frequency");
  if (!groups.length) {
    container.innerHTML = getEmptyStateHtml();
    return;
  }

  container.innerHTML = `
    <div class="frequency-grid">
      ${groups
        .map((group) => {
          const scaleMax = Math.max(
            ...group.rows.map((item) => Math.max(item.percentage, item.expected_percentage || 0)),
            1
          );
          return `
            <article class="frequency-card">
              <div class="frequency-head">
                <strong>${centsToCurrency(group.buy_in_cents)}</strong>
                <span>${formatInteger(group.total_tournaments)} турн.</span>
              </div>
              <div class="frequency-list">
                ${group.rows
                  .map((row) => {
                    const mult = group.buy_in_cents > 0 && row.prize_pool_cents % group.buy_in_cents === 0
                      ? row.prize_pool_cents / group.buy_in_cents
                      : null;
                    const deltaClass = comparisonClass(row.delta_percentage_points);
                    const titleText = row.expected_percentage !== null
                      ? `${centsToCurrency(row.prize_pool_cents)}: ${formatInteger(row.count)} (${formatPercent(row.percentage)}, норма ${formatPercent(row.expected_percentage)})`
                      : `${centsToCurrency(row.prize_pool_cents)}: ${formatInteger(row.count)} (${formatPercent(row.percentage)})`;
                    return `
                      <div class="freq-row" title="${escapeHtml(titleText)}">
                        <span class="freq-pool">
                          <strong>${centsToCurrency(row.prize_pool_cents)}</strong>
                          ${mult ? `<span class="mult-tag">${mult}x</span>` : ""}
                        </span>
                        <div class="bar-track" aria-hidden="true">
                          <div class="bar-fill ${deltaClass}" style="width: ${Math.max(scaledPosition(row.percentage, scaleMax), 2)}%"></div>
                          ${row.expected_percentage !== null
                            ? `<div class="bar-benchmark" style="left: ${benchmarkPosition(scaledPosition(row.expected_percentage, scaleMax))}%"></div>`
                            : ""}
                        </div>
                        <span class="freq-nums">
                          <span class="freq-count">${formatInteger(row.count)}</span>
                          <span class="freq-pct">${formatPercent(row.percentage)}</span>
                          <span class="delta-pill ${deltaClass}">${formatDelta(row.delta_percentage_points)}</span>
                        </span>
                      </div>
                    `;
                  })
                  .join("")}
              </div>
            </article>
          `;
        })
        .join("")}
    </div>
  `;
}

function renderBreakdown(containerId, rows, labelBuilder, { bounded = false } = {}) {
  const container = document.getElementById(containerId);
  if (!rows.length) {
    container.innerHTML = getEmptyStateHtml();
    return;
  }

  container.innerHTML = `
    <div class="table-scroll ${bounded ? "is-bounded" : ""}">
      <table class="data-table">
        <thead>
          <tr>
            <th>${escapeHtml(labelBuilder.heading)}</th>
            <th class="is-num">Турниры</th>
            <th class="is-num">Ср. место</th>
            <th class="is-num">Победы</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map(
              (row) => `
                <tr>
                  <td><strong>${escapeHtml(labelBuilder.value(row.value_cents))}</strong></td>
                  <td class="is-num">${formatInteger(row.tournaments)}</td>
                  <td class="is-num">${formatDecimal(row.average_place)}</td>
                  <td class="is-num">${formatInteger(row.wins)} <span class="tone-muted">(${formatPercent(row.win_rate)})</span></td>
                </tr>
              `
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

function renderRecent(tournaments) {
  const container = document.getElementById("recent-table");
  const caption = document.getElementById("recent-caption");
  caption.textContent = tournaments.length ? `Показано ${formatInteger(tournaments.length)}` : "";

  if (!tournaments.length) {
    container.innerHTML = getEmptyStateHtml();
    return;
  }

  container.innerHTML = `
    <div class="table-scroll is-tall">
      <table class="data-table">
        <thead>
          <tr>
            <th>Дата</th>
            <th>Турнир</th>
            <th class="is-num">Бай-ин</th>
            <th class="is-num">Призпул</th>
            <th class="is-center">Место</th>
            <th class="is-num">Выплата</th>
          </tr>
        </thead>
        <tbody>
          ${tournaments
            .map((item) => {
              const payoutClass = item.payout_cents > item.buy_in_cents
                ? "tone-pos"
                : item.payout_cents === 0
                  ? "tone-muted"
                  : "";
              return `
                <tr>
                  <td class="tone-muted">${escapeHtml(formatDateTime(item.started_at))}</td>
                  <td class="tournament-cell">
                    <strong>${escapeHtml(item.tournament_name)}</strong>
                    <span>#${escapeHtml(item.tournament_id)}</span>
                  </td>
                  <td class="is-num">${centsToCurrency(item.buy_in_cents)}</td>
                  <td class="is-num">${centsToCurrency(item.prize_pool_cents)}</td>
                  <td class="is-center"><span class="place-badge ${placeBadgeClass(item.place)}">${item.place}</span></td>
                  <td class="is-num ${payoutClass}">${centsToCurrency(item.payout_cents)}</td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

function renderLoadingSummary() {
  document.getElementById("summary-grid").innerHTML = `
    <div class="kpi-hero-row">
      ${Array.from({ length: 3 })
        .map(() => `<article class="kpi-card is-hero is-skeleton"><span></span><strong></strong><em></em></article>`)
        .join("")}
    </div>
    <div class="kpi-strip cols-5">
      ${Array.from({ length: 5 })
        .map(() => `<article class="kpi-card is-skeleton"><span></span><strong></strong><em></em></article>`)
        .join("")}
    </div>
  `;
}

function renderAppError(error) {
  document.getElementById("summary-grid").innerHTML = `
    <div class="kpi-hero-row">
      <article class="kpi-card is-hero is-negative">
        <span class="kpi-label">Ошибка загрузки</span>
        <strong class="kpi-value">Нет данных</strong>
        <span class="kpi-sub">${escapeHtml(error.message)}</span>
      </article>
    </div>
  `;
  document.getElementById("distribution-table").innerHTML = getEmptyStateHtml();
  document.getElementById("finance-ledger").innerHTML = "";
  document.getElementById("prize-pool-frequency").innerHTML = getEmptyStateHtml();
  document.getElementById("buyin-breakdown").innerHTML = getEmptyStateHtml();
  document.getElementById("prize-breakdown").innerHTML = getEmptyStateHtml();
  document.getElementById("recent-table").innerHTML = getEmptyStateHtml();
  document.getElementById("distribution-caption").innerHTML = "";
  document.getElementById("recent-caption").textContent = "";
}

function renderChipOptions(containerId, values, selectedSet, labelBuilder, onChange) {
  const container = document.getElementById(containerId);
  if (!values.length) {
    container.innerHTML = `<p class="muted-line">Нет вариантов</p>`;
    return;
  }

  container.innerHTML = values
    .map((value) => {
      const checked = selectedSet.has(value) ? "checked" : "";
      const label = labelBuilder(value);
      return `
        <label class="chip">
          <input type="checkbox" value="${escapeHtml(value)}" ${checked}>
          <span>${escapeHtml(label)}</span>
        </label>
      `;
    })
    .join("");

  container.querySelectorAll("input[type='checkbox']").forEach((checkbox) => {
    checkbox.addEventListener("change", async (event) => {
      await onChange(event);
    });
  });
}

function renderBuyInOptions(buyIns) {
  renderChipOptions(
    "buyin-options",
    buyIns,
    state.selectedBuyIns,
    centsToCurrency,
    async (event) => {
      const value = Number(event.target.value);
      if (event.target.checked) state.selectedBuyIns.add(value);
      else state.selectedBuyIns.delete(value);
      await refreshDashboard();
    }
  );
}

function renderMultiplierOptions(multipliers) {
  renderChipOptions(
    "multiplier-options",
    multipliers,
    state.selectedMultipliers,
    (value) => `${value}x`,
    async (event) => {
      const value = Number(event.target.value);
      if (event.target.checked) state.selectedMultipliers.add(value);
      else state.selectedMultipliers.delete(value);
      await refreshDashboard();
    }
  );
}

function renderWeekdayOptions(weekdays) {
  renderChipOptions(
    "weekday-options",
    weekdays,
    state.selectedWeekdays,
    (value) => weekdayMetaByValue.get(value)?.shortLabel || value.toString(),
    async (event) => {
      const value = Number(event.target.value);
      if (event.target.checked) state.selectedWeekdays.add(value);
      else state.selectedWeekdays.delete(value);
      await refreshDashboard();
    }
  );
}

function renderTimeSlotOptions(timeSlots) {
  renderChipOptions(
    "time-slot-options",
    timeSlots,
    state.selectedTimeSlots,
    (value) => timeSlotMetaByValue.get(value)?.label || value,
    async (event) => {
      const value = event.target.value;
      if (event.target.checked) state.selectedTimeSlots.add(value);
      else state.selectedTimeSlots.delete(value);
      await refreshDashboard();
    }
  );
}

function renderStartedAtBounds(filters) {
  const startedAtFromInput = document.getElementById("started-at-from");
  const startedAtToInput = document.getElementById("started-at-to");
  const minValue = toDateTimeLocalValue(filters.started_at_min);
  const maxValue = toDateTimeLocalValue(filters.started_at_max);

  startedAtFromInput.min = minValue;
  startedAtFromInput.max = maxValue;
  startedAtToInput.min = minValue;
  startedAtToInput.max = maxValue;
  startedAtFromInput.value = state.startedAtFrom;
  startedAtToInput.value = state.startedAtTo;
}

function setDashboardBusy(isBusy) {
  const workspace = document.querySelector(".workspace");
  workspace.classList.toggle("is-busy", isBusy);
  workspace.setAttribute("aria-busy", String(isBusy));
  document.getElementById("summary-grid").setAttribute("aria-busy", String(isBusy));
}

function renderFilterControls() {
  const active = document.activeElement;
  let focusTarget = null;
  if (active && active.matches?.("#filters-sidebar input[type='checkbox']")) {
    const groupContainer = active.closest(".chip-grid");
    if (groupContainer?.id) {
      focusTarget = { containerId: groupContainer.id, value: active.value };
    }
  }
  renderBuyInOptions(state.filters.buy_ins_cents);
  renderMultiplierOptions(state.filters.multipliers);
  renderWeekdayOptions(state.filters.weekdays || []);
  renderTimeSlotOptions(state.filters.time_slots || []);
  renderStartedAtBounds(state.filters);
  if (focusTarget) {
    const escapedValue = CSS.escape(focusTarget.value);
    const restored = document.querySelector(`#${focusTarget.containerId} input[value="${escapedValue}"]`);
    restored?.focus({ preventScroll: true });
  }
}

function clearDashboardViews() {
  state.dashboard = null;
  renderLoadingSummary();
  ["distribution-table", "finance-ledger", "prize-pool-frequency", "buyin-breakdown", "prize-breakdown", "recent-table"]
    .forEach((id) => { document.getElementById(id).innerHTML = ""; });
  document.getElementById("distribution-caption").innerHTML = "";
  document.getElementById("recent-caption").textContent = "";
  document.getElementById("battle-panels").innerHTML = "";
}

async function refreshDashboard() {
  const requestId = ++dashboardRequestId;
  const players = state.players;
  dashboardController?.abort();
  const controller = new AbortController();
  dashboardController = controller;
  clearDashboardViews();
  renderFormatControls();
  renderActiveFilters();
  setDashboardBusy(true);
  try {
    const payload = await fetchDashboard(controller.signal);
    if (requestId !== dashboardRequestId || players !== state.players) {
      return;
    }
    if (payload.players !== players) {
      throw new Error("Формат ответа не совпадает с выбранным. Обновите страницу.");
    }
    state.dashboard = payload;
    state.filters = payload.filters;
    renderFilterControls();
    renderRakebackControls();
    renderActiveFilters();
    renderShellMeta(payload.filters);
    if (players === 18) {
      renderBattleDashboard(payload);
      return;
    }
    renderSummary(payload.summary);
    renderFinanceLedger(payload.summary);
    renderDistribution(payload.distribution, payload.summary.total_tournaments);
    renderPrizePoolFrequency(payload.prize_pool_frequency_by_buy_in);
    renderBreakdown("buyin-breakdown", payload.buy_in_breakdown, {
      heading: "Бай-ин",
      value: centsToCurrency,
    });
    renderBreakdown("prize-breakdown", payload.prize_pool_breakdown, {
      heading: "Призпул",
      value: centsToCurrency,
    }, { bounded: true });
    renderRecent(payload.recent_tournaments);
  } catch (error) {
    if (requestId === dashboardRequestId && error.name !== "AbortError") {
      renderAppError(error);
    }
  } finally {
    if (requestId === dashboardRequestId) {
      setDashboardBusy(false);
    }
  }
}

function resetDataFilters() {
  state.selectedBuyIns.clear();
  state.selectedMultipliers.clear();
  state.selectedWeekdays.clear();
  state.selectedTimeSlots.clear();
  state.startedAtFrom = "";
  state.startedAtTo = "";
  const fromInput = document.getElementById("started-at-from");
  const toInput = document.getElementById("started-at-to");
  if (fromInput) fromInput.value = "";
  if (toInput) toInput.value = "";
}

function setUploadStatus(message, tone = "") {
  const uploadStatus = document.getElementById("upload-status");
  uploadStatus.textContent = message;
  uploadStatus.className = `status ${tone}`.trim();
}

function updateFileLabel() {
  const archiveInput = document.getElementById("archive-input");
  const fileLabel = document.getElementById("file-label");
  if (!archiveInput.files.length) {
    fileLabel.textContent = "Выберите или перетащите ZIP";
    return;
  }
  fileLabel.textContent = archiveInput.files.length === 1
    ? archiveInput.files[0].name
    : `Выбрано файлов: ${archiveInput.files.length}`;
}

function wireShellControls() {
  const grid = document.getElementById("dashboard-grid");
  const toggleFiltersBtn = document.getElementById("toggle-filters");
  const toggleImportBtn = document.getElementById("toggle-import");
  const closeImportBtn = document.getElementById("close-import");
  const importPopover = document.getElementById("import-popover");
  const themeBtn = document.getElementById("theme-toggle");
  const dropzone = document.getElementById("file-dropzone");
  const archiveInput = document.getElementById("archive-input");

  // Start collapsed on narrow viewports so data is immediately visible above the fold
  let collapsed = window.innerWidth <= 1040;
  try {
    const stored = localStorage.getItem("poker-history-filters-collapsed");
    if (window.innerWidth > 1040 && stored !== null) {
      collapsed = stored === "1";
    }
  } catch {}

  function applyFilterVisibility() {
    grid.classList.toggle("filters-collapsed", collapsed);
    toggleFiltersBtn.setAttribute("aria-expanded", String(!collapsed));
  }
  applyFilterVisibility();

  toggleFiltersBtn.addEventListener("click", () => {
    collapsed = !collapsed;
    applyFilterVisibility();
    if (window.innerWidth > 1040) {
      try {
        localStorage.setItem("poker-history-filters-collapsed", collapsed ? "1" : "0");
      } catch {}
    }
  });

  function setImportOpen(open) {
    importPopover.hidden = !open;
    toggleImportBtn.setAttribute("aria-expanded", String(open));
  }

  toggleImportBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    setImportOpen(importPopover.hidden);
  });

  closeImportBtn.addEventListener("click", () => setImportOpen(false));

  document.addEventListener("click", (event) => {
    if (!importPopover.hidden && !event.target.closest(".import-anchor")) {
      setImportOpen(false);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !importPopover.hidden) {
      setImportOpen(false);
      toggleImportBtn.focus();
    }
  });

  // Drag & drop support on import dropzone
  ["dragenter", "dragover"].forEach((evt) => {
    dropzone.addEventListener(evt, (event) => {
      event.preventDefault();
      dropzone.classList.add("is-dragover");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    dropzone.addEventListener(evt, (event) => {
      event.preventDefault();
      dropzone.classList.remove("is-dragover");
    });
  });
  dropzone.addEventListener("drop", (event) => {
    if (archiveInput.disabled) return;
    const files = [...(event.dataTransfer?.files || [])].filter((file) =>
      file.name.toLowerCase().endsWith(".zip")
    );
    if (!files.length) {
      setUploadStatus("Поддерживаются только ZIP-архивы.", "is-warning");
      return;
    }
    const dt = new DataTransfer();
    files.forEach((file) => dt.items.add(file));
    archiveInput.files = dt.files;
    updateFileLabel();
    setUploadStatus("");
  });

  themeBtn.addEventListener("click", () => {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    const next = isDark ? "light" : "dark";
    if (next === "dark") document.documentElement.setAttribute("data-theme", "dark");
    else document.documentElement.removeAttribute("data-theme");
    try {
      localStorage.setItem("poker-history-theme", next);
    } catch {}
  });
}

function wireInputs() {
  const startedAtFromInput = document.getElementById("started-at-from");
  const startedAtToInput = document.getElementById("started-at-to");
  const rakebackMultiplierInput = document.getElementById("rakeback-multiplier");
  const gemsPerDollarInput = document.getElementById("gems-per-dollar");
  const resetButton = document.getElementById("reset-filters");
  const uploadForm = document.getElementById("upload-form");
  const archiveInput = document.getElementById("archive-input");
  const submitButton = uploadForm.querySelector("button[type='submit']");

  document.querySelectorAll("input[name='tournament-format']").forEach((input) => {
    input.addEventListener("change", async () => {
      const players = Number(input.value);
      if (!input.checked || players === state.players) {
        return;
      }
      state.players = players;
      try {
        localStorage.setItem("poker-history-players", String(players));
      } catch {}
      resetDataFilters();
      state.filters = emptyFilterOptions();
      renderFilterControls();
      await refreshDashboard();
    });
  });

  async function handleStartedAtChange() {
    state.startedAtFrom = startedAtFromInput.value;
    state.startedAtTo = startedAtToInput.value;
    await refreshDashboard();
  }

  startedAtFromInput.addEventListener("change", handleStartedAtChange);
  startedAtToInput.addEventListener("change", handleStartedAtChange);
  archiveInput.addEventListener("change", () => {
    updateFileLabel();
    setUploadStatus("");
  });

  function rerenderMoneyViewsIfReady() {
    renderRakebackControls();
    renderActiveFilters();
    if (state.dashboard) {
      if (state.players === 18) renderBattleDashboard(state.dashboard);
      else {
        renderSummary(state.dashboard.summary);
        renderFinanceLedger(state.dashboard.summary);
      }
    }
  }

  rakebackMultiplierInput.addEventListener("input", () => {
    state.rakebackMultiplier = RAKEBACK_MULTIPLIER_OPTIONS[Number(rakebackMultiplierInput.value)] ?? DEFAULT_RAKEBACK_MULTIPLIER;
    rerenderMoneyViewsIfReady();
  });

  gemsPerDollarInput.addEventListener("input", () => {
    state.gemsPerDollar = GEMS_PER_DOLLAR_OPTIONS[Number(gemsPerDollarInput.value)] ?? DEFAULT_GEMS_PER_DOLLAR;
    rerenderMoneyViewsIfReady();
  });

  resetButton.addEventListener("click", async () => {
    resetDataFilters();
    state.rakebackMultiplier = DEFAULT_RAKEBACK_MULTIPLIER;
    state.gemsPerDollar = DEFAULT_GEMS_PER_DOLLAR;
    renderRakebackControls();
    await refreshDashboard();
  });

  uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!archiveInput.files.length) {
      setUploadStatus("Сначала выберите ZIP-архив.", "is-warning");
      return;
    }

    const formData = new FormData();
    [...archiveInput.files].forEach((file) => formData.append("archives", file));

    submitButton.disabled = true;
    archiveInput.disabled = true;
    setUploadStatus("Импортирую архивы...");

    try {
      const response = await fetch(`/api/import${buildQueryString()}`, {
        method: "POST",
        body: formData,
      });

      if (!response.ok) {
        const errorPayload = await response.json().catch(() => ({ error: "Ошибка импорта." }));
        throw new Error(errorPayload.error || "Ошибка импорта.");
      }

      const payload = await response.json();
      const imported = payload.results.reduce((total, item) => total + item.inserted_count, 0);
      const duplicates = payload.results.reduce((total, item) => total + item.duplicate_count, 0);
      const errors = payload.results.reduce((total, item) => total + item.parse_error_count, 0);
      const skipped = payload.results.reduce((total, item) => total + item.filtered_count, 0);
      const hands = payload.results.reduce((total, item) => total + (item.hands_inserted_count || 0), 0);
      const repeatedHands = payload.results.reduce((total, item) => total + (item.hands_duplicate_count || 0), 0);
      const formats = [6, 3, 18]
        .map((players) => {
          const count = payload.results.reduce((total, item) => total + (item.inserted_by_players?.[players] || 0), 0);
          return count ? `${players === 18 ? "BR" : `${players}-max`}: ${formatInteger(count)}` : null;
        })
        .filter(Boolean)
        .join(", ");

      const parts = [`Добавлено ${formatInteger(imported)}${formats ? ` (${formats})` : ""}`];
      if (duplicates) parts.push(`дублей ${formatInteger(duplicates)}`);
      if (hands) parts.push(`раздач BR ${formatInteger(hands)}`);
      if (repeatedHands) parts.push(`повторных раздач ${formatInteger(repeatedHands)}`);
      if (skipped) parts.push(`пропущено ${formatInteger(skipped)}`);
      if (errors) parts.push(`ошибок ${formatInteger(errors)}`);

      setUploadStatus(`${parts.join(" · ")}.`, errors ? "is-warning" : "is-success");
      archiveInput.value = "";
      updateFileLabel();
      await refreshDashboard();
    } catch (error) {
      setUploadStatus(error.message, "is-error");
    } finally {
      submitButton.disabled = false;
      archiveInput.disabled = false;
    }
  });
}

async function bootstrap() {
  wireShellControls();
  wireInputs();
  updateFileLabel();
  renderFormatControls();
  renderActiveFilters();
  renderRakebackControls();
  renderLoadingSummary();
  await refreshDashboard();
}

bootstrap();
