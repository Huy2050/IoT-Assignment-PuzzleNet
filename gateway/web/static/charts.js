/* Lightweight offline Canvas chart renderer for PuzzleNet N06 Event Analytics.
   Zero external CDN dependency — works completely offline. */

(function (global) {
  function setupCanvas(canvas) {
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(260, Math.floor(rect.width || 420));
    const height = Math.max(190, Math.floor(rect.height || 240));
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    return { ctx, width, height };
  }

  function drawEmpty(ctx, width, height, text) {
    ctx.fillStyle = "#93a4c3";
    ctx.font = "13px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text || "Chua co du lieu de ve bieu do", width / 2, height / 2);
  }

  function drawHorizontalBarChart(canvas, items, options) {
    const { ctx, width, height } = setupCanvas(canvas);
    if (!items || !items.length) {
      drawEmpty(ctx, width, height, (options && options.emptyText) || "Chua co su kien nao trong SQLite");
      return;
    }

    const topItems = items.slice(0, 8);
    const padLeft = 155;
    const padRight = 44;
    const padTop = 14;
    const padBottom = 16;
    const plotW = Math.max(60, width - padLeft - padRight);
    const plotH = Math.max(60, height - padTop - padBottom);
    const rowH = plotH / topItems.length;
    const barH = Math.min(22, Math.max(10, rowH * 0.58));
    const maxVal = Math.max(1, ...topItems.map((d) => Number(d.value) || 0));

    topItems.forEach((item, idx) => {
      const yCenter = padTop + idx * rowH + rowH / 2;
      const val = Number(item.value) || 0;
      const barW = Math.max(3, (val / maxVal) * plotW);

      // Label
      ctx.fillStyle = item.highlight ? "#fbbf24" : "#cbd5e1";
      ctx.font = item.highlight ? "bold 11.5px ui-monospace, monospace" : "11.5px ui-monospace, monospace";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      const label = item.label.length > 21 ? item.label.slice(0, 20) + "…" : item.label;
      ctx.fillText(label, padLeft - 8, yCenter);

      // Track
      ctx.fillStyle = "#0b1220";
      ctx.fillRect(padLeft, yCenter - barH / 2, plotW, barH);

      // Bar
      ctx.fillStyle = item.color || (item.highlight ? "#f59e0b" : "#3b82f6");
      ctx.fillRect(padLeft, yCenter - barH / 2, barW, barH);

      // Value
      ctx.fillStyle = "#e6edf7";
      ctx.font = "bold 11.5px ui-monospace, monospace";
      ctx.textAlign = "left";
      ctx.fillText(String(val), padLeft + barW + 6, yCenter);
    });
  }

  function drawGroupedBarChart(canvas, categories, seriesList, options) {
    const { ctx, width, height } = setupCanvas(canvas);
    const allZero =
      !categories ||
      !categories.length ||
      seriesList.every((s) => (s.values || []).every((v) => !v));

    if (allZero) {
      drawEmpty(ctx, width, height, (options && options.emptyText) || "Chua co phien choi nao hoan tat");
      return;
    }

    const padLeft = 42;
    const padRight = 16;
    const padTop = 32;
    const padBottom = 34;
    const plotW = Math.max(80, width - padLeft - padRight);
    const plotH = Math.max(80, height - padTop - padBottom);

    let maxVal = 1;
    seriesList.forEach((s) => {
      (s.values || []).forEach((v) => {
        if (Number(v) > maxVal) maxVal = Number(v);
      });
    });
    const yMax = Math.ceil(maxVal * 1.15);

    // Legend
    let legendX = padLeft;
    ctx.font = "11.5px system-ui, sans-serif";
    ctx.textBaseline = "middle";
    seriesList.forEach((s) => {
      ctx.fillStyle = s.color;
      ctx.fillRect(legendX, 10, 11, 11);
      ctx.fillStyle = "#cbd5e1";
      ctx.textAlign = "left";
      ctx.fillText(s.name, legendX + 16, 16);
      legendX += ctx.measureText(s.name).width + 36;
    });

    // Horizontal grid lines
    const steps = 4;
    ctx.strokeStyle = "rgba(148, 163, 184, 0.16)";
    ctx.lineWidth = 1;
    ctx.font = "11px ui-monospace, monospace";
    ctx.fillStyle = "#93a4c3";
    ctx.textAlign = "right";
    for (let i = 0; i <= steps; i++) {
      const ratio = i / steps;
      const y = padTop + plotH - ratio * plotH;
      const labelVal = (options && options.unit === "s")
        ? (yMax * ratio).toFixed(1)
        : String(Math.round(yMax * ratio));
      ctx.beginPath();
      ctx.moveTo(padLeft, y);
      ctx.lineTo(width - padRight, y);
      ctx.stroke();
      ctx.fillText(labelVal, padLeft - 6, y);
    }

    const groupW = plotW / categories.length;
    const seriesCount = seriesList.length;
    const innerPad = Math.min(18, groupW * 0.18);
    const usableW = Math.max(12, groupW - innerPad * 2);
    const barW = Math.max(8, Math.min(30, (usableW - (seriesCount - 1) * 4) / seriesCount));

    categories.forEach((cat, cIdx) => {
      const groupCenter = padLeft + cIdx * groupW + groupW / 2;
      const totalBarsW = seriesCount * barW + (seriesCount - 1) * 4;
      const startX = groupCenter - totalBarsW / 2;

      seriesList.forEach((s, sIdx) => {
        const val = Number((s.values || [])[cIdx] || 0);
        const h = (val / yMax) * plotH;
        const x = startX + sIdx * (barW + 4);
        const y = padTop + plotH - h;

        ctx.fillStyle = s.color;
        ctx.fillRect(x, y, barW, h);

        if (val > 0) {
          ctx.fillStyle = "#e6edf7";
          ctx.font = "bold 10.5px ui-monospace, monospace";
          ctx.textAlign = "center";
          ctx.textBaseline = "bottom";
          const txt = (options && options.unit === "s") ? `${val.toFixed(1)}` : String(val);
          ctx.fillText(txt, x + barW / 2, y - 3);
        }
      });

      // X-axis category label
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "11.5px ui-monospace, monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillText(cat, groupCenter, padTop + plotH + 8);
    });
  }

  global.PuzzleCharts = {
    drawHorizontalBarChart,
    drawGroupedBarChart,
  };
})(window);
