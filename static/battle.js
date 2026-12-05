let battleOnlyMissing = false;

function battleMoney(value, { signed = false } = {}) {
  return value === null || value === undefined ? "—" : centsToCurrency(value, { signed });
}

function battleNumber(value) {
  return value === null || value === undefined ? "—" : formatDecimal(value);
}

function battleNormalized(summary) {
  return summary.normalized_profit_cents ?? summary.estimated_normalized_profit_cents;
}

function battleEstimateMoney(value, estimated, { signed = false } = {}) {
  return value === null || value === undefined
    ? "—"
    : `${estimated ? "≈ " : ""}${centsToCurrency(value, { signed })}`;
}

function battleRoi(profit, buyIns) {
  return profit === null || profit === undefined || buyIns <= 0 ? null : (profit / buyIns) * 100;
}

function battlePercent(value, { estimated = false, signed = false } = {}) {
  return value === null || value === undefined
    ? "—"
    : `${estimated ? "≈ " : ""}${formatPercent(value, { signed })}`;
}

function battleKoNumber(value, signed = false) {
  return new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 3,
    maximumFractionDigits: 3,
    signDisplay: signed ? "exceptZero" : "auto",
  }).format(value);
}

function battleKoSourceLabel(source) {
  switch (source) {
    case "hand_history_reconciled": return "Раздачи + выплата";
    case "hand_history": return "Раздачи";
    case "manual": return "Вручную";
    case "zero_bounty": return "Баунти = 0";
    default: return "";
  }
}

function battleKoCell(row) {
  const inference = row.ko_inference;
  const hands = row.hand_history;
  const isMissingExact = row.paid_knockouts === null;

  let valueLabel = "—";
  let pillClass = "is-missing";
  let sourceTag = "Нет модели";

  if (row.paid_knockouts !== null) {
    valueLabel = `${formatDecimal(row.paid_knockouts)} KO`;
    pillClass = "";
    sourceTag = battleKoSourceLabel(row.paid_ko_source);
  } else if (inference) {
    const unique = inference.possible_counts.length === 1;
    valueLabel = unique ? `${inference.minimum} KO` : `≈ ${formatDecimal(inference.expected)} KO`;
    pillClass = unique ? "" : "is-estimated";
    sourceTag = unique
      ? "По сумме"
      : `Модель (${inference.possible_counts.join(", ")})`;
  }

  const detailsParts = [];
  if (hands) {
    const events = hands.events
      .filter((event) => event.stage === "final")
      .map(
        (event) =>
          `<div>${escapeHtml(event.hand_id)} · ${escapeHtml(event.victim)}${
            event.share < 1 ? ` · доля ${formatDecimal(event.share)}` : ""
          }</div>`
      )
      .join("");
    const boundary = hands.paid_reconciled !== undefined
      ? `<small>Оплачено ${formatDecimal(hands.paid_reconciled)} KO (сверен переход Rush → ФТ).</small>`
      : hands.boundary_ambiguous
        ? "<small>Переход последнего KO на Rush требует уточнения.</small>"
        : "";
    const issues = hands.issues.map((issue) => `<small>${escapeHtml(issue)}</small>`).join("");
    const completeness = hands.total_complete ? "полная" : "частичная";
    detailsParts.push(`
      <details class="mini-details">
        <summary>${hands.hand_count} раздач · ${completeness}</summary>
        <div class="mini-details-body">
          ${events || "<small>Выбиваний на ФТ нет</small>"}
          ${boundary}
          ${issues}
        </div>
      </details>
    `);
  }

  if (inference) {
    detailsParts.push(`
      <details class="mini-details">
        <summary>Варианты (${inference.hypotheses.length})</summary>
        <div class="mini-details-body">
          ${inference.hypotheses
            .map(
              (option) =>
                `<div><b>${option.knockouts} KO · ${formatPercent(option.probability_pct)}</b> — ${option.decomposition
                  .map((part) => `${part.count}×${centsToCurrency(part.bounty_cents)}`)
                  .join(" + ")}</div>`
            )
            .join("")}
        </div>
      </details>
    `);
  }

  const idEsc = escapeHtml(row.tournament_id);
  return `
    <div class="ko-summary-line">
      <span class="ko-value-pill ${pillClass}">${escapeHtml(valueLabel)}</span>
      ${sourceTag ? `<span class="ko-source-tag">${escapeHtml(sourceTag)}</span>` : ""}
      <button
        type="button"
        class="ko-edit-toggle ${isMissingExact ? "needs-attention" : ""}"
        data-toggle-ko="${idEsc}"
        title="Указать оплаченные KO вручную"
        aria-label="Редактировать оплаченные KO турнира ${idEsc}"
      >✎</button>
    </div>
    ${detailsParts.length ? `<div class="ko-details-row">${detailsParts.join("")}</div>` : ""}
    <form
      class="battle-ko-form"
      data-id="${idEsc}"
      data-total-knockouts="${row.manual_total_knockouts ?? ""}"
      hidden
    >
      <div class="ko-form-row">
        <input
          type="number"
          name="bounty_knockouts"
          min="0"
          max="17"
          step="any"
          value="${row.bounty_knockouts ?? ""}"
          placeholder="${row.paid_knockouts ?? "KO"}"
          aria-label="Оплаченные KO турнира ${idEsc}"
        >
        <button type="submit" class="primary-button ko-save-btn">Сохранить</button>
        <button type="button" class="icon-close-btn ko-cancel-btn" title="Отмена" aria-label="Отмена">×</button>
      </div>
      <span role="status"></span>
    </form>
  `;
}

