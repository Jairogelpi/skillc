/**
 * Stock Bubble Chart + Interactive Table
 * D3.js v6 — deterministic, no external network calls
 */

(function () {
  "use strict";

  /* ── dimensions ── */
  const W = 620, H = 640;
  const PAD = 18;

  /* ── colour palette (one per sector, deterministic) ── */
  const SECTOR_ORDER = [
    "Information Technology",
    "Industry",
    "Energy",
    "Financial",
    "ETF"
  ];

  const SECTOR_COLORS = {
    "Information Technology": "#4e79a7",
    "Industry":               "#f28e2b",
    "Energy":                 "#e15759",
    "Financial":              "#76b7b2",
    "ETF":                    "#b07aa1"
  };

  /* ── radius constants ── */
  const ETF_RADIUS   = 18;
  const MIN_RADIUS   = 12;
  const MAX_RADIUS   = 58;

  /* ── state ── */
  let selectedTicker = null;

  /* ── format market cap ── */
  function formatMarketCap(v) {
    if (!v || isNaN(+v)) return "—";
    const n = +v;
    if (n >= 1e12) return (n / 1e12).toFixed(2) + "T";
    if (n >= 1e9)  return (n / 1e9).toFixed(2)  + "B";
    if (n >= 1e6)  return (n / 1e6).toFixed(2)  + "M";
    return n.toLocaleString();
  }

  /* ════════════════════════════════════════════
     MAIN ENTRY
  ════════════════════════════════════════════ */
  d3.csv("data/stock-descriptions.csv").then(function (raw) {

    /* ── parse ── */
    const data = raw.map(function (d) {
      return {
        ticker:    d["ticker"].trim(),
        sector:    d["sector"].trim(),
        name:      d["full name"].trim(),
        marketCap: d["marketCap"] ? +d["marketCap"] : null
      };
    });

    /* ── sort deterministically ── */
    data.sort(function (a, b) {
      const si = SECTOR_ORDER.indexOf(a.sector) - SECTOR_ORDER.indexOf(b.sector);
      if (si !== 0) return si;
      return a.ticker.localeCompare(b.ticker);
    });

    /* ── radius scale (only for non-ETF stocks with marketCap) ── */
    const capValues = data
      .filter(function (d) { return d.marketCap !== null; })
      .map(function (d) { return d.marketCap; });

    const radiusScale = d3.scaleSqrt()
      .domain([0, d3.max(capValues)])
      .range([MIN_RADIUS, MAX_RADIUS]);

    data.forEach(function (d) {
      if (d.sector === "ETF" || d.marketCap === null) {
        d.radius = ETF_RADIUS;
      } else {
        d.radius = radiusScale(d.marketCap);
      }
    });

    /* ── sector cluster positions (arranged in a circle) ── */
    const cx = W / 2, cy = H / 2;
    const clusterR = 190;

    const sectorPositions = {};
    SECTOR_ORDER.forEach(function (s, i) {
      const angle = (i / SECTOR_ORDER.length) * 2 * Math.PI - Math.PI / 2;
      sectorPositions[s] = {
        x: cx + Math.cos(angle) * clusterR,
        y: cy + Math.sin(angle) * clusterR
      };
    });

    /* ── build SVG ── */
    const svg = d3.select("#bubble-chart")
      .attr("width",  W)
      .attr("height", H)
      .attr("viewBox", "0 0 " + W + " " + H);

    /* ── tooltip ── */
    const tooltip = d3.select("#tooltip");

    /* ── force simulation ── */
    const nodes = data.map(function (d) { return Object.assign({}, d); });

    // Deterministic initial positions
    nodes.forEach(function (d) {
      const sp = sectorPositions[d.sector];
      d.x = sp.x;
      d.y = sp.y;
    });

    const simulation = d3.forceSimulation(nodes)
      .force("x", d3.forceX(function (d) {
        return sectorPositions[d.sector].x;
      }).strength(0.55))
      .force("y", d3.forceY(function (d) {
        return sectorPositions[d.sector].y;
      }).strength(0.55))
      .force("collide", d3.forceCollide(function (d) {
        return d.radius + 2.5;
      }).strength(1).iterations(4))
      .force("charge", d3.forceManyBody().strength(-8))
      .stop();

    /* run fixed number of ticks for determinism */
    for (let i = 0; i < 300; i++) simulation.tick();

    /* clamp to SVG bounds */
    nodes.forEach(function (d) {
      d.x = Math.max(d.radius + PAD, Math.min(W - d.radius - PAD, d.x));
      d.y = Math.max(d.radius + PAD, Math.min(H - d.radius - PAD, d.y));
    });

    /* ── draw bubbles ── */
    const bubbleGroup = svg.append("g").attr("class", "bubbles");

    const circles = bubbleGroup.selectAll("circle.bubble")
      .data(nodes, function (d) { return d.ticker; })
      .join("circle")
      .attr("class", "bubble")
      .attr("r",  function (d) { return d.radius; })
      .attr("cx", function (d) { return d.x; })
      .attr("cy", function (d) { return d.y; })
      .attr("fill",   function (d) { return SECTOR_COLORS[d.sector]; })
      .attr("stroke", function (d) { return d3.color(SECTOR_COLORS[d.sector]).darker(0.6); })
      .attr("opacity", 0.88)
      .on("mouseover", function (event, d) {
        if (d.sector === "ETF") return;
        tooltip
          .classed("visible", true)
          .html(
            '<div class="tt-ticker">' + d.ticker + '</div>' +
            '<div class="tt-name">'   + d.name   + '</div>' +
            '<div class="tt-sector">Sector: ' + d.sector + '</div>'
          );
        moveTooltip(event);
      })
      .on("mousemove", function (event) {
        moveTooltip(event);
      })
      .on("mouseout", function () {
        tooltip.classed("visible", false);
      })
      .on("click", function (event, d) {
        selectStock(d.ticker);
      });

    /* ── bubble labels ── */
    const labelGroup = svg.append("g").attr("class", "labels");

    labelGroup.selectAll("text.bubble-label")
      .data(nodes, function (d) { return d.ticker; })
      .join("text")
      .attr("class", "bubble-label")
      .attr("x", function (d) { return d.x; })
      .attr("y", function (d) { return d.y; })
      .text(function (d) { return d.ticker; })
      .style("font-size", function (d) {
        // scale font to fit inside bubble
        const fs = Math.min(11, Math.max(7, d.radius * 0.42));
        return fs + "px";
      });

    /* ── legend (div) ── */
    const legendEl = d3.select("#legend");
    SECTOR_ORDER.forEach(function (s) {
      const item = legendEl.append("div").attr("class", "legend-item");
      item.append("div")
        .attr("class", "legend-swatch")
        .style("background-color", SECTOR_COLORS[s]);
      item.append("span").text(s);
    });

    /* ── build table ── */
    const tbody = d3.select("#stock-table tbody");

    const rows = tbody.selectAll("tr")
      .data(data, function (d) { return d.ticker; })
      .join("tr")
      .attr("data-ticker", function (d) { return d.ticker; })
      .on("click", function (event, d) {
        selectStock(d.ticker);
      });

    rows.append("td").text(function (d) { return d.ticker; });
    rows.append("td").text(function (d) { return d.name; });
    rows.append("td").text(function (d) { return d.sector; });
    rows.append("td").text(function (d) { return formatMarketCap(d.marketCap); });

    /* ════════════════════════════════════════════
       INTERACTION
    ════════════════════════════════════════════ */
    function selectStock(ticker) {
      if (selectedTicker === ticker) {
        /* deselect */
        selectedTicker = null;
        circles.classed("selected", false).attr("opacity", 0.88);
        d3.selectAll("#stock-table tbody tr").classed("highlighted", false);
        return;
      }

      selectedTicker = ticker;

      /* update bubbles */
      circles
        .classed("selected", function (d) { return d.ticker === ticker; })
        .attr("opacity", function (d) { return d.ticker === ticker ? 1 : 0.45; });

      /* update table rows */
      const allRows = d3.selectAll("#stock-table tbody tr");
      allRows.classed("highlighted", function (d) { return d.ticker === ticker; });

      /* scroll highlighted row into view */
      const highlightedRow = document.querySelector(
        "#stock-table tbody tr[data-ticker='" + ticker + "']"
      );
      if (highlightedRow) {
        highlightedRow.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }

    /* ── tooltip positioning ── */
    function moveTooltip(event) {
      const ttNode = tooltip.node();
      const ttW = ttNode.offsetWidth  || 200;
      const ttH = ttNode.offsetHeight || 80;
      let left = event.clientX + 14;
      let top  = event.clientY - 14;
      if (left + ttW > window.innerWidth  - 8) left = event.clientX - ttW - 14;
      if (top  + ttH > window.innerHeight - 8) top  = event.clientY - ttH - 14;
      tooltip.style("left", left + "px").style("top", top + "px");
    }

  }).catch(function (err) {
    console.error("Failed to load data:", err);
    document.getElementById("bubble-chart").insertAdjacentHTML(
      "afterend",
      '<p style="color:red;padding:20px">Error loading data: ' + err.message + '</p>'
    );
  });

}());
