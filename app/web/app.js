(() => {
  const TOKEN_KEY = "veriflow_kyc_token";
  const USER_KEY = "veriflow_kyc_user";

  const state = {
    activePortal: "demo",
    token: sessionStorage.getItem(TOKEN_KEY) || null,
    user: JSON.parse(sessionStorage.getItem(USER_KEY) || "null"),
    publicPreviewImg: null,
    publicResult: null,
    custPreviewImg: null,
    custResult: null,
    revQueueItems: [],
    sessionPreviews: {}, // doc_ref_id -> Image object (browser memory only)
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function apiFetch(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (state.token && !headers.has("Authorization")) {
      headers.set("Authorization", `Bearer ${state.token}`);
    }
    const resp = await fetch(path, { ...options, headers });
    const contentType = resp.headers.get("content-type") || "";
    let body = null;
    if (contentType.includes("application/json")) {
      body = await resp.json();
    } else {
      body = await resp.text();
    }
    if (!resp.ok) {
      if (resp.status === 401 && state.token) {
        clearSession();
      }
      const msg = (body && body.detail) ? body.detail : `HTTP ${resp.status}`;
      const err = new Error(msg);
      err.status = resp.status;
      throw err;
    }
    return body;
  }

  function saveSession(token, user) {
    state.token = token;
    state.user = user;
    sessionStorage.setItem(TOKEN_KEY, token);
    sessionStorage.setItem(USER_KEY, JSON.stringify(user));
    updateSessionUI();
  }

  function clearSession() {
    state.token = null;
    state.user = null;
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(USER_KEY);
    updateSessionUI();
  }

  function statusPill(status) {
    if (status === "auto_approved" || status === "reviewed_approved" || status === "valid" || status === "approved") {
      return `<span class="status-pill pill-success">${escapeHtml(status)}</span>`;
    }
    if (status === "manual_review" || status === "pending_review" || status === "ambiguous" || status === "missing") {
      return `<span class="status-pill pill-warning">${escapeHtml(status)}</span>`;
    }
    if (status === "rejected" || status === "invalid") {
      return `<span class="status-pill pill-danger">${escapeHtml(status)}</span>`;
    }
    return `<span class="status-pill pill-outline">${escapeHtml(status)}</span>`;
  }

  function updateSessionUI() {
    const badge = $("sessionBadge");
    const outBtn = $("globalSignOutBtn");
    if (state.token && state.user) {
      badge.textContent = `${state.user.username} (${state.user.role})`;
      badge.classList.remove("hidden");
      outBtn.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
      outBtn.classList.add("hidden");
    }
    if (state.activePortal === "customer") renderCustomerPortalState();
    if (state.activePortal === "reviewer") renderReviewerPortalState();
  }

  function switchPortal(portal, pushHistory = true) {
    state.activePortal = portal;
    document.querySelectorAll(".nav-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.portal === portal);
    });
    document.querySelectorAll(".portal-section").forEach((s) => {
      s.classList.toggle("hidden", s.id !== `portal-${portal}`);
    });
    if (pushHistory) {
      const targetPath = portal === "demo" ? "/" : `/${portal}`;
      if (window.location.pathname !== targetPath) {
        window.history.pushState({ portal }, "", targetPath);
      }
    }
    if (portal === "customer") renderCustomerPortalState();
    if (portal === "reviewer") renderReviewerPortalState();
  }

  function drawBboxOverlay(canvas, img, fields, activeField = null, sensitiveBboxes = []) {
    if (!canvas || !img) return;
    canvas.width = img.naturalWidth || img.width;
    canvas.height = img.naturalHeight || img.height;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

    // 1. Physically redact every sensitive ID/VID region on the canvas before drawing outlines.
    const toRedact = [];
    const seenKeys = new Set();
    (sensitiveBboxes || []).forEach((reg) => {
      if (reg && Array.isArray(reg.bbox) && reg.bbox.length === 4) {
        const key = reg.bbox.join(",");
        if (!seenKeys.has(key)) {
          seenKeys.add(key);
          toRedact.push({ bbox: reg.bbox.map(Number), label: reg.masked_value || "****" });
        }
      }
    });
    const idField = (fields || {}).id_number;
    if (idField && Array.isArray(idField.bbox) && idField.bbox.length === 4) {
      const key = idField.bbox.join(",");
      if (!seenKeys.has(key)) {
        seenKeys.add(key);
        toRedact.push({ bbox: idField.bbox.map(Number), label: idField.value || "****" });
      }
    }
    toRedact.forEach(({ bbox, label }) => {
      const [rx1, ry1, rx2, ry2] = bbox;
      const rw = Math.max(24, rx2 - rx1 + 4);
      const rh = Math.max(16, ry2 - ry1 + 4);
      ctx.fillStyle = "#0f172a";
      ctx.fillRect(Math.max(0, rx1 - 2), Math.max(0, ry1 - 2), rw, rh);
      ctx.fillStyle = "#f8fafc";
      ctx.font = "bold 12px monospace";
      ctx.fillText(String(label), Math.max(2, rx1 + 2), Math.max(12, ry1 + Math.round(rh * 0.68)));
    });

    // 2. Draw bounding box borders & field tags.
    Object.entries(fields || {}).forEach(([fname, fdata]) => {
      const bbox = fdata && fdata.bbox;
      if (!Array.isArray(bbox) || bbox.length !== 4) return;
      const [x1, y1, x2, y2] = bbox.map(Number);
      const flagged = Boolean(fdata.requires_review) || ["invalid", "ambiguous", "missing"].includes(fdata.validation_status);
      let color = "#15803d";
      let lineWidth = 2.5;
      if (fname === activeField) {
        color = flagged ? "#b91c1c" : "#0f294a";
        lineWidth = 4;
      } else if (flagged) {
        color = "#d97706";
        lineWidth = 3;
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = lineWidth;
      ctx.strokeRect(x1, y1, Math.max(4, x2 - x1), Math.max(4, y2 - y1));

      ctx.font = "bold 13px sans-serif";
      const textW = ctx.measureText(fname).width + 10;
      const labelY = Math.max(0, y1 - 20);
      ctx.fillStyle = color;
      ctx.fillRect(x1, labelY, textW, 18);
      ctx.fillStyle = "#ffffff";
      ctx.fillText(fname, x1 + 5, labelY + 13);
    });
  }

  function renderFieldsTable(tbody, fields, onRowSelect) {
    tbody.innerHTML = "";
    ["name", "date", "id_number", "address"].forEach((fname) => {
      const f = (fields || {})[fname];
      if (!f) return;
      const confPct = typeof f.confidence === "number" ? `${(f.confidence * 100).toFixed(1)}%` : "N/A";
      const confWidth = typeof f.confidence === "number" ? Math.round(f.confidence * 100) : 0;
      const bboxText = Array.isArray(f.bbox) ? `[${f.bbox.join(", ")}]` : "—";
      const tr = document.createElement("tr");
      tr.className = "clickable-row";
      tr.innerHTML = `
        <td><strong>${escapeHtml(fname)}</strong></td>
        <td><code>${escapeHtml(f.value || "—")}</code></td>
        <td>
          <div class="conf-bar-wrap">
            <div class="conf-bar"><div class="conf-bar-fill" style="width:${confWidth}%"></div></div>
            <span>${confPct}</span>
          </div>
        </td>
        <td>${statusPill(f.validation_status || f.extraction_status || "—")}</td>
        <td class="mono small">${escapeHtml(f.review_action || bboxText)}</td>
      `;
      tr.addEventListener("click", () => {
        tbody.querySelectorAll("tr").forEach((r) => r.classList.remove("active-row"));
        tr.classList.add("active-row");
        if (onRowSelect) onRowSelect(fname);
      });
      tbody.appendChild(tr);
    });
  }

  async function fileToPreviewImage(file) {
    if (!file) return null;
    if (file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")) {
      return null; // Server preview or note for local PDF
    }
    return new Promise((resolve) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => resolve(null);
      img.src = url;
    });
  }

  // ---------------- Health & Public Data ----------------
  async function loadHealthAndPublicCatalog() {
    const healthBadge = $("healthBadge");
    try {
      const h = await apiFetch("/health");
      const langs = (h.available_languages || []).join(", ");
      healthBadge.textContent = `API ${h.status.toUpperCase()} · ${h.ocr_engine} (${langs || "eng"})`;
      healthBadge.className = "status-pill pill-success";
    } catch {
      healthBadge.textContent = "API Offline";
      healthBadge.className = "status-pill pill-danger";
    }

    try {
      const cat = await apiFetch("/public/samples");
      const sel = $("publicSampleSelect");
      sel.innerHTML = "";
      (cat.samples || []).forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s.sample_name;
        opt.textContent = `${s.sample_name} — ${s.document_type} (${s.quality_tag}, ${s.page_count}p)`;
        sel.appendChild(opt);
      });
    } catch (e) {
      $("publicDemoError").textContent = `Failed to load sample catalog: ${e.message}`;
      $("publicDemoError").classList.remove("hidden");
    }

    try {
      const bench = await apiFetch("/public/benchmarks");
      if (bench && bench.proposed) {
        const p = bench.proposed;
        $("benchClsAcc").textContent = `${(p.classification_accuracy * 100).toFixed(1)}%`;
        $("benchF1").textContent = p.overall_field_metrics.f1.toFixed(4);
        $("benchLatency").textContent = `${p.cpu_performance.avg_time_per_page_sec.toFixed(3)} s`;
        $("benchStp").textContent = `${(p.stp_rate_valid_complete_docs * 100).toFixed(1)}%`;
        $("benchReportSubtitle").textContent =
          `Measured on ${p.total_documents} synthetic documents (${p.total_pages} pages) · ${p.cpu_performance.pages_per_minute} pages/min`;
        renderBenchmarksDetail(bench);
      } else {
        $("benchReportSubtitle").textContent = "Synthetic benchmark report pending generation.";
      }
    } catch {
      $("benchReportSubtitle").textContent = "Benchmark report unavailable.";
    }
  }

  function renderBenchmarksDetail(bench) {
    const p = bench.proposed;
    const b = bench.baseline;
    const ext = bench.external_datasets || {
      funsd: "Pending (external non-redistribution licence)",
      sroie: "Pending (ICDAR RRC portal registration required)",
    };
    const container = $("benchDetailsContainer");
    container.innerHTML = `
      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr><th>Metric (Synthetic Suite)</th><th>Baseline</th><th>Proposed System</th></tr>
          </thead>
          <tbody>
            <tr><td>Classification Accuracy</td><td>${(b.classification_accuracy * 100).toFixed(1)}%</td><td><strong>${(p.classification_accuracy * 100).toFixed(1)}%</strong></td></tr>
            <tr><td>Field Precision / Recall / F1</td><td>${b.overall_field_metrics.f1.toFixed(4)}</td><td><strong>${p.overall_field_metrics.precision.toFixed(4)} / ${p.overall_field_metrics.recall.toFixed(4)} / ${p.overall_field_metrics.f1.toFixed(4)}</strong></td></tr>
            <tr><td>STP (Valid Complete Docs)</td><td>${(b.stp_rate_valid_complete_docs * 100).toFixed(1)}%</td><td><strong>${(p.stp_rate_valid_complete_docs * 100).toFixed(1)}%</strong></td></tr>
            <tr><td>Human Review Rate (All Docs)</td><td>${((b.status_counts.manual_review / b.total_documents) * 100).toFixed(1)}%</td><td><strong>${((p.status_counts.manual_review / p.total_documents) * 100).toFixed(1)}%</strong></td></tr>
            <tr><td>Avg CPU Time / Page</td><td>${b.cpu_performance.avg_time_per_page_sec.toFixed(4)} s</td><td><strong>${p.cpu_performance.avg_time_per_page_sec.toFixed(4)} s</strong></td></tr>
            <tr><td>CPU Throughput</td><td>${b.cpu_performance.pages_per_minute} ppm</td><td><strong>${p.cpu_performance.pages_per_minute} ppm</strong></td></tr>
          </tbody>
        </table>
      </div>
      <div class="reasons-box">
        <strong>Dataset Separation &amp; Scope Notice:</strong>
        <p class="small">Synthetic suite contains 100% fictional documents generated by <code>datasets/generate_synthetic_data.py</code>.</p>
        <p class="small"><strong>FUNSD:</strong> ${escapeHtml(ext.funsd || "Pending (not bundled)")}</p>
        <p class="small"><strong>SROIE:</strong> ${escapeHtml(ext.sroie || "Pending (not bundled)")}</p>
      </div>
    `;
  }

  // ---------------- Portal 1: Public Demo ----------------
  async function runPublicDemo() {
    const sampleName = $("publicSampleSelect").value;
    if (!sampleName) return;
    $("publicDemoError").classList.add("hidden");
    $("publicDemoResults").classList.add("hidden");
    $("publicDemoLoading").classList.remove("hidden");

    try {
      const payload = {
        sample_name: sampleName,
        enable_advanced_preprocessing: $("publicAdvPrepCheck").checked,
        confidence_threshold: Number($("publicThresholdRange").value),
        languages: $("publicLangSelect").value,
      };
      const [res, previewBlob] = await Promise.all([
        apiFetch("/public/process-sample", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }),
        fetch(`/public/samples/${encodeURIComponent(sampleName)}/preview`).then((r) => (r.ok ? r.blob() : null)),
      ]);

      state.publicResult = res;
      const banner = $("publicStatusBanner");
      const st = res.processing_status;
      banner.className = `result-banner ${st === "auto_approved" ? "approved" : st === "manual_review" ? "review" : "rejected"}`;
      banner.textContent = `Status: ${st.toUpperCase()} — Sample '${res.sample_name}' (Isolated Demo · Not Saved to Reviewer DB)`;

      $("publicMetricsStrip").innerHTML = `
        <div class="metric-chip"><span>Document Type</span><strong>${escapeHtml(res.document_type)}</strong></div>
        <div class="metric-chip"><span>Class. Confidence</span><strong>${(res.classification_confidence * 100).toFixed(1)}%</strong></div>
        <div class="metric-chip"><span>Avg OCR Conf.</span><strong>${(res.average_ocr_confidence * 100).toFixed(1)}%</strong></div>
        <div class="metric-chip"><span>CPU Time</span><strong>${res.processing_time_sec.toFixed(3)} s</strong></div>
        <div class="metric-chip"><span>OCR Lang Used</span><strong>${escapeHtml(res.languages_used)}</strong></div>
      `;

      const fb = $("publicFallbackBanner");
      if (res.language_fallback_used && res.fallback_notice) {
        fb.textContent = `OCR Language Fallback Notice: ${res.fallback_notice}`;
        fb.classList.remove("hidden");
      } else {
        fb.classList.add("hidden");
      }

      if (previewBlob) {
        const img = new Image();
        img.onload = () => {
          state.publicPreviewImg = img;
          drawBboxOverlay($("publicBboxCanvas"), img, res.fields, null, res.sensitive_bboxes || []);
        };
        img.src = URL.createObjectURL(previewBlob);
      }

      renderFieldsTable($("publicFieldsTable").querySelector("tbody"), res.fields, (fname) => {
        if (state.publicPreviewImg) {
          drawBboxOverlay($("publicBboxCanvas"), state.publicPreviewImg, res.fields, fname, res.sensitive_bboxes || []);
        }
      });

      $("publicReasonsBox").innerHTML = `
        <div><strong>Classification Signals:</strong> ${escapeHtml((res.classification_reasons || []).join(", ") || "None")}</div>
        <div class="section-gap-sm"><strong>Validation Notes:</strong> ${escapeHtml((res.validation_reasons || []).join(" | ") || "None")}</div>
      `;
      $("publicRawJson").textContent = JSON.stringify(res, null, 2);
      $("publicDemoResults").classList.remove("hidden");
    } catch (e) {
      $("publicDemoError").textContent = e.message;
      $("publicDemoError").classList.remove("hidden");
    } finally {
      $("publicDemoLoading").classList.add("hidden");
    }
  }

  // ---------------- Portal 2: Customer Portal ----------------
  function renderCustomerPortalState() {
    const authed = Boolean(state.token && state.user);
    $("customerAuthView").classList.toggle("hidden", authed);
    $("customerAppView").classList.toggle("hidden", !authed);
    if (!authed) return;

    $("custProfileName").textContent = state.user.username;
    $("custProfileRole").textContent = `Role: ${state.user.role}`;
    loadCustomerDashboard();
  }

  async function loadCustomerDashboard() {
    try {
      const [metrics, docsResp] = await Promise.all([
        apiFetch("/customer/metrics"),
        apiFetch("/documents?limit=50"),
      ]);
      $("custKpiGrid").innerHTML = `
        <div class="kpi-card"><small>My Submissions</small><strong>${metrics.total_documents}</strong></div>
        <div class="kpi-card"><small>Approved</small><strong>${metrics.successfully_processed}</strong></div>
        <div class="kpi-card"><small>In Human Review</small><strong>${metrics.needs_human_review}</strong></div>
        <div class="kpi-card"><small>Rejected</small><strong>${metrics.rejected_documents}</strong></div>
      `;
      const docs = docsResp.documents || [];
      $("custHistoryEmpty").classList.toggle("hidden", docs.length > 0);
      $("custHistoryTableWrap").classList.toggle("hidden", docs.length === 0);

      const tbody = $("custHistoryTable").querySelector("tbody");
      tbody.innerHTML = "";
      docs.forEach((d) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="mono small">${escapeHtml(d.document_ref_id)}</td>
          <td>${escapeHtml(d.filename)}</td>
          <td>${escapeHtml(d.document_type)}</td>
          <td>${statusPill(d.processing_status)}</td>
          <td>${statusPill(d.review_status)}</td>
          <td>${(d.average_ocr_confidence * 100).toFixed(1)}%</td>
          <td>${d.processing_time_sec.toFixed(3)} s</td>
          <td><button type="button" class="btn btn-outline btn-xs" data-doc="${escapeHtml(d.document_ref_id)}">Inspect</button></td>
        `;
        tr.querySelector("button").addEventListener("click", () => inspectCustomerDocument(d.document_ref_id));
        tbody.appendChild(tr);
      });
    } catch (e) {
      $("custUploadError").textContent = `Could not load customer history: ${e.message}`;
      $("custUploadError").classList.remove("hidden");
    }
  }

  async function inspectCustomerDocument(docId) {
    const drawer = $("custDetailPanel");
    try {
      const doc = await apiFetch(`/documents/${encodeURIComponent(docId)}`);
      const rows = Object.values(doc.fields || {}).map((f) => `
        <tr>
          <td><strong>${escapeHtml(f.field_name)}</strong></td>
          <td><code>${escapeHtml(f.value || "—")}</code></td>
          <td>${typeof f.confidence === "number" ? `${(f.confidence * 100).toFixed(1)}%` : "N/A"}</td>
          <td>${statusPill(f.validation_status)}</td>
          <td>${escapeHtml(f.review_action)}</td>
        </tr>
      `).join("");
      drawer.innerHTML = `
        <div class="card-header-row">
          <div>
            <h4>Document Detail: <code>${escapeHtml(doc.document_ref_id)}</code></h4>
            <p class="small muted">${escapeHtml(doc.filename)} · ${escapeHtml(doc.document_type)} · Owner: ${escapeHtml(doc.owner_username)}</p>
          </div>
          <button type="button" class="btn btn-ghost btn-xs" id="closeCustDrawer">Close</button>
        </div>
        <div class="table-wrap"><table class="data-table"><thead><tr><th>Field</th><th>Value (Masked)</th><th>Conf.</th><th>Validation</th><th>Review</th></tr></thead><tbody>${rows}</tbody></table></div>
      `;
      drawer.classList.remove("hidden");
      $("closeCustDrawer").addEventListener("click", () => drawer.classList.add("hidden"));
    } catch (e) {
      drawer.innerHTML = `<div class="alert alert-error">${escapeHtml(e.message)}</div>`;
      drawer.classList.remove("hidden");
    }
  }

  async function handleCustomerUpload(ev) {
    ev.preventDefault();
    const file = $("custFileInput").files[0];
    if (!file) {
      $("custUploadError").textContent = "Please choose a JPG, JPEG, PNG, or PDF document first.";
      $("custUploadError").classList.remove("hidden");
      return;
    }
    $("custUploadError").classList.add("hidden");
    $("custUploadResult").classList.add("hidden");
    $("custProgressWrap").classList.remove("hidden");
    $("custProgressBar").style.width = "35%";
    $("custProgressText").textContent = `Uploading '${file.name}'...`;

    try {
      const formData = new FormData();
      formData.append("file", file);
      const params = new URLSearchParams({
        enable_advanced_preprocessing: String($("custAdvPrepCheck").checked),
        confidence_threshold: $("custThresholdRange").value,
        languages: $("custLangSelect").value,
      });
      $("custProgressBar").style.width = "70%";
      $("custProgressText").textContent = "Running OpenCV preprocessing, OCR, extraction & validation...";

      const res = await apiFetch(`/process?${params.toString()}`, {
        method: "POST",
        body: formData,
      });
      $("custProgressBar").style.width = "100%";

      const doc = res.document;
      const sensitiveBboxes = res.sensitive_bboxes || [];
      const previewImg = await fileToPreviewImage(file);
      if (previewImg) {
        state.sessionPreviews[doc.document_ref_id] = { img: previewImg, sensitiveBboxes };
      }

      const banner = $("custStatusBanner");
      const st = doc.processing_status;
      banner.className = `result-banner ${st === "auto_approved" ? "approved" : st === "manual_review" ? "review" : "rejected"}`;
      banner.textContent = `Ref ${doc.document_ref_id} — Status: ${st.toUpperCase()} (${doc.document_type}, ${doc.processing_time_sec.toFixed(3)} s)`;

      const fb = $("custFallbackBanner");
      if (res.language_fallback_used && res.fallback_notice) {
        fb.textContent = `OCR Language Fallback Notice: ${res.fallback_notice}`;
        fb.classList.remove("hidden");
      } else {
        fb.classList.add("hidden");
      }

      if (previewImg) {
        state.custPreviewImg = previewImg;
        drawBboxOverlay($("custBboxCanvas"), previewImg, doc.fields, null, sensitiveBboxes);
        $("custPreviewNote").classList.add("hidden");
      } else {
        const ctx = $("custBboxCanvas").getContext("2d");
        $("custBboxCanvas").width = 500;
        $("custBboxCanvas").height = 120;
        ctx.fillStyle = "#f8fafc";
        ctx.fillRect(0, 0, 500, 120);
        ctx.fillStyle = "#334155";
        ctx.font = "14px sans-serif";
        ctx.fillText("PDF processed server-side (see bounding box coordinates in table).", 24, 65);
        $("custPreviewNote").textContent = "Multi-page PDF rendered and processed securely on the backend.";
        $("custPreviewNote").classList.remove("hidden");
      }

      renderFieldsTable($("custFieldsTable").querySelector("tbody"), doc.fields, (fname) => {
        if (previewImg) drawBboxOverlay($("custBboxCanvas"), previewImg, doc.fields, fname, sensitiveBboxes);
      });
      $("custReasonsBox").innerHTML = `
        <div><strong>Classification:</strong> ${escapeHtml(doc.document_type)} (${(doc.classification_confidence * 100).toFixed(1)}%) — ${escapeHtml((doc.classification_reasons || []).join(", "))}</div>
        <div class="section-gap-sm"><strong>Validation Notes:</strong> ${escapeHtml((doc.validation_reasons || []).join(" | ") || "None")}</div>
      `;
      $("custUploadResult").classList.remove("hidden");
      loadCustomerDashboard();
    } catch (e) {
      $("custUploadError").textContent = e.message;
      $("custUploadError").classList.remove("hidden");
    } finally {
      setTimeout(() => $("custProgressWrap").classList.add("hidden"), 400);
    }
  }

  // ---------------- Portal 3: Reviewer & Admin Portal ----------------
  function renderReviewerPortalState() {
    const authed = Boolean(state.token && state.user);
    const isStaff = authed && ["reviewer", "admin"].includes(state.user.role);
    const isCustomer = authed && state.user.role === "customer";

    $("reviewerAuthView").classList.toggle("hidden", authed);
    $("reviewerForbiddenView").classList.toggle("hidden", !isCustomer);
    $("reviewerAppView").classList.toggle("hidden", !isStaff);
    if (!isStaff) return;

    $("revActorLabel").textContent = `${state.user.username} (${state.user.role})`;
    $("revAuditActorToken").textContent = `${state.user.username} (${state.user.role})`;
    $("adminUsersTabBtn").classList.toggle("hidden", state.user.role !== "admin");
    loadReviewerOverview();
    loadReviewQueue();
  }

  function renderBarChart(container, dataMap) {
    const entries = Object.entries(dataMap || {});
    if (!entries.length) {
      container.innerHTML = `<p class="muted small">No processed documents yet.</p>`;
      return;
    }
    const maxVal = Math.max(1, ...entries.map(([, v]) => Number(v)));
    container.innerHTML = entries.map(([label, val]) => {
      const pct = Math.round((Number(val) / maxVal) * 100);
      return `
        <div class="bar-row">
          <span>${escapeHtml(label)}</span>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
          <strong class="mono">${escapeHtml(val)}</strong>
        </div>
      `;
    }).join("");
  }

  async function loadReviewerOverview() {
    try {
      const data = await apiFetch("/admin/analytics");
      $("revKpiGrid").innerHTML = `
        <div class="kpi-card"><small>Total Processed</small><strong>${data.total_documents}</strong></div>
        <div class="kpi-card"><small>Approved</small><strong>${data.successfully_processed}</strong></div>
        <div class="kpi-card"><small>Pending Review</small><strong>${data.needs_human_review}</strong></div>
        <div class="kpi-card"><small>Rejected</small><strong>${data.rejected_documents}</strong></div>
        <div class="kpi-card"><small>Avg CPU / Doc</small><strong>${data.avg_processing_time_sec.toFixed(3)} s</strong></div>
        <div class="kpi-card"><small>Throughput</small><strong>${data.avg_pages_per_minute.toFixed(1)} ppm</strong></div>
      `;
      renderBarChart($("revStatusChart"), data.status_breakdown);
      renderBarChart($("revClassChart"), data.classification_breakdown);
    } catch (e) {
      console.error(e);
    }
  }

  async function loadReviewQueue() {
    try {
      const q = await apiFetch("/review-queue?limit=50");
      state.revQueueItems = q.items || [];
      $("queueCountPill").textContent = String(state.revQueueItems.length);
      $("revQueueEmpty").classList.toggle("hidden", state.revQueueItems.length > 0);
      $("revQueueContent").classList.toggle("hidden", state.revQueueItems.length === 0);
      if (!state.revQueueItems.length) return;

      const sel = $("revQueueSelect");
      sel.innerHTML = "";
      state.revQueueItems.forEach((item, idx) => {
        const opt = document.createElement("option");
        opt.value = String(idx);
        opt.textContent = `${item.document_ref_id} — ${item.filename} (${item.document_type}, owner: ${item.owner_username})`;
        sel.appendChild(opt);
      });
      renderSelectedQueueItem(0);
    } catch (e) {
      console.error(e);
    }
  }

  function renderSelectedQueueItem(idx) {
    const doc = state.revQueueItems[idx];
    if (!doc) return;
    $("revQueueMeta").innerHTML = `
      <div class="metric-chip"><span>Document Ref</span><strong class="mono">${escapeHtml(doc.document_ref_id)}</strong></div>
      <div class="metric-chip"><span>Owner</span><strong>${escapeHtml(doc.owner_username)}</strong></div>
      <div class="metric-chip"><span>Category</span><strong>${escapeHtml(doc.document_type)}</strong></div>
      <div class="metric-chip"><span>Review Status</span><strong>${escapeHtml(doc.review_status)}</strong></div>
    `;
    const rBox = $("revQueueReasons");
    if (doc.validation_reasons && doc.validation_reasons.length) {
      rBox.textContent = `Routing reasons: ${doc.validation_reasons.join(" | ")}`;
      rBox.classList.remove("hidden");
    } else {
      rBox.classList.add("hidden");
    }

    const previewEntry = state.sessionPreviews[doc.document_ref_id];
    const previewImg = previewEntry && previewEntry.img ? previewEntry.img : null;
    const previewSensitive = previewEntry && previewEntry.sensitiveBboxes ? previewEntry.sensitiveBboxes : [];
    const canvas = $("revBboxCanvas");
    if (previewImg) {
      drawBboxOverlay(canvas, previewImg, doc.fields, null, previewSensitive);
    } else {
      const ctx = canvas.getContext("2d");
      canvas.width = 540;
      canvas.height = 110;
      ctx.fillStyle = "#f8fafc";
      ctx.fillRect(0, 0, 540, 110);
      ctx.fillStyle = "#334155";
      ctx.font = "13px sans-serif";
      ctx.fillText("Preview held in uploader browser session only (not persisted in SQLite).", 20, 48);
      ctx.fillText("Use field bounding-box coordinates & masked values below for audit review.", 20, 72);
    }

    const fieldSel = $("revFieldSelect");
    fieldSel.innerHTML = "";
    const fields = doc.fields || {};
    const fieldKeys = Object.keys(fields);
    const flagged = fieldKeys.find((k) => fields[k].requires_review) || fieldKeys[0];
    fieldKeys.forEach((k) => {
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = `${k}${fields[k].requires_review ? " (needs review)" : ""}`;
      if (k === flagged) opt.selected = true;
      fieldSel.appendChild(opt);
    });
    updateCurrentReviewFieldInfo(doc);

    renderFieldsTable($("revFieldsTable").querySelector("tbody"), fields, (fname) => {
      fieldSel.value = fname;
      updateCurrentReviewFieldInfo(doc);
      if (previewImg) drawBboxOverlay(canvas, previewImg, fields, fname, previewSensitive);
    });
  }

  function updateCurrentReviewFieldInfo(doc) {
    const fname = $("revFieldSelect").value;
    const f = (doc.fields || {})[fname] || {};
    $("revCurrentFieldInfo").innerHTML = `
      <div><strong>Masked Value:</strong> <code>${escapeHtml(f.value || "Missing")}</code></div>
      <div><strong>Validation:</strong> ${statusPill(f.validation_status || "—")} · <strong>OCR Conf.:</strong> ${typeof f.confidence === "number" ? `${(f.confidence * 100).toFixed(1)}%` : "N/A"}</div>
      <div class="small muted">Errors: ${escapeHtml((f.errors || []).join("; ") || "None")}</div>
    `;
  }

  async function loadRegistry() {
    const procStatus = $("revFilterProcStatus").value;
    const q = new URLSearchParams({ limit: "100" });
    if (procStatus) q.set("processing_status", procStatus);
    const resp = await apiFetch(`/documents?${q.toString()}`);
    const tbody = $("revRegistryTable").querySelector("tbody");
    tbody.innerHTML = "";
    (resp.documents || []).forEach((d) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="mono small">${escapeHtml(d.document_ref_id)}</td>
        <td>${escapeHtml(d.owner_username)}</td>
        <td>${escapeHtml(d.filename)}</td>
        <td>${escapeHtml(d.document_type)}</td>
        <td>${statusPill(d.processing_status)}</td>
        <td>${statusPill(d.review_status)}</td>
        <td>${(d.average_ocr_confidence * 100).toFixed(1)}%</td>
        <td>${d.processing_time_sec.toFixed(3)} s</td>
        <td><button type="button" class="btn btn-outline btn-xs">Inspect</button></td>
      `;
      tr.querySelector("button").addEventListener("click", () => inspectRegistryDoc(d.document_ref_id));
      tbody.appendChild(tr);
    });
  }

  async function inspectRegistryDoc(docId) {
    const doc = await apiFetch(`/documents/${encodeURIComponent(docId)}`);
    const rows = Object.values(doc.fields || {}).map((f) => `
      <tr>
        <td><strong>${escapeHtml(f.field_name)}</strong></td>
        <td><code>${escapeHtml(f.value || "—")}</code></td>
        <td>${statusPill(f.validation_status)}</td>
        <td>${escapeHtml(f.review_action)}</td>
        <td class="mono small">${escapeHtml(Array.isArray(f.bbox) ? `[${f.bbox.join(", ")}]` : "—")}</td>
      </tr>
    `).join("");
    const d = $("revRegistryDetail");
    d.innerHTML = `
      <div class="card-header-row">
        <h4>Record <code>${escapeHtml(doc.document_ref_id)}</code> (Owner: ${escapeHtml(doc.owner_username)})</h4>
        <button type="button" class="btn btn-ghost btn-xs" id="closeRegDetail">Close</button>
      </div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th>Field</th><th>Value (Masked)</th><th>Validation</th><th>Review Action</th><th>BBox</th></tr></thead><tbody>${rows}</tbody></table></div>
    `;
    d.classList.remove("hidden");
    $("closeRegDetail").addEventListener("click", () => d.classList.add("hidden"));
  }

  async function loadAuditLogs() {
    const docFilter = $("revAuditFilterDoc").value.trim();
    const q = new URLSearchParams({ limit: "100" });
    if (docFilter) q.set("document_id", docFilter);
    const resp = await apiFetch(`/audit-logs?${q.toString()}`);
    const tbody = $("revAuditTable").querySelector("tbody");
    tbody.innerHTML = "";
    (resp.events || []).forEach((ev) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${ev.id}</td>
        <td class="mono small">${escapeHtml(ev.created_at)}</td>
        <td class="mono small">${escapeHtml(ev.document_ref_id)}</td>
        <td><span class="status-pill pill-info">${escapeHtml(ev.action_type)}</span></td>
        <td>${escapeHtml(ev.actor_id)}</td>
        <td>${escapeHtml(ev.field_name || "—")}</td>
        <td><code>${escapeHtml(ev.before_value_masked || "—")}</code></td>
        <td><code>${escapeHtml(ev.after_value_masked || "—")}</code></td>
        <td class="small">${escapeHtml(JSON.stringify(ev.details || {}))}</td>
      `;
      tbody.appendChild(tr);
    });
  }

  async function loadAdminUsers() {
    if (!state.user || state.user.role !== "admin") return;
    const resp = await apiFetch("/admin/users");
    const tbody = $("admUsersTable").querySelector("tbody");
    tbody.innerHTML = "";
    (resp.users || []).forEach((u) => {
      const tr = document.createElement("tr");
      const canToggle = u.source === "database" && u.username !== state.user.username;
      tr.innerHTML = `
        <td><strong>${escapeHtml(u.username)}</strong></td>
        <td>${statusPill(u.role)}</td>
        <td>${escapeHtml(u.source)}</td>
        <td>${u.document_count}</td>
        <td>${u.is_active ? '<span class="status-pill pill-success">Active</span>' : '<span class="status-pill pill-danger">Disabled</span>'}</td>
        <td>${canToggle ? `<button type="button" class="btn btn-outline btn-xs">${u.is_active ? "Disable" : "Enable"}</button>` : "—"}</td>
      `;
      if (canToggle) {
        tr.querySelector("button").addEventListener("click", async () => {
          await apiFetch(`/admin/users/${encodeURIComponent(u.username)}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ is_active: !u.is_active }),
          });
          loadAdminUsers();
        });
      }
      tbody.appendChild(tr);
    });
  }

  // ---------------- Event Wiring ----------------
  document.addEventListener("DOMContentLoaded", () => {
    // Route initial path
    const p = window.location.pathname.replace(/\/+$/, "");
    if (p === "/customer") switchPortal("customer", false);
    else if (p === "/reviewer" || p === "/admin") switchPortal("reviewer", false);
    else switchPortal("demo", false);

    window.addEventListener("popstate", () => {
      const path = window.location.pathname.replace(/\/+$/, "");
      if (path === "/customer") switchPortal("customer", false);
      else if (path === "/reviewer" || path === "/admin") switchPortal("reviewer", false);
      else switchPortal("demo", false);
    });

    document.querySelectorAll("[data-portal]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        ev.preventDefault();
        switchPortal(el.dataset.portal);
      });
    });
    document.querySelectorAll("[data-goto]").forEach((el) => {
      el.addEventListener("click", () => switchPortal(el.dataset.goto));
    });

    $("globalSignOutBtn").addEventListener("click", async () => {
      try { await apiFetch("/auth/logout", { method: "POST" }); } catch {}
      clearSession();
    });

    $("publicThresholdRange").addEventListener("input", (e) => {
      $("publicThresholdLabel").textContent = Number(e.target.value).toFixed(2);
    });
    $("custThresholdRange").addEventListener("input", (e) => {
      $("custThresholdLabel").textContent = Number(e.target.value).toFixed(2);
    });
    $("runPublicDemoBtn").addEventListener("click", runPublicDemo);
    $("togglePublicJsonBtn").addEventListener("click", () => {
      $("publicRawJson").classList.toggle("hidden");
    });

    // Customer auth tabs
    document.querySelectorAll(".auth-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        document.querySelectorAll(".auth-tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        const isReg = tab.dataset.authMode === "register";
        $("customerLoginForm").classList.toggle("hidden", isReg);
        $("customerRegisterForm").classList.toggle("hidden", !isReg);
        $("customerAuthError").classList.add("hidden");
      });
    });

    $("customerLoginForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      $("customerAuthError").classList.add("hidden");
      try {
        const res = await apiFetch("/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: $("custLoginUser").value.trim(),
            password: $("custLoginPass").value,
          }),
        });
        saveSession(res.access_token, res.user);
      } catch (e) {
        $("customerAuthError").textContent = e.message;
        $("customerAuthError").classList.remove("hidden");
      }
    });

    $("customerRegisterForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      $("customerAuthError").classList.add("hidden");
      try {
        const res = await apiFetch("/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: $("custRegUser").value.trim(),
            display_name: $("custRegName").value.trim(),
            password: $("custRegPass").value,
          }),
        });
        saveSession(res.access_token, res.user);
      } catch (e) {
        $("customerAuthError").textContent = e.message;
        $("customerAuthError").classList.remove("hidden");
      }
    });

    // Customer dropzone
    const dropzone = $("custDropzone");
    const fileInput = $("custFileInput");
    fileInput.addEventListener("change", () => {
      const f = fileInput.files[0];
      $("custFileLabel").textContent = f ? `Selected: ${f.name} (${(f.size / 1024).toFixed(1)} KB)` : "Drag & drop a document here, or click to browse";
    });
    dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer.files.length) {
        fileInput.files = e.dataTransfer.files;
        const f = fileInput.files[0];
        $("custFileLabel").textContent = `Selected: ${f.name} (${(f.size / 1024).toFixed(1)} KB)`;
      }
    });
    $("customerUploadForm").addEventListener("submit", handleCustomerUpload);
    $("custRefreshBtn").addEventListener("click", loadCustomerDashboard);

    // Reviewer login & subtabs
    $("reviewerLoginForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      $("reviewerAuthError").classList.add("hidden");
      try {
        const res = await apiFetch("/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: $("revLoginUser").value.trim(),
            password: $("revLoginPass").value,
          }),
        });
        saveSession(res.access_token, res.user);
      } catch (e) {
        $("reviewerAuthError").textContent = e.message;
        $("reviewerAuthError").classList.remove("hidden");
      }
    });

    document.querySelectorAll("[data-rev-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-rev-tab]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const target = btn.dataset.revTab;
        document.querySelectorAll(".rev-tab-panel").forEach((p) => {
          p.classList.toggle("hidden", p.id !== `rev-tab-${target}`);
        });
        if (target === "overview") loadReviewerOverview();
        if (target === "queue") loadReviewQueue();
        if (target === "registry") loadRegistry();
        if (target === "audit") loadAuditLogs();
        if (target === "users") loadAdminUsers();
      });
    });

    $("revQueueSelect").addEventListener("change", (e) => renderSelectedQueueItem(Number(e.target.value)));
    $("revFieldSelect").addEventListener("change", () => {
      const idx = Number($("revQueueSelect").value || 0);
      const doc = state.revQueueItems[idx];
      if (doc) updateCurrentReviewFieldInfo(doc);
    });
    $("revRefreshQueueBtn").addEventListener("click", loadReviewQueue);
    $("revRefreshRegistryBtn").addEventListener("click", loadRegistry);
    $("revRefreshAuditBtn").addEventListener("click", loadAuditLogs);
    $("admRefreshUsersBtn").addEventListener("click", loadAdminUsers);

    $("revDecisionForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const idx = Number($("revQueueSelect").value || 0);
      const doc = state.revQueueItems[idx];
      if (!doc) return;
      const action = document.querySelector("input[name='revAction']:checked").value;
      const fb = $("revDecisionFeedback");
      try {
        const res = await apiFetch(`/documents/${encodeURIComponent(doc.document_ref_id)}/review`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            field_name: $("revFieldSelect").value,
            action,
            corrected_value: action === "corrected" ? $("revCorrectedValue").value.trim() : null,
            comment: $("revComment").value.trim(),
          }),
        });
        fb.innerHTML = `<div class="alert alert-success">${escapeHtml(res.message)} Document status: <strong>${escapeHtml(res.document.processing_status)}</strong></div>`;
        $("revCorrectedValue").value = "";
        $("revComment").value = "";
        await Promise.all([loadReviewQueue(), loadReviewerOverview()]);
      } catch (e) {
        fb.innerHTML = `<div class="alert alert-error">${escapeHtml(e.message)}</div>`;
      }
    });

    $("revUploadForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const file = $("revFileInput").files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      const params = new URLSearchParams({ languages: $("revLangSelect").value });
      const statusBox = $("revUploadStatus");
      statusBox.innerHTML = `<div class="loading-box"><div class="spinner"></div><span>Processing...</span></div>`;
      try {
        const res = await apiFetch(`/process?${params.toString()}`, { method: "POST", body: fd });
        const img = await fileToPreviewImage(file);
        if (img) {
          state.sessionPreviews[res.document.document_ref_id] = {
            img,
            sensitiveBboxes: res.sensitive_bboxes || [],
          };
        }
        statusBox.innerHTML = `<div class="alert alert-success">Processed <code>${escapeHtml(res.document.document_ref_id)}</code> — Status: <strong>${escapeHtml(res.document.processing_status)}</strong></div>`;
        await Promise.all([loadReviewerOverview(), loadReviewQueue()]);
      } catch (e) {
        statusBox.innerHTML = `<div class="alert alert-error">${escapeHtml(e.message)}</div>`;
      }
    });

    $("adminCreateUserForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const msgBox = $("adminCreateUserMsg");
      try {
        const created = await apiFetch("/admin/users", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: $("admNewUser").value.trim(),
            role: $("admNewRole").value,
            display_name: $("admNewDisplay").value.trim(),
            password: $("admNewPass").value,
          }),
        });
        msgBox.innerHTML = `<div class="alert alert-success">Created <strong>${escapeHtml(created.username)}</strong> (${escapeHtml(created.role)}).</div>`;
        $("adminCreateUserForm").reset();
        loadAdminUsers();
      } catch (e) {
        msgBox.innerHTML = `<div class="alert alert-error">${escapeHtml(e.message)}</div>`;
      }
    });

    updateSessionUI();
    loadHealthAndPublicCatalog();
  });
})();