function battlePanel(title, body, metaHtml = "") {
  return `
    <section class="panel">
      <div class="panel-heading">
        <h2>${escapeHtml(title)}</h2>
        ${metaHtml ? `<div class="panel-meta">${metaHtml}</div>` : ""}
      </div>
      ${body}
    </section>
  `;
}

function battleDistribution(data, finalOnly) {
  const rows = finalOnly ? data.distribution.filter((row) => row.place <= 9) : data.distribution;
  const denominator = finalOnly ? data.summary.final_tables : data.summary.total_tournaments;
  if (!denominator) return getEmptyStateHtml();

  const expected = 100 / rows.length;
  const expectedCount = denominator / rows.length;
  const scaleMax = Math.max(expected, ...rows.map((row) => (finalOnly ? row.final_percentage : row.percentage)), 1);

  return `
    <div class="dist-list">
      <div class="dist-head">
        <span>Место</span>
        <span>Частота</span>
        <span>Факт</span>
        <span>Δ</span>
      </div>
      ${rows
        .map((row) => {
          const percent = finalOnly ? row.final_percentage : row.percentage;
          const delta = percent - expected;
          const divider = (!finalOnly && (row.place === 3 || row.place === 9)) || (finalOnly && row.place === 3)
            ? "zone-divider"
            : "";
          return `
            <div
              class="dist-row ${divider}"
              data-place="${row.place}"
              title="Место ${row.place}: ${row.count} из ${denominator} (норма ${formatDecimal(expectedCount)})"
            >
              <span class="place-badge ${placeBadgeClass(row.place, { battle: true })}">${row.place}</span>
              <div class="bar-track" aria-hidden="true">
                <div class="bar-fill ${comparisonClass(delta)}" style="width: ${Math.max(scaledPosition(percent, scaleMax), row.count ? 2 : 0)}%"></div>
                <div class="bar-benchmark" style="left: ${benchmarkPosition(scaledPosition(expected, scaleMax))}%"></div>
              </div>
              <span class="dist-metric">
                <strong>${formatPercent(percent)}</strong>
                <small>${row.count}</small>
              </span>
              <span class="delta-pill ${comparisonClass(delta)}">${formatDelta(delta)}</span>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

function buildBattleTrendModel(data) {
  const factor = (state.rakebackMultiplier * 100) / state.gemsPerDollar;
  const series = [
    {
      key: "actual",
      name: "Факт",
      color: "var(--blue)",
      values: [0, ...data.trend.map((p) => p.actual_profit_cents)],
    },
    {
      key: "actualRb",
      name: "Факт + РБ",
      color: "var(--positive)",
      primary: true,
      values: [0, ...data.trend.map((p) => p.actual_profit_cents + p.rake_cents * factor)],
    },
  ];
  if (battleNormalized(data.summary) !== null) {
    series.push({
      key: "evRb",
      name: `Ср. баунти + РБ${data.summary.estimated_tournaments ? " (≈)" : ""}`,
      color: "var(--amber)",
      values: [
        0,
        ...data.trend.map((p) => (p.normalized_profit_cents ?? p.estimated_normalized_profit_cents) + p.rake_cents * factor),
      ],
    });
  }
  return series;
}

function computeChartScale(values) {
  const minVal = Math.min(...values, 0);
  const maxVal = Math.max(...values, 0);
  const rawSpan = Math.max(maxVal - minVal, 100);
  const roughStep = rawSpan / 4;
  const magnitude = 10 ** Math.floor(Math.log10(roughStep));
  const candidates = [1, 2, 2.5, 5, 10];
  const mult = candidates.find((c) => c * magnitude >= roughStep) || 10;
  const step = mult * magnitude;
  let low = Math.floor(minVal / step) * step;
  let high = Math.ceil(maxVal / step) * step;
  if (low === high) {
    low = -step;
    high = step;
  }
  const ticks = [];
  for (let v = low; v <= high + step * 0.01; v += step) {
    ticks.push(Math.round(v));
  }
  return { low, high, span: high - low || step, ticks };
}

function battleTrend(data) {
  if (!data.trend.length) return getEmptyStateHtml();

  const series = buildBattleTrendModel(data);
  const allValues = series.flatMap((s) => s.values);
  const { low, high, span, ticks } = computeChartScale(allValues);

  const W = 720;
  const H = 264;
  const left = 74;
  const right = 704;
  const top = 16;
  const bottom = 232;
  const plotW = right - left;
  const plotH = bottom - top;
  const n = data.trend.length;

  const xAt = (i) => left + (i / n) * plotW;
  const yAt = (val) => top + ((high - val) / span) * plotH;

  const zeroY = yAt(0);
  const primary = series.find((s) => s.primary) || series[0];
  const areaPath = `M ${xAt(0).toFixed(1)},${zeroY.toFixed(1)} L ${primary.values
    .map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`)
    .join(" L ")} L ${xAt(n).toFixed(1)},${zeroY.toFixed(1)} Z`;

  return `
    <div class="chart-wrap" id="battle-chart-wrap">
      <div class="chart-legend">
        ${series
          .map((s) => {
            const last = s.values[s.values.length - 1];
            return `
              <span class="legend-pill">
                <i class="legend-dot" style="background:${s.color}"></i>
                <span>${escapeHtml(s.name)}</span>
                <b class="num">${escapeHtml(centsToCurrency(last, { signed: true }))}</b>
              </span>
            `;
          })
          .join("")}
      </div>

      <svg
        class="battle-chart"
        id="battle-trend-svg"
        viewBox="0 0 ${W} ${H}"
        role="img"
        aria-label="Накопленная прибыль Battle Royale"
      >
        <defs>
          <linearGradient id="br-area-grad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--positive)" stop-opacity="0.16" />
            <stop offset="100%" stop-color="var(--positive)" stop-opacity="0.01" />
          </linearGradient>
        </defs>

        ${ticks
          .map((tick) => {
            const ty = yAt(tick);
            const isZero = tick === 0;
            return `
              <line class="${isZero ? "zero-line" : "grid-line"}" x1="${left}" y1="${ty.toFixed(1)}" x2="${right}" y2="${ty.toFixed(1)}" />
              <text class="axis-label" x="${left - 10}" y="${(ty + 4).toFixed(1)}" text-anchor="end">${escapeHtml(centsToCurrency(tick, { signed: tick !== 0 }))}</text>
            `;
          })
          .join("")}

        <path d="${areaPath}" fill="url(#br-area-grad)" />

        ${series
          .map((s) => {
            const pts = s.values.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
            const lastX = xAt(n).toFixed(1);
            const lastY = yAt(s.values[n]).toFixed(1);
            return `
              <polyline
                fill="none"
                stroke="${s.color}"
                stroke-width="${s.primary ? 2.4 : 1.9}"
                stroke-linecap="round"
                stroke-linejoin="round"
                points="${pts}"
              />
              <circle cx="${lastX}" cy="${lastY}" r="3.5" fill="${s.color}" />
            `;
          })
          .join("")}

        <line id="br-hover-line" x1="0" y1="${top}" x2="0" y2="${bottom}" stroke="var(--line-strong)" stroke-width="1" stroke-dasharray="3 3" hidden />
        ${series
          .map((s) => `<circle class="br-hover-dot" data-key="${s.key}" cx="0" cy="0" r="4.2" fill="${s.color}" stroke="var(--surface)" stroke-width="1.8" hidden />`)
          .join("")}

        <text class="axis-label" x="${left}" y="${H - 6}" text-anchor="start">0</text>
        ${n > 2 ? `<text class="axis-label" x="${((left + right) / 2).toFixed(1)}" y="${H - 6}" text-anchor="middle">${Math.round(n / 2)}</text>` : ""}
        <text class="axis-label" x="${right}" y="${H - 6}" text-anchor="end">${formatInteger(n)} турн.</text>

        <rect id="br-hover-zone" x="${left}" y="${top}" width="${plotW}" height="${plotH}" fill="transparent" />
      </svg>

      <div id="battle-chart-tooltip" class="chart-tooltip" hidden></div>
    </div>
  `;
}

function wireBattleChartHover(data) {
  const svg = document.getElementById("battle-trend-svg");
  const zone = document.getElementById("br-hover-zone");
  const tooltip = document.getElementById("battle-chart-tooltip");
  const hoverLine = document.getElementById("br-hover-line");
  const wrap = document.getElementById("battle-chart-wrap");
  if (!svg || !zone || !tooltip || !hoverLine || !wrap || !data.trend.length) return;

  const series = buildBattleTrendModel(data);
  const allValues = series.flatMap((s) => s.values);
  const { high, span } = computeChartScale(allValues);

  const W = 720;
  const left = 74;
  const right = 704;
  const top = 16;
  const bottom = 232;
  const plotW = right - left;
  const plotH = bottom - top;
  const n = data.trend.length;

  const xAt = (i) => left + (i / n) * plotW;
  const yAt = (val) => top + ((high - val) / span) * plotH;
  const dots = new Map([...svg.querySelectorAll(".br-hover-dot")].map((dot) => [dot.dataset.key, dot]));
  const chronologicalRecent = data.recent_tournaments.length === n ? [...data.recent_tournaments].reverse() : null;

  function hideHover() {
    hoverLine.setAttribute("hidden", "");
    dots.forEach((dot) => dot.setAttribute("hidden", ""));
    tooltip.hidden = true;
  }

  zone.addEventListener("mousemove", (event) => {
    const rect = svg.getBoundingClientRect();
    const svgX = ((event.clientX - rect.left) / rect.width) * W;
    const rawIndex = Math.round(((svgX - left) / plotW) * n);
    const index = Math.max(1, Math.min(n, rawIndex));
    const cx = xAt(index);

    hoverLine.setAttribute("x1", cx.toFixed(1));
    hoverLine.setAttribute("x2", cx.toFixed(1));
    hoverLine.removeAttribute("hidden");

    series.forEach((s) => {
      const dot = dots.get(s.key);
      if (dot) {
        dot.setAttribute("cx", cx.toFixed(1));
        dot.setAttribute("cy", yAt(s.values[index]).toFixed(1));
        dot.removeAttribute("hidden");
      }
    });

    const row = chronologicalRecent ? chronologicalRecent[index - 1] : null;
    const headRight = row ? `${row.place} место · ${centsToCurrency(row.buy_in_cents)}` : "";
    tooltip.innerHTML = `
      <div class="chart-tooltip-head">
        <span>#${index}</span>
        <span>${escapeHtml(headRight)}</span>
      </div>
      ${row ? `<div class="tone-muted" style="font-size:0.72rem;margin-bottom:4px;">${escapeHtml(formatDateTime(row.started_at))}</div>` : ""}
      ${series
        .map(
          (s) => `
            <div class="chart-tooltip-row">
              <span style="display:inline-flex;align-items:center;gap:5px;">
                <i class="legend-dot" style="background:${s.color}"></i>
                ${escapeHtml(s.name)}
              </span>
              <b class="num">${escapeHtml(centsToCurrency(s.values[index], { signed: true }))}</b>
            </div>
          `
        )
        .join("")}
    `;
    tooltip.hidden = false;

    const wrapRect = wrap.getBoundingClientRect();
    const relX = event.clientX - wrapRect.left;
    const relY = event.clientY - wrapRect.top;
    const tipW = tooltip.offsetWidth || 200;
    const tipH = tooltip.offsetHeight || 110;
    const placeLeft = relX + 16 + tipW > wrapRect.width ? Math.max(8, relX - tipW - 14) : relX + 14;
    const placeTop = Math.max(8, Math.min(wrapRect.height - tipH - 8, relY - 24));
    tooltip.style.left = `${placeLeft}px`;
    tooltip.style.top = `${placeTop}px`;
  });

  zone.addEventListener("mouseleave", hideHover);
}

function renderBattleDashboard(data) {
  const s = data.summary;
  const rb = calculateRakeback(s);
  const normalized = battleNormalized(s);
  const estimated = s.normalized_profit_cents === null && normalized !== null;
  const normalizedWithRb = normalized === null ? null : normalized + rb.rakebackCents;
  const actualRoi = battleRoi(s.net_profit_cents, s.total_buy_ins_cents);
  const actualRoiWithRb = battleRoi(rb.profitWithRakebackCents, s.total_buy_ins_cents);
  const normalizedRoi = battleRoi(normalized, s.total_buy_ins_cents);
  const normalizedRoiWithRb = battleRoi(normalizedWithRb, s.total_buy_ins_cents);

  if (!s.missing_ev_tournaments) battleOnlyMissing = false;

  const n = s.total_tournaments;
  const paidCount = s.paid_knockouts ?? s.estimated_paid_knockouts;
  const paidAverage = n && paidCount !== null && paidCount !== undefined ? paidCount / n : null;
  const paidEstimated = s.paid_knockouts === null && paidAverage !== null;
  const paidBenchmark = 8 / 18;
  const paidDelta = paidAverage === null ? null : paidAverage - paidBenchmark;
  const paidRelative = paidDelta === null
    ? null
    : new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1, signDisplay: "exceptZero" }).format(
        (paidDelta / paidBenchmark) * 100
      );

  const stageKnown = n > 0
    && s.paid_knockouts !== null
    && data.recent_tournaments.every(
      (row) =>
        row.hand_history?.total_complete
        && row.paid_ko_source !== "manual"
        && row.paid_knockouts !== null
        && row.hand_history.paid_observed <= row.paid_knockouts
    );
  const paidFinal = stageKnown
    ? data.recent_tournaments.reduce((total, row) => total + row.hand_history.paid_observed, 0)
    : null;

  const ftDelta = n ? s.final_table_rate - 50 : null;
  const hasRange = s.normalized_profit_minimum_cents !== null
    && s.normalized_profit_minimum_cents !== undefined
    && s.normalized_profit_maximum_cents !== null
    && s.normalized_profit_maximum_cents !== undefined;
  const evSubHtml = estimated
    ? `<span>Без РБ <b>${escapeHtml(battleEstimateMoney(normalized, true, { signed: true }))}</b> (${escapeHtml(battlePercent(normalizedRoi, { estimated: true, signed: true }))})</span>${hasRange ? `<span>Диапазон ${escapeHtml(battleMoney(s.normalized_profit_minimum_cents + rb.rakebackCents, { signed: true }))}…${escapeHtml(battleMoney(s.normalized_profit_maximum_cents + rb.rakebackCents, { signed: true }))}</span>` : ""}`
    : normalized === null
      ? `<span>Нет модели для ${s.model_missing_tournaments} турниров</span>`
      : `<span>Без РБ <b>${escapeHtml(battleMoney(normalized, { signed: true }))}</b> (${escapeHtml(battlePercent(normalizedRoi, { signed: true }))})</span>`;

  const koSubHtml = paidAverage === null
    ? `<span>Норма 0,444</span><span>Точных KO: ${s.paid_ko_known_tournaments}/${n}</span>`
    : `<span><b>${paidEstimated ? "≈ " : ""}${escapeHtml(battleNumber(paidCount))}</b> KO${stageKnown ? ` (${escapeHtml(battleNumber(paidFinal))} ФТ · ${escapeHtml(battleNumber(s.paid_knockouts - paidFinal))} Rush)` : ""}</span><span>Норма 0,444 (Δ ${escapeHtml(battleKoNumber(paidDelta, true))})</span>`;

  document.getElementById("summary-grid").innerHTML = `
    <div class="kpi-hero-row">
      <article class="kpi-card is-hero ${moneyToneClass(rb.profitWithRakebackCents)}">
        <div class="kpi-top">
          <span class="kpi-label">Факт с РБ</span>
          ${actualRoiWithRb !== null ? `<span class="kpi-badge ${moneyToneClass(actualRoiWithRb)}">ROI ${escapeHtml(battlePercent(actualRoiWithRb, { signed: true }))}</span>` : ""}
        </div>
        <div class="kpi-main">
          <strong class="kpi-value">${escapeHtml(battleMoney(rb.profitWithRakebackCents, { signed: true }))}</strong>
        </div>
        <div class="kpi-sub">
          <span>Без РБ <b>${escapeHtml(battleMoney(s.net_profit_cents, { signed: true }))}</b> (${escapeHtml(battlePercent(actualRoi, { signed: true }))})</span>
          <span>РБ <b>${escapeHtml(battleMoney(rb.rakebackCents, { signed: true }))}</b></span>
        </div>
      </article>

      <article class="kpi-card is-hero ${normalizedWithRb === null ? "is-neutral" : moneyToneClass(normalizedWithRb)}">
        <div class="kpi-top">
          <span class="kpi-label">По ср. баунти с РБ</span>
          ${normalizedRoiWithRb !== null ? `<span class="kpi-badge ${moneyToneClass(normalizedRoiWithRb)}">ROI ${escapeHtml(battlePercent(normalizedRoiWithRb, { estimated, signed: true }))}</span>` : ""}
        </div>
        <div class="kpi-main">
          <strong class="kpi-value">${escapeHtml(battleEstimateMoney(normalizedWithRb, estimated, { signed: true }))}</strong>
        </div>
        <div class="kpi-sub">${evSubHtml}</div>
      </article>

      <article class="kpi-card is-hero ${paidDelta === null ? "is-neutral" : moneyToneClass(paidDelta)}">
        <div class="kpi-top">
          <span class="kpi-label">Оплаченные KO</span>
          ${paidRelative !== null ? `<span class="kpi-badge ${moneyToneClass(paidDelta)}">${escapeHtml(paidRelative)}% к норме</span>` : ""}
        </div>
        <div class="kpi-main">
          <strong class="kpi-value">${paidAverage === null ? "—" : `${paidEstimated ? "≈ " : ""}${escapeHtml(battleKoNumber(paidAverage))}`}</strong>
          ${paidAverage !== null ? `<span class="kpi-unit">/ турнир</span>` : ""}
        </div>
        <div class="kpi-sub">${koSubHtml}</div>
      </article>
    </div>

    <div class="kpi-strip cols-6">
      <article class="kpi-card">
        <span class="kpi-label">Турниры</span>
        <strong class="kpi-value">${escapeHtml(formatInteger(n))}</strong>
        <div class="kpi-sub"><span>${escapeHtml(formatInteger(s.hand_history_count))} раздач · ${s.complete_hand_histories}/${n} полн.</span></div>
      </article>

      <article class="kpi-card">
        <div class="kpi-top">
          <span class="kpi-label">Топ-9</span>
          ${ftDelta !== null ? `<span class="kpi-badge ${comparisonClass(ftDelta)}">${escapeHtml(formatDelta(ftDelta))}</span>` : ""}
        </div>
        <strong class="kpi-value">${escapeHtml(formatPercent(s.final_table_rate))}</strong>
        <div class="kpi-sub"><span>${s.final_tables} из ${n} · норма 50%</span></div>
      </article>

      <article class="kpi-card">
        <span class="kpi-label">Топ-3</span>
        <strong class="kpi-value">${escapeHtml(formatPercent(s.top_three_rate))}</strong>
        <div class="kpi-sub"><span>${s.top_three} · норма 16,67%</span></div>
      </article>

      <article class="kpi-card">
        <span class="kpi-label">Победы</span>
        <strong class="kpi-value">${escapeHtml(formatPercent(s.win_rate))}</strong>
        <div class="kpi-sub"><span>${s.wins} · норма 5,56%</span></div>
      </article>

      <article class="kpi-card">
        <span class="kpi-label">Ср. место / ФТ</span>
        <strong class="kpi-value">${n ? escapeHtml(battleNumber(s.average_place)) : "—"} <span class="kpi-unit">/ ${escapeHtml(battleNumber(s.average_final_place))}</span></strong>
        <div class="kpi-sub"><span>нормы 9,5 / 5</span></div>
      </article>

      <article class="kpi-card">
        <span class="kpi-label">В призах</span>
        <strong class="kpi-value">${escapeHtml(formatPercent(s.cash_rate))}</strong>
        <div class="kpi-sub"><span>Рейк 8%: ${escapeHtml(battleMoney(s.total_rake_cents))}</span></div>
      </article>
    </div>
  `;

  const moneyRows = [
    { label: "Бай-ины", value: battleMoney(s.total_buy_ins_cents) },
    { label: "Выплаты за места", value: battleMoney(s.main_prizes_cents) },
    { label: "Mystery-баунти", value: battleMoney(s.bounties_cents) },
    { label: "Все выплаты", value: battleMoney(s.total_payout_cents) },
    { label: "Рейк (8%)", value: battleMoney(s.total_rake_cents) },
    { label: "Рейкбек", value: battleMoney(rb.rakebackCents, { signed: true }), tone: "is-positive" },
    { label: "Факт без РБ", value: battleMoney(s.net_profit_cents, { signed: true }), tone: moneyToneClass(s.net_profit_cents) },
    { label: "Факт с РБ", value: battleMoney(rb.profitWithRakebackCents, { signed: true }), tone: moneyToneClass(rb.profitWithRakebackCents), highlight: true },
    { label: `Ср. баунти без РБ${estimated ? " (≈)" : ""}`, value: battleEstimateMoney(normalized, estimated, { signed: true }), tone: normalized === null ? "" : moneyToneClass(normalized) },
    { label: `Ср. баунти с РБ${estimated ? " (≈)" : ""}`, value: battleEstimateMoney(normalizedWithRb, estimated, { signed: true }), tone: normalizedWithRb === null ? "" : moneyToneClass(normalizedWithRb), highlight: true },
  ];
  const ledger = `
    <div class="finance-ledger">
      ${moneyRows
        .map(
          (row) => `
            <div class="ledger-row ${row.tone || ""} ${row.highlight ? "is-highlight" : ""}">
              <span class="ledger-label"><strong>${escapeHtml(row.label)}</strong></span>
              <b class="ledger-value">${escapeHtml(row.value)}</b>
            </div>
          `
        )
        .join("")}
    </div>
  `;

  const stakeRows = data.stakes
    .map((row) => {
      const bonus = calculateRakeback(row).rakebackCents;
      const value = battleNormalized(row);
      const estimate = row.normalized_profit_cents === null;
      const factWithRb = row.net_profit_cents + bonus;
      const evWithRb = value === null ? null : value + bonus;
      const fRoi = battleRoi(row.net_profit_cents, row.total_buy_ins_cents);
      const fRoiRb = battleRoi(factWithRb, row.total_buy_ins_cents);
      const eRoi = battleRoi(value, row.total_buy_ins_cents);
      const eRoiRb = battleRoi(evWithRb, row.total_buy_ins_cents);
      return `
        <tr>
          <td><strong>${centsToCurrency(row.buy_in_cents)}</strong></td>
          <td class="is-num">${row.total_tournaments}</td>
          <td class="is-num">${formatPercent(row.final_table_rate)}</td>
          <td class="is-num">${battleNumber(row.average_final_place)}</td>
          <td class="is-num ${moneyTextClass(factWithRb)}">${battleMoney(factWithRb, { signed: true })}</td>
          <td class="is-num ${evWithRb === null ? "" : moneyTextClass(evWithRb)}">${battleEstimateMoney(evWithRb, estimate, { signed: true })}</td>
          <td class="is-num">
            <span class="${fRoi === null ? "" : moneyTextClass(fRoi)}">${battlePercent(fRoi, { signed: true })}</span>
            <small>с РБ ${battlePercent(fRoiRb, { signed: true })}</small>
          </td>
          <td class="is-num">
            <span class="${eRoi === null ? "" : moneyTextClass(eRoi)}">${battlePercent(eRoi, { estimated: estimate, signed: true })}</span>
            <small>с РБ ${battlePercent(eRoiRb, { estimated: estimate, signed: true })}</small>
          </td>
          <td class="is-num tone-muted">${row.model_covered_tournaments}/${row.total_tournaments}${row.estimated_tournaments ? ` · ≈${row.estimated_tournaments}` : ""}</td>
        </tr>
      `;
    })
    .join("");

  const stakes = data.stakes.length
    ? `
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Бай-ин</th>
              <th class="is-num">Турниры</th>
              <th class="is-num">ФТ %</th>
              <th class="is-num">Ср. ФТ</th>
              <th class="is-num">Факт + РБ</th>
              <th class="is-num">Ср. баунти + РБ</th>
              <th class="is-num">Факт ROI</th>
              <th class="is-num">ROI ср. баунти</th>
              <th class="is-num">Охват</th>
            </tr>
          </thead>
          <tbody>${stakeRows}</tbody>
        </table>
      </div>
    `
    : getEmptyStateHtml();

  const historyRows = data.recent_tournaments
    .map((row) => {
      const evProfit = row.normalized_profit_cents ?? row.estimated_normalized_profit_cents;
      const evEstimated = row.normalized_profit_cents === null;
      return `
        <tr ${battleOnlyMissing && row.paid_knockouts !== null ? "hidden" : ""}>
          <td>
            <span class="tone-muted">${escapeHtml(formatDateTime(row.started_at))}</span>
            <small>#${escapeHtml(row.tournament_id)}</small>
          </td>
          <td class="is-num">${centsToCurrency(row.buy_in_cents)}</td>
          <td class="is-center"><span class="place-badge ${placeBadgeClass(row.place, { battle: true })}">${row.place}</span></td>
          <td class="is-num">${battleMoney(row.main_prize_cents)}</td>
          <td class="is-num">${battleMoney(row.bounty_cash_cents)}</td>
          <td class="is-num">${battleMoney(row.payout_cents)}</td>
          <td class="is-num ${moneyTextClass(row.profit_cents)}">${battleMoney(row.profit_cents, { signed: true })}</td>
          <td class="is-num ${evProfit === null || evProfit === undefined ? "" : moneyTextClass(evProfit)}">${battleEstimateMoney(evProfit, evEstimated, { signed: true })}</td>
          <td class="ko-cell">${battleKoCell(row)}</td>
        </tr>
      `;
    })
    .join("");

  const historyFilterHtml = `
    <label class="missing-toggle">
      <input id="battle-only-missing" type="checkbox" ${battleOnlyMissing ? "checked" : ""} ${s.missing_ev_tournaments ? "" : "disabled"}>
      <span>Только без точных KO (${s.missing_ev_tournaments})</span>
    </label>
  `;

  const historyTable = data.recent_tournaments.length
    ? `
      <div class="table-scroll is-tall">
        <table class="data-table">
          <thead>
            <tr>
              <th>Дата</th>
              <th class="is-num">Бай-ин</th>
              <th class="is-center">Место</th>
              <th class="is-num">За место</th>
              <th class="is-num">Баунти</th>
              <th class="is-num">Выплата</th>
              <th class="is-num">Профит</th>
              <th class="is-num">По ср. баунти</th>
              <th>Оплаченные KO</th>
            </tr>
          </thead>
          <tbody>${historyRows}</tbody>
        </table>
      </div>
    `
    : getEmptyStateHtml();

  const refsTable = `
    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>Бай-ин</th>
            <th class="is-num">Среднее баунти / KO</th>
            <th>Распределение наград</th>
          </tr>
        </thead>
        <tbody>
          ${data.references
            .map(
              (ref) => `
                <tr>
                  <td><strong>${centsToCurrency(ref.buy_in_cents)}</strong></td>
                  <td class="is-num">$${(ref.average_bounty_cents / 100).toFixed(5)}</td>
                  <td>
                    <details class="mini-details">
                      <summary>Вероятности (${ref.prizes.length})</summary>
                      <div class="mini-details-body">
                        ${ref.prizes
                          .map(
                            (prize) =>
                              `<div class="chart-tooltip-row"><span>${centsToCurrency(prize.payout_cents)}</span><b class="num">${formatInteger(prize.weight)} / 100M</b></div>`
                          )
                          .join("")}
                      </div>
                    </details>
                  </td>
                </tr>
              `
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;

  const allPlacesMeta = n
    ? `<span class="benchmark-legend"><i></i>Норма 5,56% (${formatDecimal(n / 18)})</span>`
    : "";
  const ftPlacesMeta = s.final_tables
    ? `<span class="benchmark-legend"><i></i>Норма 11,11% (${formatDecimal(s.final_tables / 9)})</span>`
    : "";

  document.getElementById("battle-panels").innerHTML = `
    <div class="battle-panels">
      <div class="battle-top-grid">
        ${battlePanel("Динамика прибыли", battleTrend(data), n ? `${formatInteger(n)} турниров` : "")}
        ${battlePanel("Финансы", ledger)}
      </div>

      <div class="battle-two-columns">
        ${battlePanel("Все места (1–18)", battleDistribution(data, false), allPlacesMeta)}
        ${battlePanel("Финальный стол (1–9)", battleDistribution(data, true), ftPlacesMeta)}
      </div>

      ${battlePanel("По бай-инам", stakes)}
      ${battlePanel("История турниров", historyTable, historyFilterHtml)}

      <details class="panel collapsible-panel">
        <summary>
          <span>Эталоны Mystery Bounty</span>
          <span class="summary-caret">Таблица выплат и джекпотов ▾</span>
        </summary>
        <div class="collapsible-panel-body">${refsTable}</div>
      </details>
    </div>
  `;

  wireBattleChartHover(data);

  const missingCheckbox = document.getElementById("battle-only-missing");
  if (missingCheckbox) {
    missingCheckbox.addEventListener("change", (event) => {
      battleOnlyMissing = event.target.checked;
      renderBattleDashboard(data);
    });
  }

  document.querySelectorAll("[data-toggle-ko]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const cell = btn.closest(".ko-cell");
      const form = cell?.querySelector(".battle-ko-form");
      if (!form) return;
      form.hidden = !form.hidden;
      if (!form.hidden) {
        form.elements.bounty_knockouts?.focus();
      }
    });
  });

  document.querySelectorAll(".battle-ko-form").forEach((form) => {
    const cancelBtn = form.querySelector(".ko-cancel-btn");
    cancelBtn?.addEventListener("click", () => {
      form.hidden = true;
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const status = form.querySelector("[role='status']");
      const button = form.querySelector("button[type='submit']");
      const payload = {
        tournament_id: form.dataset.id,
        total_knockouts: form.dataset.totalKnockouts === "" ? null : Number(form.dataset.totalKnockouts),
        bounty_knockouts: form.elements.bounty_knockouts.value === "" ? null : Number(form.elements.bounty_knockouts.value),
      };
      button.disabled = true;
      status.textContent = "Сохраняю...";
      try {
        const response = await fetch("/api/battle-royale/knockouts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Ошибка сохранения KO.");
        await refreshDashboard();
      } catch (error) {
        status.textContent = error.message;
        button.disabled = false;
      }
    });
  });
}
