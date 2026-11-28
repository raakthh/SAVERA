/* SAVERA v2 — Customer / Workshop roles. Loads AFTER app.js and overrides its shell,
   login, routing & pages. Reuses existing helpers (pageSlice, pagerHTML, wirePager, badges,
   statCard, fmtIDR, toast, ICONS, Chart.js, modal CSS). Data: SAVERA_DEMO_DATA.json (savera-data.js). */
(function () {
  const D = window.SAVERA_DEMO, $ = (i) => document.getElementById(i);

  let repairCostReferences = null;
  let repairCostReferencesPromise = null;

  const N = (n) => (+n || 0).toLocaleString("id-ID"), today = () => new Date().toISOString().slice(0, 10);
  const cnt = (a, f) => a.reduce((m, x) => ((m[f(x)] = (m[f(x)] || 0) + 1), m), {});
  const W = { sr: D.service_requests.map((x) => ({ ...x })), ro: D.repair_orders.map((x) => ({ ...x })), q: D.repair_queue.map((x) => ({ ...x })),
    po: D.purchase_orders.map((x) => ({ ...x })), tx: D.inventory_transactions.map((x) => ({ ...x })), inv: D.inventory.map((x) => ({ ...x })) };
  const SUP = Object.fromEntries(D.suppliers.map((s) => [s.supplier_id, s])), PART = Object.fromEntries(D.spareparts.map((p) => [p.part_id, p]));
  const CUST = Object.fromEntries(D.customers.map((c) => [c.customer_id, c]));
  const invOf = (id) => W.inv.find((i) => i.part_id === id);
  const stStatus = (i) => (i.current_stock <= i.safety_stock ? "Critical" : i.current_stock <= i.reorder_point ? "Low" : "Healthy");
  const OPEN_PO = ["Draft", "Ordered", "Partially Received"];
  const pend = (pid) => W.po.filter((p) => p.part_id === pid && OPEN_PO.includes(p.status)).reduce((a, p) => a + p.quantity, 0);
  const bs = (s) => { const m = { Completed: "ok", Received: "ok", Approved: "ok", "In Progress": "review", "In Repair": "review", Ordered: "review", "Under Assessment": "review", Waiting: "pending", "Partially Received": "pending", Cancelled: "rejected" }; return `<span class="badge badge-${m[s] || "neutral"}">${s}</span>`; };
  const bsev = (s) => badgeSeverity(String(s).toLowerCase());
  const PAL = ["#0B2545", "#13A8C4", "#5BC0DE", "#8DA9C4", "#F2A541", "#E4572E"];

  /* ---------- stock ledger ---------- */
  function addTx(pid, type, qty, refType, refId, cost, notes) {
    let i = invOf(pid);
    if (type === "OUT" && (!i || i.current_stock < qty)) return false;
    if (!i) { const p = PART[pid] || {}; i = { inventory_id: "INV-" + pid, part_id: pid, part_name: p.part_name || pid, brand: p.brand, model: p.model, vehicle_part: p.vehicle_part, current_stock: 0, reorder_point: 0, safety_stock: 0, unit: p.unit || "pcs", location: "Main Warehouse" }; W.inv.push(i); }
    i.current_stock += type === "IN" ? qty : -qty; i.last_updated = today();
    W.tx.push({ transaction_id: "TRX" + String(W.tx.length + 1).padStart(4, "0"), transaction_date: today(), part_id: pid, part_name: i.part_name, transaction_type: type, quantity: qty, unit: i.unit, reference_type: refType, reference_id: refId, unit_cost: cost, total_cost: cost * qty, notes });
    return true;
  }
  /* ---------- CV analysis + cost (derived from dataset, deterministic) ---------- */
  const lc = (s) => String(s || "").toLowerCase();
  function costFor(part, dt, sev, brand) {
    let best = null, bsc = -1;
    D.repair_costs.forEach((r) => { const sc = (lc(r.vehicle_part) === lc(part) ? 3 : 0) + (lc(r.damage_type) === lc(dt) ? 2 : 0) + (lc(r.severity) === lc(sev) ? 1 : 0) + (r.brand === brand ? 1 : 0); if (sc > bsc) { bsc = sc; best = r; } });
    return best;
  }
  function cvAnalyze(sr) {
    /* Customer-submitted request: the assessment stored at submit time is the single source of truth (same numbers for Customer & Workshop). */
    if (sr.assessment) { const a = sr.assessment; return { part: a.area, type: a.type, severity: a.severity, pct: a.pct, action: a.action, conf: a.conf, rc: costFor(a.area, a.type, a.severity, sr.brand) }; }
    const rc = costFor(sr.initial_damage_area, sr.initial_damage_type, sr.initial_severity, sr.brand);
    const m = RAW_DATA.filter((r) => lc(sr.initial_damage_area).includes(lc(r.part)) || lc(r.part).includes(lc(sr.initial_damage_area).split(" ").pop()));
    const pool = m.length ? m : RAW_DATA;
    return { part: sr.initial_damage_area, type: sr.initial_damage_type, severity: rc.severity, pct: rc.damage_percentage, action: rc.repair_action, conf: pool.reduce((a, d) => a + d.confidence, 0) / pool.length, rc };
  }
  const partFor = (sr, part) => D.spareparts.find((p) => lc(p.vehicle_part) === lc(part) && p.brand === sr.brand && p.model === sr.model) || D.spareparts.find((p) => lc(p.vehicle_part) === lc(part) && p.brand === sr.brand) || D.spareparts.find((p) => lc(p.vehicle_part) === lc(part));

  /* ---------- generic list view: search / filter / sort / pagination ---------- */
  const LV = {}, ACT = {}, CH = [];
  function lv(key, c) {
    LV[key] = c; state.lf = state.lf || {};
    const f = state.lf[key] || (state.lf[key] = { q: "", fl: "all", sortKey: c.sk || c.cols[0].k, sortDir: c.sd || "asc", page: 1, perPage: 10 });
    const all = c.rows(), q = f.q.toLowerCase();
    let rows = all.filter((r) => (!q || JSON.stringify(r).toLowerCase().includes(q)) && (f.fl === "all" || r[c.fk] === f.fl));
    rows.sort((a, b) => { let x = a[f.sortKey], y = b[f.sortKey]; if (typeof x === "string") { x = x.toLowerCase(); y = String(y).toLowerCase(); } return (x < y ? -1 : x > y ? 1 : 0) * (f.sortDir === "asc" ? 1 : -1); });
    const { pageRows, total } = pageSlice(rows, f), ar = (k) => (f.sortKey === k ? (f.sortDir === "asc" ? "↑" : "↓") : "");
    const opts = c.fk ? [...new Set(all.map((r) => r[c.fk]))].sort() : [];
    return `<div class="card" data-lv="${key}"><div class="card-title" style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px;"><span>${c.title}</span><div style="display:flex;gap:8px;">${c.head || ""}</div></div>
    ${c.desc ? `<div class="card-desc">${c.desc}</div>` : ""}
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin:14px 0;"><div style="position:relative;flex:1;min-width:220px;"><span style="position:absolute;left:11px;top:11px;color:var(--ink-500);">${ICONS.search}</span><input class="input lv-q" placeholder="Search..." style="padding-left:36px;" value="${f.q.replace(/"/g, "&quot;")}"></div>
    ${c.fk ? `<select class="select lv-fl" style="width:190px;"><option value="all">All ${c.fl || c.fk}</option>${opts.map((o) => `<option ${f.fl === o ? "selected" : ""}>${o}</option>`).join("")}</select>` : ""}</div>
    <div class="table-wrap"><table><thead><tr>${c.cols.map((k) => `<th class="sortable" data-k="${k.k}">${k.l} <span class="arrow">${ar(k.k)}</span></th>`).join("")}${c.act ? "<th>Action</th>" : ""}</tr></thead><tbody>
    ${pageRows.length ? pageRows.map((r) => `<tr>${c.cols.map((k) => `<td${k.m ? ' style="font-family:var(--font-mono);"' : ""}>${k.f ? k.f(r) : r[k.k] ?? "–"}</td>`).join("")}${c.act ? `<td style="white-space:nowrap;">${c.act(r)}</td>` : ""}</tr>`).join("") : `<tr><td colspan="${c.cols.length + 1}"><div class="empty-state">${ICONS.search}<div>No data matches your filters.</div></div></td></tr>`}</tbody></table></div>${pagerHTML(key, f, total)}</div>`;
  }
  const btn = (act, id, label, cls) => `<button class="btn ${cls || "btn-ghost"} btn-sm" data-act="${act}" data-id="${id}">${label}</button>`;
  function wire() {
    document.querySelectorAll("[data-lv]").forEach((el) => {
      const k = el.dataset.lv, f = state.lf[k], q = el.querySelector(".lv-q"), fl = el.querySelector(".lv-fl");
      q.oninput = () => { f.q = q.value; f.page = 1; state.refocus = k; renderContent(); };
      if (fl) fl.onchange = () => { f.fl = fl.value; f.page = 1; renderContent(); };
      el.querySelectorAll("th.sortable").forEach((th) => (th.onclick = () => { const c = th.dataset.k; if (f.sortKey === c) f.sortDir = f.sortDir === "asc" ? "desc" : "asc"; else { f.sortKey = c; f.sortDir = "asc"; } renderContent(); }));
      wirePager(el.querySelector(".pager"), f);
      if (state.refocus === k) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); state.refocus = null; }
    });
    document.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => ACT[b.dataset.act](b.dataset.id, b)));
  }
  const grid = (n, h) => `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(${n}px,1fr));gap:16px;margin-bottom:18px;">${h}</div>`;
  const sc = (l, v, i, d) => statCard(l, v, ICONS[i], "#E6F7FB", "#0E9EB8", d || "", "");
  const chart = (id, type, labels, data, name, multi) => CH.push({ id, type, labels, data, name, multi });
  const cbox = (id, t) => `<div class="card"><div class="card-title">${t}</div><div style="height:230px;"><canvas id="${id}"></canvas></div></div>`;
  function drawCharts() {
    CH.splice(0).forEach((c) => { const el = $(c.id); if (!el) return; const ds = c.multi ? c.data : [{ label: c.name, data: c.data }];
      new Chart(el, { type: c.type, data: { labels: c.labels, datasets: ds.map((d, i) => ({ ...d, backgroundColor: c.type === "line" ? PAL[i + 1] : c.type === "bar" && ds.length > 1 ? PAL[i] : PAL.slice(0, 6), borderColor: PAL[i + 1], tension: 0.3 })) },
        options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: c.type === "doughnut" || ds.length > 1, position: "bottom" } } } }); });
  }

  /* ---------- state helpers ---------- */
  const roOf = (id) => W.ro.find((r) => r.service_request_id === id), qOf = (roid) => W.q.find((q) => q.repair_order_id === roid);
  const me = () => state.user.cid;

  const mySR = () =>
    Array.isArray(state.customerServiceRequests)
      ? state.customerServiceRequests
      : [];

  const active = (s) =>
    !["Completed", "Cancelled"].includes(s.request_status);

  /* ================= CUSTOMER PAGES ================= */
  const stepper = (st) => { const S = ["Submitted", "Under Assessment", "Approved", "In Repair", "Completed"], i = S.indexOf(st); return `<div style="display:flex;gap:4px;margin:10px 0 2px;">${S.map((s, k) => `<div style="flex:1;"><div style="height:6px;border-radius:4px;background:${st === "Cancelled" ? "#e2e8f0" : k <= i ? "var(--cyan-500)" : "#e2e8f0"};"></div><div style="font-size:10.5px;color:var(--ink-500);margin-top:4px;">${s}</div></div>`).join("")}</div>`; };
  function c_dashboard() {
    const s = mySR(), a = s.filter(active);
    return grid(200, sc("My Vehicles", (state.customerVehicles || []).length, "car") + sc("Active Requests", a.length, "clock") + sc("In Repair", s.filter((x) => x.request_status === "In Repair").length, "wrench") + sc("Completed", s.filter((x) => x.request_status === "Completed").length, "check")) +
      `<div class="card"><div class="card-title">Active Repairs</div>${a.length ? a.map((x) => { const r = roOf(x.service_request_id), q = r && qOf(r.repair_order_id); return `<div style="padding:12px 0;border-bottom:1px solid #eef2f7;"><div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;"><b style="color:var(--navy-900);">${x.brand} ${x.model} · ${x.plate_number}</b>${bs(x.request_status)}</div><div style="font-size:12px;color:var(--ink-500);">${x.service_request_id} · ${x.customer_complaint}${q ? ` · Queue #${q.queue_number}` : ""}</div>${stepper(x.request_status)}</div>`; }).join("") : `<div class="empty-state">${ICONS.check}<div>No active requests.</div></div>`}<div style="margin-top:14px;"><button class="btn btn-primary btn-sm" data-nav="c-request">${ICONS.plus} New Service Request</button></div></div>`;
  }
  function c_vehicles() {
      const vehicles = state.customerVehicles || [];
      const requests = mySR();

      return lv("cv", {
        title: "My Vehicles",
        desc: "Registered vehicles linked to your account",
        fk: "brand",
        fl: "brands",
        sk: "brand",

        cols: [
          { k: "plate", l: "Plate", m: 1 },
          { k: "brand", l: "Brand" },
          { k: "model", l: "Model" },
          { k: "year", l: "Year" },
          { k: "type", l: "Type" },
          { k: "trans", l: "Transmission" },
          { k: "fuel", l: "Fuel" },
          { k: "reqs", l: "Requests" }
        ],

        rows: () => vehicles.map((v) => ({
          id: v.vehicle_id,
          plate: v.plate_number,
          brand: v.brand,
          model: v.model,
          year: v.year,
          type: v.vehicle_type,
          trans: v.transmission,
          fuel: v.fuel_type,
          reqs: requests.filter(
            (s) => String(s.vehicle_id) === String(v.vehicle_id)
          ).length
        })),

        act: (r) => btn("newreq", r.id, "New request", "btn-primary")
      });
  }
  ACT.newreq = (id) => { state.rq = { vid: id }; state.view = "c-request"; renderShell(); };

  function c_request() {
    const rq = state.rq || (state.rq = {});
    const vs = state.customerVehicles || [];
    const v = vs.find(
      (x) => String(x.vehicle_id) === String(rq.vid)
    );

    const types = [...new Set(
      D.service_requests.map((s) => s.service_type)
    )];

    const areas = repairCostReferences?.vehicle_parts || [];
    const dts = repairCostReferences?.damage_types || [];
    const photos = rq.photos || [];
    const locked = Boolean(rq.createdServiceRequestId);
    const cv = rq.cv;

    const safeFileName = (name) =>
      String(name ?? "").replace(/[&<>"']/g, (c) => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      }[c]));

    if (rq.done) {
      return `<div class="card" style="text-align:center;padding:40px;">
        ${ICONS.check}
        <h3 style="color:var(--navy-900);">Request ${safeFileName(rq.done)} submitted</h3>
        <p style="color:var(--ink-500);">The workshop will assess it shortly.</p>
        <button class="btn btn-primary" data-nav="c-status">Track Repair Status</button>
      </div>`;
    }

    const renderAssessment = (photo) => {
      const prediction = photo.prediction || {};
      const detections = Array.isArray(prediction.detections)
        ? prediction.detections
        : [];
      const severity = prediction.severity;

      const imageWidth = Number(prediction.image_size?.width || 0);
      const imageHeight = Number(prediction.image_size?.height || 0);

      const bboxOverlay =
        imageWidth > 0 && imageHeight > 0 && detections.length
          ? `
            <svg
              viewBox="0 0 ${imageWidth} ${imageHeight}"
              preserveAspectRatio="xMidYMid meet"
              style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none;"
              aria-hidden="true"
            >
              ${detections.map((d, index) => {
                if (!Array.isArray(d.bbox) || d.bbox.length !== 4) {
                  return "";
                }

                const [x1, y1, x2, y2] = d.bbox.map(Number);

                if (
                  ![x1, y1, x2, y2].every(Number.isFinite) ||
                  x2 <= x1 ||
                  y2 <= y1
                ) {
                  return "";
                }

                const label = safeFileName(d.label || "Damage");
                const confidence = (Number(d.confidence || 0) * 100).toFixed(1);

                return `
                  <g>
                    <rect
                      x="${x1}"
                      y="${y1}"
                      width="${x2 - x1}"
                      height="${y2 - y1}"
                      fill="none"
                      stroke="#ef4444"
                      stroke-width="${Math.max(imageWidth, imageHeight) * 0.003}"
                    />
                    <text
                      x="${x1}"
                      y="${Math.max(20, y1 - 8)}"
                      fill="#ffffff"
                      stroke="#991b1b"
                      stroke-width="${Math.max(imageWidth, imageHeight) * 0.0015}"
                      paint-order="stroke"
                      font-size="${Math.max(imageWidth, imageHeight) * 0.025}"
                      font-weight="bold"
                    >${index + 1}. ${label} ${confidence}%</text>
                  </g>
                `;
              }).join("")}
            </svg>
          `
          : "";

      return `
        <div class="card" style="margin-top:12px;">
          <div style="font-weight:700;margin-bottom:10px;">
            ${safeFileName(photo.name)}
          </div>

          <div style="position:relative;width:100%;height:260px;background:#f3f4f6;border-radius:10px;overflow:hidden;">
            <img
              src="${photo.previewUrl}"
              alt="${safeFileName(photo.name)}"
              style="display:block;width:100%;height:100%;object-fit:contain;"
            >
            ${bboxOverlay}
          </div>

          <div style="margin-top:12px;">
            <b>Hasil deteksi kerusakan</b>
            ${
              detections.length
                ? detections.map((d, index) => `
                  <div style="padding:10px;margin-top:8px;background:var(--surface-2,#f5f7f8);border-radius:8px;">
                    <div style="font-weight:600;">
                      ${index + 1}. ${safeFileName(d.label || "Kerusakan terdeteksi")}
                    </div>
                    <div style="font-size:13px;color:var(--ink-500);margin-top:4px;">
                      Komponen: ${safeFileName(d.part || "Tidak teridentifikasi")}
                    </div>
                    <div style="font-size:13px;color:var(--ink-500);">
                      Confidence deteksi:
                      ${(Number(d.confidence || 0) * 100).toFixed(1)}%
                    </div>
                    ${
                      Array.isArray(d.bbox)
                        ? `<div style="font-size:12px;color:var(--ink-500);">
                            Bounding box: ${d.bbox.map((n) => Number(n).toFixed(1)).join(", ")}
                          </div>`
                        : ""
                    }
                  </div>
                `).join("")
                : `<p style="color:var(--ink-500);">Tidak ada kerusakan yang berhasil dideteksi pada foto ini.</p>`
            }
          </div>

          <div style="margin-top:12px;padding:12px;background:var(--surface-2,#f5f7f8);border-radius:8px;">
            <b>Estimasi tingkat keparahan</b>
            ${
              severity
                ? `<div style="margin-top:5px;">
                    ${safeFileName(severity.level || "Tidak diketahui")}
                    · Confidence ${(Number(severity.confidence || 0) * 100).toFixed(1)}%
                  </div>`
                : `<div style="color:var(--ink-500);margin-top:5px;">Severity tidak tersedia.</div>`
            }
          </div>

          ${
            prediction.description
              ? `<p style="font-size:13px;margin-top:12px;">
                  ${safeFileName(prediction.description)}
                </p>`
              : ""
          }
        </div>
      `;
    };

    return `<div class="card">
      <div class="card-title">Service Request</div>
      <div class="card-desc">
        Vehicle → Request → Upload Photo → AI Analysis → Submit
      </div>

      <div class="row-2" style="margin-top:14px;">
        <div class="field">
          <label>1. Vehicle</label>
          <select class="select" id="rqV" ${locked ? "disabled" : ""}>
            <option value="">Select vehicle…</option>
            ${vs.map((x) => `
              <option value="${x.vehicle_id}" ${String(x.vehicle_id) === String(rq.vid) ? "selected" : ""}>
                ${safeFileName(x.brand)} ${safeFileName(x.model)} · ${safeFileName(x.plate_number)}
              </option>
            `).join("")}
          </select>
        </div>

        <div class="field">
          <label>Service type</label>
          <select class="select" id="rqT" ${locked ? "disabled" : ""}>
            ${types.map((t) => `
              <option ${rq.type === t ? "selected" : ""}>${safeFileName(t)}</option>
            `).join("")}
          </select>
        </div>
      </div>

      <div class="row-2">
        <div class="field">
          <label>Damaged area</label>
          <select class="select" id="rqA" ${!repairCostReferences || locked ? "disabled" : ""}>
            ${
              repairCostReferences
                ? areas.map((t) => `<option ${rq.area === t ? "selected" : ""}>${safeFileName(t)}</option>`).join("")
                : `<option value="">Memuat pilihan...</option>`
            }
          </select>
        </div>

        <div class="field">
          <label>Damage type</label>
          <select class="select" id="rqD" ${!repairCostReferences || locked ? "disabled" : ""}>
            ${
              repairCostReferences
                ? dts.map((t) => `<option ${rq.dt === t ? "selected" : ""}>${safeFileName(t)}</option>`).join("")
                : `<option value="">Memuat pilihan...</option>`
            }
          </select>
        </div>
      </div>

      <div class="field">
        <label>Complaint</label>
        <textarea class="input" id="rqC" ${locked ? "disabled" : ""} placeholder="Describe the damage…">${safeFileName(rq.note || "")}</textarea>
      </div>

      <div class="field">
        <label>2. Upload photos (${photos.length}/6 selected)</label>
        <input
          type="file"
          id="rqF"
          accept="image/jpeg,image/png,image/webp"
          multiple
          class="input"
          ${locked ? "disabled" : ""}
        >

        ${
          photos.length
            ? `<div class="sv-thumbs">
                ${photos.map((photo, index) => `
                  <div style="width:110px;">
                    <div class="sv-thumb" style="width:100%;height:76px;position:relative;">
                      <img src="${photo.previewUrl}" alt="${safeFileName(photo.name)}">
                      <button
                        type="button"
                        class="sv-rm"
                        data-rq-remove="${index}"
                        aria-label="Hapus foto"
                        ${locked ? "disabled" : ""}
                      >×</button>
                    </div>
                    <div style="font-size:10px;margin-top:5px;overflow-wrap:anywhere;color:var(--ink-500);">
                      ${safeFileName(photo.name)}
                    </div>
                  </div>
                `).join("")}
              </div>`
            : ""
        }
      </div>

      <div style="display:flex;gap:10px;flex-wrap:wrap;">

        <button
          class="btn btn-accent"
          id="rqRun"
          ${cv && rq.costEstimate ? "disabled" : ""}
        >
          ${ICONS.spark}
          ${
            cv
              ? rq.costEstimate
                ? "AI Analysis Completed"
                : "Retry Cost Estimation"
              : "3. Run AI Analysis"
          }
        </button>

      </div>

      ${
        cv
          ? `<div style="margin-top:16px;">
              <div class="banner">
                <b>AI Computer Vision Assessment</b>
                <div style="margin-top:5px;">
                  ${cv.assessments.length} foto berhasil dianalisis menggunakan backend AI.
                </div>
              </div>

              ${photos.map((photo) => renderAssessment(photo)).join("")}


${
  rq.costEstimate
    ? `
      <div class="card" style="margin-top:16px;">
        <div class="card-title">Cost Estimation</div>

        <div class="card-desc">
          Estimasi biaya berdasarkan hasil AI Assessment dan referensi biaya backend.
        </div>

        <div class="banner" style="margin-top:12px;">
          <b>Status: ${rq.costEstimate.status.toUpperCase()}</b>
          <div style="margin-top:5px;">
            ${rq.costEstimate.message}
          </div>
        </div>

        <div class="row-3" style="margin:14px 0;">
          <div>
            <div style="font-size:11px;color:var(--ink-500);">
              Total Assessment
            </div>
            <b>${rq.costEstimate.assessment_summary.total_assessments}</b>
          </div>

          <div>
            <div style="font-size:11px;color:var(--ink-500);">
              Matched Damage
            </div>
            <b>${rq.costEstimate.assessment_summary.matched_damage_groups}</b>
          </div>

          <div>
            <div style="font-size:11px;color:var(--ink-500);">
              Need Validation
            </div>
            <b>${rq.costEstimate.assessment_summary.unresolved_detections}</b>
          </div>
        </div>

        <div style="font-weight:700;margin:16px 0 10px;">
          Damage Cost Details
        </div>

        ${
          rq.costEstimate.damages.length
            ? rq.costEstimate.damages.map((damage, index) => `
                <div style="border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:12px;">
                  <div style="font-weight:700;margin-bottom:5px;">
                    ${index + 1}. ${damage.vehicle_part} – ${damage.damage_type}
                  </div>

                  <div style="font-size:12px;color:var(--ink-500);margin-bottom:10px;">
                    Severity: ${damage.severity} · Quantity: ${damage.quantity}
                  </div>

                  ${
                    damage.available_estimates.length
                      ? damage.available_estimates.map((estimate) => `
                          <div style="background:var(--surface-2);border-radius:8px;padding:10px;margin-top:8px;">
                            <div style="font-weight:700;">
                              ${estimate.repair_action}
                            </div>

                            <div style="font-size:20px;font-weight:700;color:var(--navy-900);margin:6px 0;">
                              ${fmtIDR(estimate.estimated_total_cost)}
                            </div>

                            <div style="font-size:12px;color:var(--ink-500);margin-bottom:10px;">
                              Range: ${fmtIDR(estimate.cost_min)} – ${fmtIDR(estimate.cost_max)}
                            </div>

                            <div class="table-wrap">
                              <table>
                                <tbody>
                                  ${[
                                    ["Spare Part", estimate.breakdown.spare_part_cost],
                                    ["Labor", estimate.breakdown.labor_cost],
                                    ["Painting", estimate.breakdown.painting_cost],
                                    ["Additional", estimate.breakdown.additional_cost]
                                  ].map(([label, value]) => `
                                    <tr>
                                      <td>${label}</td>
                                      <td style="text-align:right;font-family:var(--font-mono);">
                                        ${fmtIDR(value)}
                                      </td>
                                    </tr>
                                  `).join("")}
                                </tbody>
                              </table>
                            </div>

                            <div style="font-size:11px;color:var(--ink-500);margin-top:8px;">
                              ${estimate.reference_data_label} · Reference year: ${estimate.reference_year}
                            </div>
                          </div>
                        `).join("")
                      : `
                          <div class="banner banner-warn">
                            Belum tersedia referensi biaya untuk kerusakan ini.
                          </div>
                        `
                  }

                  ${
                    damage.unavailable_actions.length
                      ? `<div style="font-size:11px;color:var(--ink-500);margin-top:8px;">
                          Action belum tersedia: ${damage.unavailable_actions.join(", ")}
                        </div>`
                      : ""
                  }
                </div>
              `).join("")
            : `
                <div class="banner banner-warn">
                  Belum ada kerusakan yang berhasil dicocokkan dengan referensi biaya.
                </div>
              `
        }

        ${
          rq.costEstimate.unresolved_detections.length
            ? `
              <div style="font-weight:700;margin:16px 0 8px;">
                Detections Requiring Validation
              </div>

              ${rq.costEstimate.unresolved_detections.map((item) => `
                <div class="banner banner-warn" style="margin-bottom:8px;">
                  <b>${item.label}</b>
                  <div style="font-size:12px;margin-top:4px;">
                    Part: ${item.vehicle_part || "Belum teridentifikasi"}
                    · Damage: ${item.damage_type || "-"}
                    · Severity: ${item.severity || "-"}
                  </div>
                  <div style="font-size:12px;margin-top:4px;">
                    ${item.unresolved_reasons.join(" ")}
                  </div>
                </div>
              `).join("")}
            `
            : ""
        }

        <p style="font-size:11px;color:var(--ink-500);margin-top:12px;">
          ${rq.costEstimate.pricing_disclaimer}
        </p>
      </div>
    `
    : `
      <div class="banner banner-warn" style="margin-top:16px;">
        <b>Cost Estimation belum tersedia.</b>
        <div style="margin-top:5px;">
          ${rq.costEstimateError || "Estimasi biaya belum berhasil diperoleh dari backend."}
        </div>
      </div>
    `
}


              <p style="font-size:12px;color:var(--ink-500);margin-top:12px;">
                Hasil prediksi merupakan estimasi awal dan perlu divalidasi oleh mekanik.
              </p>

              <button class="btn btn-primary" id="rqSubmit">
                ${ICONS.check} 4. Submit Request
              </button>
            </div>`
          : ""
      }
    </div>`;
  }

  function after_c_request() {
    const api = window.SAVERA_API;
    const rq = state.rq || (state.rq = {});

    // Muat referensi area dan jenis kerusakan dari backend.
    if (!repairCostReferences && !repairCostReferencesPromise) {
      repairCostReferencesPromise = (async () => {
        try {
          if (!api || typeof api.fetchRepairCostReferences !== "function") {
            throw new Error("Fungsi API referensi kerusakan belum tersedia.");
          }

          const result = await api.fetchRepairCostReferences();

          if (
            !result ||
            !Array.isArray(result.vehicle_parts) ||
            !Array.isArray(result.damage_types)
          ) {
            throw new Error("Format referensi kerusakan dari backend tidak sesuai.");
          }

          repairCostReferences = result;

          if (state.view === "c-request") {
            renderContent();
          }
        } catch (error) {
          console.error("Gagal memuat referensi kerusakan:", error);
          toast(error.message || "Gagal memuat pilihan kerusakan.");
        } finally {
          repairCostReferencesPromise = null;
        }
      })();
    }

    const g = (id) => $(id) && $(id).value;

    const save = () => Object.assign(rq, {
      vid: g("rqV"),
      type: g("rqT"),
      area: g("rqA"),
      dt: g("rqD"),
      note: g("rqC")
    });

    if (!$("rqV")) return;

    // Foto tidak boleh diubah setelah Service Request dibuat.
    $("rqF").onchange = (e) => {
      if (rq.createdServiceRequestId) {
        toast("Foto tidak dapat diubah setelah Service Request dibuat.");
        return;
      }

      save();

      const selectedFiles = [...e.target.files];

      if (selectedFiles.length > 6) {
        toast("Maximum 6 photos per request.");
      }

      const files = selectedFiles.slice(0, 6);

      (rq.photos || []).forEach((photo) => {
        if (photo.previewUrl) {
          URL.revokeObjectURL(photo.previewUrl);
        }
      });

      rq.photos = files.map((file) => ({
        file,
        name: file.name,
        previewUrl: URL.createObjectURL(file),
        photoId: null,
        prediction: null
      }));

      rq.cv = null;
      rq.costEstimate = null;
      rq.costEstimateError = null;
      renderContent();
    };

    // Hapus foto sebelum analisis dimulai.
    document.querySelectorAll("[data-rq-remove]").forEach((button) => {
      button.onclick = () => {
        if (rq.createdServiceRequestId) {
          toast("Foto tidak dapat dihapus setelah Service Request dibuat.");
          return;
        }

        const index = Number(button.dataset.rqRemove);
        const photo = rq.photos[index];

        if (photo?.previewUrl) {
          URL.revokeObjectURL(photo.previewUrl);
        }

        rq.photos.splice(index, 1);
        rq.cv = null;
        rq.costEstimate = null;
        rq.costEstimateError = null;

        renderContent();
      };
    });

    const mk = () => {
      save();

      const v = (state.customerVehicles || []).find(
        (x) => String(x.vehicle_id) === String(rq.vid)
      );

      return v ? { v } : null;
    };

    // =====================================================
    // RUN AI ANALYSIS: CREATE REQUEST -> UPLOAD -> PREDICT
    // =====================================================

    if ($("rqRun")) {
      $("rqRun").onclick = async () => {
        if (rq.runBusy) return;

        const m = mk();

        if (!m) {
          return toast("Select a vehicle first.");
        }

        if (!(rq.photos || []).length) {
          return toast("Upload at least one photo.");
        }

        if (rq.photos.length > 6) {
          return toast("Maximum 6 photos per request.");
        }

        if (
          !api ||
          typeof api.createServiceRequest !== "function" ||
          typeof api.uploadServiceRequestPhoto !== "function" ||
          typeof api.predictServiceRequestPhoto !== "function"
        ) {
          return toast("Fungsi API Service Request atau AI Prediction belum tersedia.");
        }

        rq.runBusy = true;

        try {
          // 1. Buat Service Request satu kali saja.
          if (!rq.createdServiceRequestId) {
            const payload = {
              customer_id: me(),
              vehicle_id: m.v.vehicle_id,
              customer_complaint:
                rq.note || `${rq.dt} on ${rq.area}`,
              service_type: rq.type,
              initial_damage_area: rq.area,
              initial_damage_type: rq.dt,
              initial_severity: null
            };

            const created = await api.createServiceRequest(payload);

            if (!created || !created.service_request_id) {
              throw new Error(
                "Backend tidak mengembalikan Service Request ID."
              );
            }

            rq.createdServiceRequestId = created.service_request_id;
          }

          const requestId = rq.createdServiceRequestId;

          // 2. Upload dan prediksi setiap foto.
          for (let index = 0; index < rq.photos.length; index++) {
            const photo = rq.photos[index];

            // Upload hanya jika foto belum memiliki photo_id.
            if (!photo.photoId) {
              if (!photo.file) {
                throw new Error(
                  `File foto ke-${index + 1} tidak tersedia.`
                );
              }

              toast(`Mengunggah foto ${index + 1}/${rq.photos.length}...`);

              const uploaded = await api.uploadServiceRequestPhoto(
                requestId,
                photo.file
              );

              if (!uploaded?.photo?.photo_id) {
                throw new Error(
                  `Backend tidak mengembalikan photo_id untuk foto ke-${index + 1}.`
                );
              }

              photo.photoId = uploaded.photo.photo_id;
            }

            // Prediksi hanya jika foto belum memiliki hasil.
            if (!photo.prediction) {
              toast(`Menjalankan AI Analysis foto ${index + 1}/${rq.photos.length}...`);

              const result = await api.predictServiceRequestPhoto(
                requestId,
                photo.photoId
              );

              if (!result?.success || !result?.prediction) {
                throw new Error(
                  `Prediksi foto ke-${index + 1} gagal menghasilkan hasil AI.`
                );
              }

              photo.prediction = result.prediction;
              photo.assessmentId = result.assessment_id;
            }
          }

          // 3. Tandai selesai jika seluruh foto berhasil dianalisis.
          const allCompleted = rq.photos.every(
            (photo) => photo.photoId && photo.prediction
          );

          if (!allCompleted) {
            throw new Error("Belum semua foto berhasil dianalisis.");
          }


          rq.cv = {
            assessments: rq.photos
          };


          // 4. Ambil estimasi biaya dari backend setelah semua prediksi selesai.
          rq.costEstimate = null;
          rq.costEstimateError = null;

          try {
            if (typeof api.fetchServiceRequestCostEstimate !== "function") {
              throw new Error("Fungsi API Cost Estimation belum tersedia.");
            }

            toast("Menghitung estimasi biaya perbaikan...");

            const estimate = await api.fetchServiceRequestCostEstimate(requestId);

            if (!estimate || estimate.success !== true) {
              throw new Error("Backend gagal menghasilkan estimasi biaya.");
            }

            rq.costEstimate = estimate;

          } catch (costError) {
            console.error("Cost Estimation error:", costError);
            rq.costEstimateError = costError.message;
          }

          toast(
            rq.costEstimate
              ? "AI Analysis dan Cost Estimation berhasil diselesaikan."
              : "AI Analysis selesai. Estimasi biaya belum tersedia."
          );


        } catch (error) {
          console.error("AI Analysis error:", error);

          toast(
            rq.createdServiceRequestId
              ? `Request ${rq.createdServiceRequestId} sudah dibuat. Proses AI belum selesai: ${error.message}. Tekan Run AI Analysis lagi untuk melanjutkan.`
              : `Gagal membuat Service Request: ${error.message}`
          );

        } finally {
          rq.runBusy = false;
          renderContent();
        }
      };
    }

    // =====================================================
    // SUBMIT REQUEST: REFRESH DATA AND OPEN REQUEST STATUS
    // =====================================================

    if ($("rqSubmit")) {
      $("rqSubmit").onclick = async () => {
        if (rq.submitBusy) return;

        if (
          !rq.createdServiceRequestId ||
          !rq.photos?.length ||
          !rq.photos.every((photo) => photo.photoId && photo.prediction)
        ) {
          return toast("Selesaikan AI Analysis seluruh foto terlebih dahulu.");
        }

        if (!api || typeof api.fetchServiceRequests !== "function") {
          return toast("Fungsi fetchServiceRequests belum tersedia.");
        }

        rq.submitBusy = true;

        const button = $("rqSubmit");
        if (button) button.disabled = true;

        try {
          state.customerServiceRequests =
            await api.fetchServiceRequests();

          const completedId = rq.createdServiceRequestId;

          // Lepaskan preview URL setelah proses selesai.
          (rq.photos || []).forEach((photo) => {
            if (photo.previewUrl) {
              URL.revokeObjectURL(photo.previewUrl);
            }
          });

          state.rq = {
            done: completedId
          };

          renderContent();

          toast("Service Request berhasil dikirim.");

        } catch (error) {
          console.error("Submit Service Request error:", error);

          toast(
            `AI Analysis sudah selesai, tetapi gagal memuat data Service Request: ${error.message}`
          );

        } finally {
          if (state.rq === rq) {
            rq.submitBusy = false;

            if ($("rqSubmit")) {
              $("rqSubmit").disabled = false;
            }
          }
        }
      };
    }
  }



  function c_status() {
    return lv("cs", { title: "Repair Status", desc: "Live progress of your active requests (Request → Repair Order → Queue)", fk: "status", fl: "statuses", sk: "date", sd: "desc",
      cols: [{ k: "id", l: "Request", m: 1 }, { k: "vehicle", l: "Vehicle" }, { k: "part", l: "Part / Damage" }, { k: "status", l: "Status", f: (r) => bs(r.status) }, { k: "queue", l: "Queue #" }, { k: "days", l: "Repair days" }, { k: "wait", l: "Waiting days" }, { k: "sched", l: "Scheduled" }],
      rows: () => mySR().filter(active).map((s) => { const r = roOf(s.service_request_id), q = r && qOf(r.repair_order_id); return { id: s.service_request_id, date: s.request_date, vehicle: `${s.brand} ${s.model} · ${s.plate_number}`, part: `${s.initial_damage_area} – ${s.initial_damage_type}`, status: s.request_status, queue: q ? q.queue_number : "–", days: r ? r.estimated_repair_days : "–", wait: q ? q.estimated_waiting_days : "–", sched: q ? q.scheduled_date : "–" }; }) });
  }
  function c_history() {
    return lv("ch", { title: "Service History", desc: "Completed and cancelled services", fk: "status", fl: "statuses", sk: "date", sd: "desc",
      cols: [{ k: "id", l: "Request", m: 1 }, { k: "date", l: "Date" }, { k: "vehicle", l: "Vehicle" }, { k: "svc", l: "Service" }, { k: "action", l: "Action" }, { k: "cost", l: "Cost", m: 1, f: (r) => (r.cost ? fmtIDR(r.cost) : "–") }, { k: "status", l: "Status", f: (r) => bs(r.status) }],
      rows: () => mySR().filter((s) => !active(s)).map((s) => { const r = roOf(s.service_request_id); return { id: s.service_request_id, date: s.request_date, vehicle: `${s.brand} ${s.model} · ${s.plate_number}`, svc: s.service_type, action: r ? r.repair_action : "–", cost: r ? r.estimated_repair_cost : 0, status: s.request_status }; }) });
  }
  function c_profile() {
    const c = CUST[me()] || {};
    return `<div class="card"><div class="card-title">Profile</div><div class="row-2" style="margin-top:14px;">${[["Name", c.customer_name], ["Customer ID", c.customer_id], ["Email", c.email], ["Phone", "+" + c.phone], ["City", c.city], ["Address", c.address], ["Type", c.customer_type], ["Registered", c.registration_date]].map(([l, v]) => `<div class="field"><label>${l}</label><input class="input" value="${v || ""}" readonly></div>`).join("")}</div><button class="btn btn-danger btn-sm" data-nav="logout">${ICONS.logout} Logout</button></div>`;
  }

  /* ================= WORKSHOP PAGES ================= */
  function w_dashboard() {
    const q = W.q.filter((x) => !["Completed", "Cancelled"].includes(x.queue_status)), crit = W.inv.filter((i) => stStatus(i) !== "Healthy").length;
    chart("dSR", "doughnut", ...Object.entries(cnt(W.sr, (s) => s.request_status)).reduce((a, [k, v]) => (a[0].push(k), a[1].push(v), a), [[], []]), "Requests");
    chart("dQ", "bar", ["High", "Medium", "Low"], ["High", "Medium", "Low"].map((p) => q.filter((x) => x.priority === p).length), "Active queue");
    return grid(200, sc("Service Requests", W.sr.length, "report", `${W.sr.filter((s) => s.request_status === "Submitted").length} awaiting assessment`) + sc("Active Queue", q.length, "clock") + sc("Repair Orders", W.ro.length, "wrench") + sc("Low / Critical Stock", crit, "box") + sc("Open POs", W.po.filter((p) => OPEN_PO.includes(p.status)).length, "truck")) +
      grid(320, cbox("dSR", "Service requests by status") + cbox("dQ", "Active queue by priority"));
  }
  function w_requests() {
    return lv("wr", { title: "Service Requests", desc: "Incoming requests from customers", fk: "status", fl: "statuses", sk: "date", sd: "desc",
      cols: [{ k: "id", l: "Request", m: 1 }, { k: "date", l: "Date" }, { k: "customer", l: "Customer" }, { k: "vehicle", l: "Vehicle" }, { k: "area", l: "Area" }, { k: "dmg", l: "Damage" }, { k: "sev", l: "Severity", f: (r) => bsev(r.sev) }, { k: "photos", l: "Photos" }, { k: "status", l: "Status", f: (r) => bs(r.status) }],
      rows: () => W.sr.map((s) => ({ id: s.service_request_id, date: s.request_date, customer: s.customer_name || (CUST[s.customer_id] || {}).customer_name || s.customer_id, vehicle: `${s.brand} ${s.model} · ${s.plate_number}`, area: s.initial_damage_area, dmg: s.initial_damage_type, sev: s.initial_severity, photos: s.photo_count, status: s.request_status })),
      act: (r) => btn("assess", r.id, "Assess", ["Submitted", "Under Assessment", "Approved"].includes(r.status) && !roOf(r.id) ? "btn-primary" : "btn-ghost") });
  }

  ACT.assess = async (id) => {
    const s = W.sr.find(
      (x) => x.service_request_id === id
    );

    if (!s) {
      return toast("Service Request tidak ditemukan.");
    }

    const api = window.SAVERA_API;

    const cv = cvAnalyze(s);
    const initialSeverity = cv.severity || "Moderate";

    if (s.request_status === "Submitted") {
      s.request_status = "Under Assessment";
    }

    state.aid = id;
    state.av = {
      action: cv.action || "Repair",
      sev: initialSeverity,
      costEstimate: null,
      costLoading: true,
      costError: null,
    };

    state.view = "w-assessment";
    renderShell();

    try {
      if (
        !api ||
        typeof api.fetchServiceRequestCostEstimate !== "function"
      ) {
        throw new Error(
          "Fungsi API Cost Estimation belum tersedia."
        );
      }

      const estimate =
        await api.fetchServiceRequestCostEstimate(
          id,
          initialSeverity
        );

      if (estimate.success !== true) {
        throw new Error(
          "Backend gagal mengambil estimasi biaya."
        );
      }

      if (state.aid !== id || state.view !== "w-assessment") {
        return;
      }

      state.av.costEstimate = estimate;

    } catch (error) {
      console.error("Workshop Cost Estimation:", error);

      if (state.aid !== id || state.view !== "w-assessment") {
        return;
      }

      state.av.costError = error.message;

    } finally {
      if (state.aid === id && state.view === "w-assessment") {
        state.av.costLoading = false;
        renderContent();
      }
    }
  };


  function w_assessment() {
    const s = W.sr.find(
      (x) => x.service_request_id === state.aid
    );

    if (!s) {
      return lv("wa", {
        title: "Assessment",
        desc: "Select a request to assess (Submitted / Under Assessment / Approved without repair order)",
        fk: "status",
        fl: "statuses",
        cols: [
          { k: "id", l: "Request", m: 1 },
          { k: "vehicle", l: "Vehicle" },
          { k: "area", l: "Area" },
          { k: "status", l: "Status", f: (r) => bs(r.status) }
        ],
        rows: () =>
          W.sr
            .filter(
              (x) =>
                ["Submitted", "Under Assessment", "Approved"].includes(
                  x.request_status
                ) && !roOf(x.service_request_id)
            )
            .map((x) => ({
              id: x.service_request_id,
              vehicle: `${x.brand} ${x.model} · ${x.plate_number}`,
              area: x.initial_damage_area,
              status: x.request_status
            })),
        act: (r) => btn("assess", r.id, "Open", "btn-primary")
      });
    }

    const ro = roOf(s.service_request_id);
    const cv = cvAnalyze(s);

    const av = state.av || (state.av = {
      action: cv.action || "Repair",
      sev: cv.severity || "Moderate",
      costEstimate: null,
      costLoading: false,
      costError: null
    });

    const estimate = av.costEstimate;

    const damages = Array.isArray(estimate?.damages)
      ? estimate.damages
      : [];

    const matchedDamages = damages.filter(
      (d) => d.status === "matched"
    );

    const unresolved = Array.isArray(estimate?.unresolved_detections)
      ? estimate.unresolved_detections
      : [];

    const selectedEstimates = matchedDamages.map((damage) => ({
      damage,
      estimate: (damage.available_estimates || []).find(
        (item) => item.repair_action === av.action
      )
    }));

    const availableTotals = selectedEstimates
      .filter((item) => item.estimate)
      .map((item) => item.estimate);

    const total = availableTotals.reduce(
      (sum, item) =>
        sum + Number(item.estimated_total_cost || 0),
      0
    );

    const totalSpare = availableTotals.reduce(
      (sum, item) =>
        sum + Number(item.breakdown?.spare_part_cost || 0),
      0
    );

    const totalLabor = availableTotals.reduce(
      (sum, item) =>
        sum + Number(item.breakdown?.labor_cost || 0),
      0
    );

    const totalPainting = availableTotals.reduce(
      (sum, item) =>
        sum + Number(item.breakdown?.painting_cost || 0),
      0
    );

    const totalAdditional = availableTotals.reduce(
      (sum, item) =>
        sum + Number(item.breakdown?.additional_cost || 0),
      0
    );

    const costContent = av.costLoading
      ? `<div class="banner" style="margin-top:12px;">
          <div>Calculating cost estimation from backend...</div>
        </div>`

      : av.costError
        ? `<div class="banner banner-warn" style="margin-top:12px;">
            <div><b>Cost estimation unavailable.</b><br>
            ${av.costError}</div>
          </div>`

        : !estimate
          ? `<div class="banner" style="margin-top:12px;">
              <div>Cost estimation has not been loaded.</div>
            </div>`

          : `
            <div class="banner" style="margin-top:12px;">
              <div>
                <b>Backend Cost Estimation:</b>
                ${estimate.message || estimate.status || "Completed"}
                <br>
                Matched damages: ${matchedDamages.length}
                · Need validation: ${unresolved.length}
              </div>
            </div>

            ${
              matchedDamages.length
                ? `
                  <div style="margin-top:14px;">
                    <b style="font-size:13px;">Damage Cost Details</b>
                    ${selectedEstimates.map(({ damage, estimate: item }) => `
                      <div class="table-wrap" style="margin-top:10px;">
                        <table>
                          <tbody>
                            <tr>
                              <td colspan="2">
                                <b>${damage.vehicle_part || "Unknown part"} – ${damage.damage_type || "Unknown damage"}</b>
                                <div style="font-size:11px;color:var(--ink-500);">
                                  Severity: ${damage.severity || "-"}
                                  · Quantity: ${damage.quantity || 1}
                                </div>
                              </td>
                            </tr>
                            ${
                              item
                                ? `
                                  <tr>
                                    <td>Estimated cost</td>
                                    <td style="text-align:right;font-family:var(--font-mono);">
                                      ${fmtIDR(item.estimated_total_cost)}
                                    </td>
                                  </tr>
                                  <tr>
                                    <td>Reference range</td>
                                    <td style="text-align:right;font-family:var(--font-mono);">
                                      ${fmtIDR(item.cost_min)} – ${fmtIDR(item.cost_max)}
                                    </td>
                                  </tr>
                                  <tr>
                                    <td>Reference data</td>
                                    <td style="text-align:right;">
                                      ${item.reference_data_label || "-"}
                                      ${item.reference_year ? ` · ${item.reference_year}` : ""}
                                    </td>
                                  </tr>
                                `
                                : `
                                  <tr>
                                    <td colspan="2">
                                      No reference price available for ${av.action}.
                                    </td>
                                  </tr>
                                `
                            }
                          </tbody>
                        </table>
                      </div>
                    `).join("")}
                  </div>

                  <div class="table-wrap" style="margin-top:14px;">
                    <table>
                      <tbody>
                        <tr><td>Spare part</td><td style="text-align:right;font-family:var(--font-mono);">${fmtIDR(totalSpare)}</td></tr>
                        <tr><td>Labor</td><td style="text-align:right;font-family:var(--font-mono);">${fmtIDR(totalLabor)}</td></tr>
                        <tr><td>Painting</td><td style="text-align:right;font-family:var(--font-mono);">${fmtIDR(totalPainting)}</td></tr>
                        <tr><td>Additional</td><td style="text-align:right;font-family:var(--font-mono);">${fmtIDR(totalAdditional)}</td></tr>
                        <tr>
                          <td><b>Estimated total (${av.action})</b></td>
                          <td style="text-align:right;font-family:var(--font-mono);">
                            <b>${fmtIDR(total)}</b>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                `
                : `<div class="banner banner-warn" style="margin-top:12px;">
                    <div>No damage could be matched with the repair cost reference data.</div>
                  </div>`
            }

            ${
              unresolved.length
                ? `
                  <div style="margin-top:14px;">
                    <b style="font-size:13px;">Detections Requiring Validation (${unresolved.length})</b>
                    ${unresolved.map((item) => `
                      <div class="banner banner-warn" style="margin-top:8px;">
                        <div>
                          <b>${item.damage_type || item.label || "Unknown detection"}</b>
                          ${item.vehicle_part ? ` · ${item.vehicle_part}` : ""}
                          <br>
                          <span style="font-size:12px;">
                            ${item.reason || item.message || "Reference data unavailable"}
                          </span>
                        </div>
                      </div>
                    `).join("")}
                  </div>
                `
                : ""
            }

            ${
              estimate.pricing_disclaimer
                ? `<div style="font-size:11px;color:var(--ink-500);margin-top:12px;">
                    ${estimate.pricing_disclaimer}
                  </div>`
                : ""
            }
          `;

    return `
      <div class="card">
        <div class="card-title" style="display:flex;justify-content:space-between;">
          <span>Assessment ${s.service_request_id}</span>
          ${bs(s.request_status)}
        </div>

        <div class="row-3" style="margin:14px 0;">
          ${[
            ["Vehicle", `${s.brand} ${s.model} ${s.year}`],
            ["Plate", s.plate_number],
            ["Customer", (CUST[s.customer_id] || {}).customer_name],
            ["Complaint", s.customer_complaint],
            ["Service type", s.service_type],
            ["Uploaded photos", s.photo_count + " photos"]
          ].map(([label, value]) => `
            <div>
              <div style="font-size:11px;color:var(--ink-500);">${label}</div>
              <div style="font-weight:600;color:var(--navy-900);">${value || "-"}</div>
            </div>
          `).join("")}
        </div>

        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:16px;">
          ${
            s.photos && s.photos.length
              ? s.photos.map((photo, index) => `
                  <img class="sv-wsphoto" src="${photo}" alt="Foto customer ${index + 1}">
                `).join("")
              : Array.from({ length: s.photo_count }, (_, index) => `
                  <div style="width:64px;height:48px;border-radius:8px;background:linear-gradient(135deg,#0B2545,#13A8C4);opacity:.85;color:#fff;font-size:10px;display:flex;align-items:center;justify-content:center;">
                    IMG ${index + 1}
                  </div>
                `).join("")
          }
        </div>

        <div class="banner">
          <div>
            <b>Computer Vision detection:</b>
            ${cv.type} on ${cv.part}
            · ${bsev(cv.severity)}
            · ${cv.pct}% damage
            · confidence ${(cv.conf * 100).toFixed(0)}%
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-title">Workshop Verification & Cost Estimation</div>

        ${
          ro
            ? `<div class="banner" style="margin-top:12px;">
                <div>
                  Repair order <b>${ro.repair_order_id}</b> already exists
                  (${ro.repair_action}, ${fmtIDR(ro.estimated_repair_cost)}).
                </div>
              </div>`
            : `
              <div class="row-2" style="margin-top:14px;">
                <div class="field">
                  <label>Verified severity</label>
                  <select class="select" id="avS">
                    ${["Minor", "Moderate", "Severe"].map((value) => `
                      <option ${av.sev === value ? "selected" : ""}>${value}</option>
                    `).join("")}
                  </select>
                </div>

                <div class="field">
                  <label>Action</label>
                  <select class="select" id="avA">
                    ${["Repair", "Replace", "Repaint"].map((value) => `
                      <option ${av.action === value ? "selected" : ""}>${value}</option>
                    `).join("")}
                  </select>
                </div>
              </div>

              ${costContent}

              <div style="display:flex;gap:8px;margin-top:16px;">
                <button class="btn btn-primary" id="avOk">
                  ${ICONS.check} Verify & Create Repair Order
                </button>
                <button class="btn btn-danger" id="avNo">Reject</button>
              </div>
            `
        }

        <div style="margin-top:14px;">
          <button class="btn btn-ghost btn-sm" data-nav="w-requests">
            Back to Service Requests
          </button>
        </div>
      </div>
    `;
  }
  function after_w_assessment() {
    const s = W.sr.find((x) => x.service_request_id === state.aid); if (!s || !$("avOk")) return;

  $("avS").onchange = async () => {
    const requestId = s.service_request_id;
    const selectedSeverity = $("avS").value;
    const api = window.SAVERA_API;

    state.av.sev = selectedSeverity;
    state.av.costEstimate = null;
    state.av.costLoading = true;
    state.av.costError = null;

    renderContent();

    try {
      if (
        !api ||
        typeof api.fetchServiceRequestCostEstimate !== "function"
      ) {
        throw new Error(
          "Fungsi API Cost Estimation belum tersedia."
        );
      }

      const estimate =
        await api.fetchServiceRequestCostEstimate(
          requestId,
          selectedSeverity
        );

      if (estimate.success !== true) {
        throw new Error(
          estimate.message || "Backend gagal menghitung estimasi biaya."
        );
      }

      if (
        state.aid !== requestId ||
        state.view !== "w-assessment" ||
        state.av.sev !== selectedSeverity
      ) {
        return;
      }

      state.av.costEstimate = estimate;

    } catch (error) {
      console.error("Workshop Cost Estimation:", error);

      if (
        state.aid !== requestId ||
        state.view !== "w-assessment" ||
        state.av.sev !== selectedSeverity
      ) {
        return;
      }

      state.av.costError = error.message;

    } finally {
      if (
        state.aid === requestId &&
        state.view === "w-assessment" &&
        state.av.sev === selectedSeverity
      ) {
        state.av.costLoading = false;
        renderContent();
      }
    }
  };

    $("avA").onchange = () => { state.av.action = $("avA").value; renderContent(); };
    $("avNo").onclick = () => { s.request_status = "Cancelled"; state.aid = null; toast("Request rejected."); renderContent(); };
    $("avOk").onclick = () => {
      const av = state.av, cv = cvAnalyze(s), rc = costFor(s.initial_damage_area, s.initial_damage_type, av.sev, s.brand), part = av.action === "Replace" ? partFor(s, s.initial_damage_area) : null;
      const total = (av.action === "Replace" ? rc.spare_part_cost : 0) + rc.labor_cost + (av.action === "Repair" ? 0 : rc.painting_cost) + rc.additional_cost, it = part && invOf(part.part_id), ok = !part || (it && it.current_stock >= 1);
      const roId = "RO" + String(W.ro.length + 1).padStart(4, "0"), days = Math.max(1, Math.round(rc.damage_percentage / 12)), prio = av.sev === "Severe" ? "High" : av.sev === "Moderate" ? "Medium" : "Low";
      W.ro.push({ repair_order_id: roId, service_request_id: s.service_request_id, vehicle_id: s.vehicle_id, brand: s.brand, model: s.model, year: s.year, vehicle_part: s.initial_damage_area, part_id: part ? part.part_id : "NOT_REQUIRED", part_name: part ? part.part_name : "NOT_REQUIRED", damage_type: s.initial_damage_type, severity: av.sev, damage_percentage: cv.pct, repair_action: av.action, quantity_required: part ? 1 : 0, estimated_repair_cost: total, estimated_repair_days: days, priority: prio, status: ok ? "Scheduled" : "Waiting", created_date: today(), scheduled_date: today(), completed_date: "" });
      const ahead = W.q.filter((x) => !["Completed", "Cancelled"].includes(x.queue_status));
      W.q.push({ queue_id: "QUE" + String(W.q.length + 1).padStart(4, "0"), repair_order_id: roId, service_request_id: s.service_request_id, vehicle_id: s.vehicle_id, plate_number: s.plate_number, brand: s.brand, model: s.model, vehicle_part: s.initial_damage_area, damage_type: s.initial_damage_type, severity: av.sev, repair_action: av.action, priority: prio, queue_number: Math.max(...W.q.map((x) => x.queue_number)) + 1, estimated_repair_days: days, estimated_waiting_days: ahead.reduce((a, x) => a + x.estimated_repair_days, 0), scheduled_date: today(), actual_start_date: "", actual_completion_date: "", queue_status: ok ? "Scheduled" : "Waiting", technician_status: "Not started" });
      s.request_status = "Approved"; s.workshop_notes = `Verified: ${av.action} (${av.sev})`; state.aid = null; toast(`${roId} created${ok ? "" : " — waiting for part, see PPIC/Procurement"}`); state.view = "w-queue"; renderShell();
    };
  }
  function w_queue() {
    return lv("wq", { title: "Repair Queue", desc: "Ordered by queue number · Start / Complete update the repair order and stock", fk: "status", fl: "statuses", sk: "no", sd: "desc",
      cols: [{ k: "no", l: "Queue #" }, { k: "vehicle", l: "Vehicle" }, { k: "part", l: "Part" }, { k: "sev", l: "Severity", f: (r) => bsev(r.sev) }, { k: "prio", l: "Priority", f: (r) => badgePriority(r.prio) }, { k: "wait", l: "Waiting days" }, { k: "days", l: "Repair days" }, { k: "status", l: "Status", f: (r) => bs(r.status) }],
      rows: () => W.q.map((q) => ({ id: q.queue_id, no: q.queue_number, vehicle: `${q.brand} ${q.model} · ${q.plate_number}`, part: `${q.vehicle_part} (${q.repair_action})`, sev: q.severity, prio: q.priority, wait: q.estimated_waiting_days, days: q.estimated_repair_days, status: q.queue_status })),
      act: (r) => (r.status === "Completed" || r.status === "Cancelled" ? "" : r.status === "In Progress" ? btn("qdone", r.id, "Complete", "btn-primary") : btn("qstart", r.id, "Start")) });
  }

  ACT.qstart = async (id) => {
    const api = window.SAVERA_API;

    try {
      if (!api || typeof api.startRepairQueue !== "function") {
        throw new Error("Fungsi API Start Repair Queue belum tersedia.");
      }

      await api.startRepairQueue(id);

      // Ambil ulang status Repair Queue dari backend.
      await window.SAVERA_V2.refreshRepairQueueData();

      // Backend sudah menangani pengurangan stok dan transaksi.
      // Sinkronkan tampilan Inventory dari database.
      try {
        await window.SAVERA_V2.refreshInventoryData();
      } catch (inventoryError) {
        console.error(
          "Repair berhasil dimulai, tetapi Inventory gagal diperbarui:",
          inventoryError
        );

        toast("Repair dimulai, tetapi data Inventory gagal diperbarui.");
        renderContent();
        return;
      }

      toast("Repair started · stock updated");
      renderContent();

    } catch (e) {
      console.error("Gagal memulai repair:", e);
      toast(e.message || "Gagal memulai repair.");
    }
  };


  ACT.qdone = async (id) => {
    const api = window.SAVERA_API;

    try {
      if (!api || typeof api.completeRepairQueue !== "function") {
        throw new Error("Fungsi API Complete Repair Queue belum tersedia.");
      }

      await api.completeRepairQueue(id);

      // Ambil ulang status terbaru dari backend.
      await window.SAVERA_V2.refreshRepairQueueData();

      toast("Repair completed");
      renderContent();

    } catch (e) {
      console.error("Gagal menyelesaikan repair:", e);
      toast(e.message || "Gagal menyelesaikan repair.");
    }
  };
  function w_orders() {
    return lv("wo", { title: "Repair Orders", desc: "Created from verified assessments", fk: "status", fl: "statuses", sk: "id", sd: "desc",
      cols: [{ k: "id", l: "Order", m: 1 }, { k: "sr", l: "Request", m: 1 }, { k: "vehicle", l: "Vehicle" }, { k: "part", l: "Part" }, { k: "action", l: "Action" }, { k: "sev", l: "Severity", f: (r) => bsev(r.sev) }, { k: "pct", l: "Damage %" }, { k: "cost", l: "Est. cost", m: 1, f: (r) => fmtIDR(r.cost) }, { k: "prio", l: "Priority", f: (r) => badgePriority(r.prio) }, { k: "status", l: "Status", f: (r) => bs(r.status) }],
      rows: () => W.ro.map((r) => ({ id: r.repair_order_id, sr: r.service_request_id, vehicle: `${r.brand} ${r.model}`, part: r.vehicle_part + (r.part_id !== "NOT_REQUIRED" ? ` · ${r.part_id}` : ""), action: r.repair_action, sev: r.severity, pct: r.damage_percentage + "%", cost: r.estimated_repair_cost, prio: r.priority, status: r.status })) });
  }
  function w_inventory() {
    const rows = () => W.inv.map((i) => ({ id: i.part_id, part: i.part_name, veh: `${i.brand} ${i.model}`, stock: i.current_stock, rop: i.reorder_point, ss: i.safety_stock, loc: i.location, status: stStatus(i), upd: i.last_updated }));
    return lv("wi", { title: "Inventory", desc: "Current stock, reorder point and safety stock", fk: "status", fl: "stock status", sk: "part", head: `<button class="btn btn-primary btn-sm" data-act="sin" data-id="">${ICONS.plus} Stock In</button><button class="btn btn-danger btn-sm" data-act="sout" data-id="">${ICONS.minus} Stock Out</button>`,
      cols: [{ k: "part", l: "Part", f: (r) => `<b style="color:var(--navy-900);">${r.part}</b><div style="font-size:11px;color:var(--ink-500);">${r.id} · ${r.veh}</div>` }, { k: "stock", l: "Current", m: 1 }, { k: "rop", l: "Reorder pt", m: 1 }, { k: "ss", l: "Safety", m: 1 }, { k: "loc", l: "Location" }, { k: "status", l: "Status", f: (r) => badgeStockStatus(r.status) }], rows,
      act: (r) => btn("sin", r.id, "+ In") + " " + btn("sout", r.id, "- Out") }) +
      lv("wt", { title: "Transaction History", fk: "type", fl: "types", sk: "date", sd: "desc",
        cols: [{ k: "id", l: "ID", m: 1 }, { k: "date", l: "Date" }, { k: "part", l: "Part" }, { k: "type", l: "Type", f: (r) => badgeTxType(r.type) }, { k: "qty", l: "Qty", m: 1 }, { k: "ref", l: "Reference" }, { k: "cost", l: "Total", m: 1, f: (r) => fmtIDR(r.cost) }],
        rows: () => W.tx.map((t) => ({ id: t.transaction_id, date: t.transaction_date, part: t.part_name, type: t.transaction_type, qty: t.quantity, ref: `${t.reference_type} ${t.reference_id}`, cost: t.total_cost })) });
  }
  ACT.sin = (id) => { state.modal = { type: "wm", dir: "IN", pid: id }; renderContent(); };
  ACT.sout = (id) => { state.modal = { type: "wm", dir: "OUT", pid: id }; renderContent(); };
  function modalHTML() {
    const m = state.modal; if (!m || m.type !== "wm") return "";
    return `<div class="modal-backdrop" id="modalBackdrop"><div class="modal-box"><div class="modal-head"><div class="modal-title">Stock ${m.dir === "IN" ? "In" : "Out"}</div><button class="modal-x" id="modalClose">${ICONS.x}</button></div><div class="modal-body">
    <div class="field"><label>Part</label><select class="select" id="mP">${W.inv.map((i) => `<option value="${i.part_id}" ${i.part_id === m.pid ? "selected" : ""}>${i.part_name} · ${i.brand} ${i.model} (stock ${i.current_stock})</option>`).join("")}</select></div>
    <div class="field"><label>Quantity</label><input class="input" type="number" min="1" value="1" id="mQ"></div><div class="field"><label>Notes</label><input class="input" id="mN"></div></div>
    <div class="modal-foot"><button class="btn btn-ghost" id="modalCancel">Cancel</button><button class="btn btn-primary" id="mOk">Save</button></div></div></div>`;
  }
  function wireModal() {
    const m = state.modal;
    if (!m || m.type !== "wm") return;

    const cl = () => {
      state.modal = null;
      renderContent();
    };

    $("modalBackdrop").onclick = (e) =>
      e.target.id === "modalBackdrop" && cl();

    $("modalClose").onclick = cl;
    $("modalCancel").onclick = cl;


    $("mOk").onclick = async () => {
      const pid = $("mP").value;
      const q = parseInt($("mQ").value, 10);

      if (!(q > 0)) {
        return toast("Quantity must be > 0");
      }

      const saveButton = $("mOk");
      saveButton.disabled = true;
      saveButton.textContent = "Saving...";

      const v2 = window.SAVERA_V2;
      const api = window.SAVERA_API;

      let result;

      // Tahap 1: Simpan transaksi ke backend.
      try {
        if (!api || !v2) {
          throw new Error("SAVERA API belum tersedia.");
        }

        const inventory = v2.W.inv.find(
          (item) => item.part_id === pid
        );

        if (!inventory) {
          throw new Error("Data Inventory tidak ditemukan.");
        }

        result = await api.createInventoryTransaction({
          part_id: pid,
          transaction_type: m.dir === "IN" ? "STOCK_IN" : "STOCK_OUT",
          quantity: q,
          reference_type: "MANUAL",
          reference_id: "MANUAL",
          unit_cost: inventory.unit_cost ?? 0,
          notes: $("mN").value || "Manual entry",
        });

      } catch (error) {
        console.error("Inventory transaction error:", error);
        toast(error.message || "Transaksi Inventory gagal disimpan.");

        const currentButton = $("mOk");
        if (currentButton) {
          currentButton.disabled = false;
          currentButton.textContent = "Save";
        }

        return;
      }

      // Backend sudah mengonfirmasi transaksi berhasil.
      state.modal = null;

      toast(
        result.message ||
        "Stock " + (m.dir === "IN" ? "in" : "out") + " saved"
      );

      // Tahap 2: Refresh Inventory.
      let refreshWarning = false;

      try {
        await v2.refreshInventoryData();
      } catch (error) {
        console.error("Inventory refresh error:", error);
        refreshWarning = true;
      }

      // Tahap 3: Refresh rekomendasi PPIC.
      try {
        if (typeof window.refreshPPICRecommendations === "function") {
          await window.refreshPPICRecommendations();
        }

        if (window.SAVERA_PPIC_ERROR) {
          refreshWarning = true;
        }
      } catch (error) {
        console.error("PPIC refresh error:", error);
        refreshWarning = true;
      }

      renderContent();

      if (refreshWarning) {
        toast(
          "Transaksi berhasil disimpan, tetapi sebagian data gagal diperbarui. Silakan muat ulang halaman."
        );
      }
    };

  }
  const ppicRows = () => W.inv.map((i) => { const rec = D.ppic_recommendations.find((r) => r.part_id === i.part_id) || {}, fc = rec.forecast_demand || 0, p = pend(i.part_id), need = Math.max(0, fc + i.safety_stock - i.current_stock - p), st = need > 0 ? "Recommended To Order" : "Stock Sufficient";
    return { id: i.part_id, part: i.part_name, veh: `${i.brand} ${i.model}`, stock: i.current_stock, fc, pend: p, rec: need, prio: need > 0 ? (i.current_stock <= i.safety_stock ? "High" : "Medium") : "Low", status: st }; });
  function w_ppic() {
    const r = window.SAVERA_PPIC_DATA || ppicRows(); chart("pF", "bar", r.slice(0, 12).map((x) => x.id), [{ label: "Current stock", data: r.slice(0, 12).map((x) => x.stock) }, { label: "Forecast demand", data: r.slice(0, 12).map((x) => x.fc) }], "", 1);
    return grid(200, sc("Parts tracked", r.length, "box") + sc("Recommended to order", r.filter((x) => x.rec > 0).length, "warn") + sc("Pending PO qty", r.reduce((a, x) => a + x.pend, 0), "truck")) +
      lv("wp", { title: "PPIC — Planning & Recommendation", desc: "Recommended = forecast demand + safety stock − current stock − pending PO (live from inventory & procurement)", fk: "status", fl: "recommendations", sk: "rec", sd: "desc",
        cols: [{ k: "part", l: "Part", f: (x) => `<b style="color:var(--navy-900);">${x.part}</b><div style="font-size:11px;color:var(--ink-500);">${x.id} · ${x.veh}</div>` }, { k: "stock", l: "Stock", m: 1 }, { k: "fc", l: "Forecast", m: 1 }, { k: "pend", l: "Pending PO", m: 1 }, { k: "rec", l: "Recommended", m: 1 }, { k: "prio", l: "Priority", f: (x) => badgePriority(x.prio) }, { k: "status", l: "Status", f: (x) => `<span class="badge badge-${x.rec ? "pending" : "ok"}">${x.status}</span>` }],
        rows: () => window.SAVERA_PPIC_DATA || ppicRows(), act: (x) => (!window.SAVERA_PPIC_DATA && x.rec ? btn("mkpo", x.id, "Create PO", "btn-primary") : "") }) + cbox("pF", "Current stock vs forecast demand (first 12 parts)");
  }
  ACT.mkpo = (pid) => { const r = ppicRows().find((x) => x.id === pid), h = W.po.find((p) => p.part_id === pid), sup = (h && SUP[h.supplier_id]) || D.suppliers.filter((s) => s.status === "Active").sort((a, b) => a.lead_time_days - b.lead_time_days)[0], p = PART[pid] || {}, uc = (h && h.unit_cost) || p.standard_price || 0;
    W.po.push({ po_id: "PO" + String(W.po.length + 1).padStart(4, "0"), po_date: today(), supplier_id: sup.supplier_id, part_id: pid, part_name: p.part_name, brand: p.brand, model: p.model, vehicle_part: p.vehicle_part, quantity: r.rec, unit: p.unit || "pcs", unit_cost: uc, total_cost: uc * r.rec, expected_date: new Date(Date.now() + sup.lead_time_days * 864e5).toISOString().slice(0, 10), status: "Draft", received_date: "", reference_repair_order: "PPIC_RECOMMENDATION", notes: "Created from PPIC" });
    toast("Draft PO created — see Procurement"); renderContent(); };
  function w_procurement() {
    return grid(200, sc("Total POs", W.po.length, "truck") + sc("Open", W.po.filter((p) => OPEN_PO.includes(p.status)).length, "clock") + sc("Received", W.po.filter((p) => p.status === "Received").length, "check") + sc("Open PO value", fmtIDR(W.po.filter((p) => OPEN_PO.includes(p.status)).reduce((a, p) => a + p.total_cost, 0)), "report")) +
      lv("wpo", { title: "Purchase Orders", desc: "Draft → Ordered → Receive Purchase (creates Stock IN)", fk: "status", fl: "statuses", sk: "date", sd: "desc",
        cols: [{ k: "id", l: "PO", m: 1 }, { k: "date", l: "Date" }, { k: "sup", l: "Supplier" }, { k: "part", l: "Part" }, { k: "qty", l: "Qty", m: 1 }, { k: "cost", l: "Total cost", m: 1, f: (r) => fmtIDR(r.cost) }, { k: "exp", l: "Expected" }, { k: "status", l: "Status", f: (r) => bs(r.status) }],
        rows: () => W.po.map((p) => ({ id: p.po_id, date: p.po_date, sup: (SUP[p.supplier_id] || {}).supplier_name || p.supplier_id, part: p.part_name, qty: p.quantity, cost: p.total_cost, exp: p.expected_date, status: p.status })),
        act: (r) => (r.status === "Draft" ? btn("poord", r.id, "Place order", "btn-primary") + " " + btn("pocan", r.id, "Cancel") : ["Ordered", "Partially Received"].includes(r.status) ? btn("porec", r.id, "Receive Purchase", "btn-primary") : "") });
  }
  const poOf = (id) => W.po.find((p) => p.po_id === id);
  ACT.poord = (id) => { poOf(id).status = "Ordered"; toast("PO ordered"); renderContent(); };
  ACT.pocan = (id) => { poOf(id).status = "Cancelled"; renderContent(); };
  ACT.porec = (id) => { const p = poOf(id); addTx(p.part_id, "IN", p.quantity, "Purchase Order", p.po_id, p.unit_cost, "Stock replenishment"); p.status = "Received"; p.received_date = today();
    W.q.filter((q) => q.queue_status === "Waiting").forEach((q) => { const r = W.ro.find((x) => x.repair_order_id === q.repair_order_id); if (r && r.part_id === p.part_id && invOf(p.part_id).current_stock >= r.quantity_required) { q.queue_status = "Scheduled"; r.status = "Scheduled"; } });
    toast(`${p.po_id} received → Stock IN +${p.quantity}`); renderContent(); };
  function w_paint() {
    return lv("wm", { title: "Paint & Material", desc: "Paint code and material requirement per vehicle part", fk: "material", fl: "materials",
      cols: [{ k: "vehicle", l: "Vehicle" }, { k: "part", l: "Part" }, { k: "color", l: "Color" }, { k: "code", l: "Paint code", m: 1 }, { k: "ptype", l: "Paint type" }, { k: "material", l: "Material" }, { k: "qty", l: "Qty", f: (r) => `${r.qty} ${r.unit}` }, { k: "cost", l: "Total cost", m: 1, f: (r) => fmtIDR(r.cost) }],
      rows: () => D.paint_materials.map((m) => ({ vehicle: `${m.brand} ${m.model}`, part: m.vehicle_part, color: m.vehicle_color, code: m.paint_code, ptype: m.paint_type, material: m.material_name, qty: m.quantity_required, unit: m.unit, cost: m.total_cost })) });
  }
  function w_analytics() {
    const by = (a, f) => { const c = cnt(a, f); return [Object.keys(c), Object.values(c)]; }, cost = {}; W.ro.forEach((r) => (cost[r.repair_action] = (cost[r.repair_action] || 0) + r.estimated_repair_cost));
    const per = [...new Set(D.demand_history.map((d) => d.period))].sort(), pr = ppicRows().slice(0, 10);
    chart("a1", "doughnut", ...by(W.sr, (s) => s.request_status), "Requests"); chart("a2", "bar", ...by(W.ro, (r) => r.status), "Repair orders");
    chart("a3", "bar", ...by(W.ro, (r) => r.damage_type), "Damage"); chart("a4", "doughnut", ...by(W.ro, (r) => r.severity), "Severity");
    chart("a5", "bar", Object.keys(cost), Object.values(cost), "Repair cost (IDR)");
    chart("a6", "bar", W.inv.slice(0, 10).map((i) => i.part_id), [{ label: "Stock", data: W.inv.slice(0, 10).map((i) => i.current_stock) }, { label: "Reorder point", data: W.inv.slice(0, 10).map((i) => i.reorder_point) }], "", 1);
    chart("a7", "line", per, [{ label: "Quantity demanded", data: per.map((p) => D.demand_history.filter((d) => d.period === p).reduce((a, d) => a + d.quantity_demanded, 0)) }, { label: "Quantity used", data: per.map((p) => D.demand_history.filter((d) => d.period === p).reduce((a, d) => a + d.quantity_used, 0)) }], "", 1);
    chart("a8", "bar", pr.map((x) => x.id), [{ label: "Forecast", data: pr.map((x) => x.fc) }, { label: "Recommended order", data: pr.map((x) => x.rec) }], "", 1);
    return grid(340, cbox("a1", "Service requests") + cbox("a2", "Repair status") + cbox("a3", "Damage type") + cbox("a4", "Severity") + cbox("a5", "Repair cost by action") + cbox("a6", "Inventory vs reorder point") + cbox("a7", "Demand history") + cbox("a8", "PPIC forecast vs recommended"));
  }
  function w_settings() {
    return `<div class="card"><div class="card-title">Workshop Settings</div><div class="row-2" style="margin-top:14px;"><div class="field"><label>Workshop user</label><input class="input" value="${state.user.name}" readonly></div><div class="field"><label>Data source</label><input class="input" value="SAVERA_DEMO_DATA.json (${D.data_type || "demo"})" readonly></div></div>
    <div style="display:flex;gap:8px;"><button class="btn btn-ghost" data-act="reset" data-id="">Reset demo data</button><button class="btn btn-danger" data-nav="logout">${ICONS.logout} Logout</button></div></div>`;
  }
  ACT.reset = () => location.reload();

  /* ================= shell / login / routing overrides ================= */
  const VIEWS = { "c-dashboard": c_dashboard, "c-vehicles": c_vehicles, "c-request": c_request, "c-status": c_status, "c-history": c_history, "c-profile": c_profile, "w-dashboard": w_dashboard, "w-requests": w_requests, "w-assessment": w_assessment, "w-queue": w_queue, "w-orders": w_orders, "w-inventory": w_inventory, "w-ppic": w_ppic, "w-procurement": w_procurement, "w-paint": w_paint, "w-analytics": w_analytics, "w-settings": w_settings };
  window.after_c_request = after_c_request; window.after_w_assessment = after_w_assessment;

  window.after_w_inventory = async function () {
    try {
      await window.SAVERA_V2.refreshInventoryData();

      if (state.view !== "w-inventory") return;

      $("content").innerHTML = VIEWS[state.view]() + modalHTML();
      wire();
      wireModal();
      drawCharts();
    } catch (e) {
      console.error("Gagal memuat data Inventory dari backend:", e);
    }
  };

  window.after_w_queue = async function () {
    if (repairQueueLoaded) return;

    try {
      await window.SAVERA_V2.refreshRepairQueueData();

      if (state.view !== "w-queue") return;

      $("content").innerHTML = VIEWS[state.view]() + modalHTML();
      wire();
      wireModal();
      drawCharts();
    } catch (e) {
      console.error("Gagal memuat data Repair Queue dari backend:", e);
      toast(e.message || "Gagal memuat Repair Queue.");
    }
  };

  const NAV = { customer: [["c-dashboard", "Dashboard", "dashboard"], ["c-vehicles", "My Vehicles", "car"], ["c-request", "Service Request", "plus"], ["c-status", "Repair Status", "wrench"], ["c-history", "Service History", "history"], ["c-profile", "Profile", "settings"], ["w-an-model-performance", "Model Performance", "chart"], ],
    workshop: [["w-dashboard", "Dashboard", "dashboard"], ["w-requests", "Service Requests", "report"], ["w-assessment", "Assessment", "shield"], ["w-queue", "Repair Queue", "clock"], ["w-orders", "Repair Orders", "wrench"], ["w-inventory", "Inventory", "box"], ["w-ppic", "PPIC", "chart"], ["w-procurement", "Procurement", "truck"], ["w-paint", "Paint & Material", "droplet"], ["w-analytics", "Analytics", "chart"], ["w-settings", "Settings", "settings"]] };
  const TITLES = { "c-dashboard": ["Dashboard", "Your vehicles and active repairs"], "c-vehicles": ["My Vehicles", "Vehicles registered to your account"], "c-request": ["Service Request", "Create a request with photo analysis"], "c-status": ["Repair Status", "Track your repairs in real time"], "c-history": ["Service History", "Past services"], "c-profile": ["Profile", "Your account"], "w-dashboard": ["Workshop Dashboard", "Operations overview"], "w-requests": ["Service Requests", "Incoming customer requests"], "w-assessment": ["Assessment", "Verify damage, choose action, estimate cost"], "w-queue": ["Repair Queue", "Scheduling and progress"], "w-orders": ["Repair Orders", "Verified work orders"], "w-inventory": ["Inventory", "Stock, transactions and thresholds"], "w-ppic": ["PPIC", "Production planning & inventory control"], "w-procurement": ["Procurement", "Purchase orders and receiving"], "w-paint": ["Paint & Material", "Paint and consumables"], "w-analytics": ["Analytics", "Operational insight"], "w-settings": ["Settings", "Workshop configuration"], "w-an-model-performance": ["Model Performance", "Model evaluation metrics and configuration"], };
  Object.assign(PAGE_META, TITLES);
  const _shell = renderShell, _rc = renderContent, _att = attachLoginEvents;
  renderShell = function () {
    if (state.view === "login" || !state.role) return _shell();
    const nav = NAV[state.role], collapsed = state.sidebarCollapsed, m = PAGE_META[state.view] || ["", ""];
    $("app-shell").innerHTML = `<div class="sidebar ${collapsed ? "collapsed" : ""}" id="sidebar"><div class="sb-brand"><img src="assets/logo.png" alt="SAVERA Logo" style="width:34px;height:34px;border-radius:50%;object-fit:cover;background:#fff;padding:2px;flex-shrink:0;"><div class="sb-brand-text"><div class="sb-brand-title">SAVERA</div><div class="sb-brand-sub">${state.role === "customer" ? "Customer Portal" : "Workshop Console"}</div></div></div>
    <div class="sb-nav"><div class="sb-section-label">${state.role === "customer" ? "My Account" : "Operations"}</div>${nav.map(([id, l, ic]) => `<button class="sb-item ${state.view === id ? "active" : ""}" data-nav="${id}">${ICONS[ic]}<span class="sb-item-label">${l}</span></button>`).join("")}</div>
    <div class="sb-foot"><button class="sb-item" data-nav="logout" style="margin-bottom:8px;">${ICONS.logout}<span class="sb-item-label">Logout</span></button><button class="sb-collapse-btn" id="collapseBtn">${ICONS.collapse}<span class="lbl">Collapse</span></button></div></div>
    <div class="main-col"><div class="topbar"><div><div class="tb-title">${m[0]}</div><div class="tb-sub">${m[1]}</div></div><div class="tb-right"><button class="tb-icon-btn" title="Notifications">${ICONS.bell}<span class="tb-dot"></span></button><div class="tb-user" data-nav="${state.role === "customer" ? "c-profile" : "w-settings"}"><div class="tb-avatar">${initials(state.user.name)}</div><div><div class="tb-user-name">${state.user.name}</div><div class="tb-user-role">${state.user.role}</div></div></div></div></div><div class="content" id="content"></div></div>`;
    $("collapseBtn").onclick = () => { state.sidebarCollapsed = !state.sidebarCollapsed; renderShell(); };
    renderContent();
  };
  renderContent = function () {
    if (!VIEWS[state.view]) return _rc();
    $("content").innerHTML = VIEWS[state.view]() + modalHTML();
    wire(); wireModal(); drawCharts(); const a = window["after_" + state.view.replace(/-/g, "_")]; if (a) a();
  };

  handleNav = function (id) {
      if (id === "logout") {
        repairQueueLoaded = false;

        if (window.SAVERA_API) {
          window.SAVERA_API.logout();
        }

      state.user = null;
      state.role = null;
      state.view = "login";
      return renderShell();
    }

    if (id === "c-request" && state.view !== "c-request") {
      state.rq = {};
    }

    if (id !== "w-assessment") state.aid = null;
    if (id === "w-assessment") state.av = null;

    if (state.view === "w-queue" && id !== "w-queue") {
      repairQueueLoaded = false;
    }
    state.view = id;
    renderShell();
  };

  attachLoginEvents = function () {
    _att();

    const email = $("loginEmail");
    const password = $("loginPass");
    const error = $("loginErr");
    const emailField = email.closest(".field");
    const emailLabel = emailField.querySelector("label");

    password.value = "";

    // Pilihan role login
    emailField.insertAdjacentHTML(
      "beforebegin",
      `
        <div class="field">
          <label>Sign in as</label>
          <select class="select" id="roleSel">
            <option value="customer">Customer</option>
            <option value="workshop">Workshop</option>
          </select>
        </div>
      `
    );

    const roleSelect = $("roleSel");

    // Quick demo tidak boleh melewati autentikasi backend.
    const demoButton = $("demoBtn");
    if (demoButton) {
      demoButton.style.display = "none";
    }

    const syncRole = () => {
      const isWorkshop = roleSelect.value === "workshop";

      emailLabel.textContent = isWorkshop
        ? "Work email"
        : "Customer email";

      email.placeholder = isWorkshop
        ? "admin@savera-workshop.co.id"
        : "customer.test@savera.local";

      email.value = isWorkshop
        ? "admin@savera-workshop.co.id"
        : "customer.test@savera.local";

      password.value = "";
      error.textContent = "";
      error.style.display = "none";
    };

    roleSelect.addEventListener("change", syncRole);
    syncRole();

    const go = async () => {
      const api = window.SAVERA_API;
      const isWorkshop = roleSelect.value === "workshop";
      const loginEmail = email.value.trim();
      const loginPassword = password.value;

      error.textContent = "";
      error.style.display = "none";

      if (
        !api ||
        typeof api.login !== "function" ||
        typeof api.fetchMe !== "function"
      ) {
        error.textContent = "Layanan autentikasi backend belum tersedia.";
        error.style.display = "block";
        return;
      }

      if (!loginEmail || !loginPassword) {
        error.textContent = "Email dan password wajib diisi.";
        error.style.display = "block";
        return;
      }

      try {
        // 1. Autentikasi sesuai role
        const result = await api.login(
          loginEmail,
          loginPassword,
          isWorkshop ? "workshop" : "customer"
        );

        const user = result.user || {};

        // 2. Login Workshop
        if (isWorkshop) {
          // Atur identitas Workshop
          state.role = "workshop";
          state.user = {
            name: user.username || user.email || loginEmail,
            role: user.is_superuser
              ? "Workshop Admin"
              : "Workshop Staff",
            email: user.email || loginEmail
          };

          state.view = "w-dashboard";
          state.rq = {};

          // Refresh Inventory
          try {
            await window.SAVERA_V2.refreshInventoryData();
          } catch (err) {
            console.warn("[SAVERA SYNC] Gagal refresh Inventory:", err);
          }

          // Sinkronisasi Service Request backend
          try {
            const backendSR = await api.fetchServiceRequests();

            const mergedSR = new Map(
              window.SAVERA_V2.W.sr.map((s) => [
                s.service_request_id,
                s
              ])
            );

            backendSR.forEach((s) => {
              if (!s.service_request_id) return;

              mergedSR.set(s.service_request_id, {
                ...(mergedSR.get(s.service_request_id) || {}),
                ...s
              });
            });

            const mergedRows = Array.from(mergedSR.values());

            window.SAVERA_V2.W.sr.splice(
              0,
              window.SAVERA_V2.W.sr.length,
              ...mergedRows
            );

            console.log("[SAVERA SYNC] Backend SR:", backendSR.length);
            console.log("[SAVERA SYNC] Total merged:", mergedRows.length);
            console.log(
              "[SAVERA SYNC] SR-2026-2503:",
              window.SAVERA_V2.W.sr.find(
                (s) => s.service_request_id === "SR-2026-2503"
              )
            );
          } catch (err) {
            console.error("[SAVERA SYNC] Gagal mengambil Service Request:", err);
            toast("Login berhasil, tetapi Service Request backend gagal dimuat.");
          }

          renderShell();
          return;
        }

        // 3. Login Customer
        const profileResult = await api.fetchMe();
        const customer = profileResult.customer;

        if (!customer || !customer.customer_id) {
          throw new Error(
            "Profil Customer tidak ditemukan atau belum terhubung."
          );
        }

        // 4. Ambil Service Request milik Customer
        const serviceRequests = await api.fetchServiceRequests();

        state.customerServiceRequests = serviceRequests;

        // 5. Simpan profil dan kendaraan Customer
        state.customerProfile = customer;
        state.customerVehicles = customer.vehicles || [];

        state.role = "customer";
        state.user = {
          name: customer.customer_name,
          role: "Customer",
          cid: customer.customer_id,
          email: customer.email || user.email || loginEmail
        };

        state.view = "c-dashboard";
        state.rq = {};

        renderShell();

      } catch (e) {
        if (typeof api.logout === "function") {
          api.logout();
        }

        error.textContent =
          e.message || "Login gagal. Periksa email dan password.";

        error.style.display = "block";
      }
    };


    // Hindari event handler ganda
    const replaceHandler = (id, eventName, handler) => {
      const element = $(id);
      const clone = element.cloneNode(true);
      element.replaceWith(clone);
      clone.addEventListener(eventName, handler);
    };

    replaceHandler("loginBtn", "click", go);

    replaceHandler("loginPass", "keydown", (e) => {
      if (e.key === "Enter") {
        go();
      }
    });
  };

  async function refreshInventoryData() {
    const api = window.SAVERA_API;

    if (
      !api ||
      typeof api.fetchInventory !== "function" ||
      typeof api.fetchInventoryTransactions !== "function"
    ) {
      throw new Error("Fungsi API Inventory belum tersedia.");
    }

    const [inventoryResult, transactionResult] = await Promise.all([
      api.fetchInventory(),
      api.fetchInventoryTransactions(),
    ]);

    // Perbarui array tanpa mengganti referensi aslinya.
    W.inv.splice(0, W.inv.length, ...inventoryResult.data);
    W.tx.splice(0, W.tx.length, ...transactionResult.data);

    return true;
  }

  let repairQueueLoaded = false;

  async function refreshRepairQueueData() {
    const api = window.SAVERA_API;

    if (!api || typeof api.fetchRepairQueue !== "function") {
      throw new Error("Fungsi API Repair Queue belum tersedia.");
    }

    const result = await api.fetchRepairQueue();

    if (!Array.isArray(result.data)) {
      throw new Error("Format data Repair Queue dari backend tidak sesuai.");
    }

    W.q.splice(0, W.q.length, ...result.data);
    repairQueueLoaded = true;

    return true;
  }

  /* Shared handles for savera-customer.js (customer flow). Objects are mutated in place; workshop code is unchanged. */
  window.SAVERA_V2 = { D, W, CUST, NAV, VIEWS, ACT, lv, btn, bs, bsev, costFor, cvAnalyze, roOf, qOf, mySR, active, stepper, sc, grid, refreshInventoryData, refreshRepairQueueData, renderContent: () => renderContent() };
  state.view = "login"; state.role = null; renderShell();
})();



