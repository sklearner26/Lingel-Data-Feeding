(() => {
  const COLUMNS_ORDER = [
    "Salutation",
    "Customer",
    "Address",
    "Mob. No.",
    "E-mail",
    "Sales Person",
    "Offer No.",
    "Dealer",
    "Remarks",
    "Date",
  ];

  const state = {
    workbookAvailable: false,
    stagingToken: null,
    addEntityKind: null,
    googleSheetUrl: "",
    map: null,
    marker: null,
    mapDebounceTimer: null,
    mapSearchCache: new Map(),
    mapResults: [],
    mapActiveIdx: -1,
    selectedLocation: null,
    addressVerification: null,
    originalTypedAddress: "",
    dataPage: 1,
    dataTotalPages: 1,
    dataSearchTimer: null,
  };

  // Elements
  const connStatus = document.getElementById("connStatus");
  const gsheetStatus = document.getElementById("gsheetStatus");
  const syncSheetBtn = document.getElementById("syncSheetBtn");
  const syncTimestampText = document.getElementById("syncTimestampText");
  const workbookMeta = document.getElementById("workbookMeta");
  const noWorkbookBanner = document.getElementById("noWorkbookBanner");
  const noWorkbookBannerTitle = document.getElementById("noWorkbookBannerTitle");
  const noWorkbookBannerMsg = document.getElementById("noWorkbookBannerMsg");
  const downloadExcelBtn = document.getElementById("downloadExcelBtn");
  const uploadExcelBtn = document.getElementById("uploadExcelBtn");
  const excelUploadInput = document.getElementById("excelUploadInput");

  // Navigation Tabs & Data Explorer
  const tabEntryBtn = document.getElementById("tabEntryBtn");
  const tabDataBtn = document.getElementById("tabDataBtn");
  const allDataCountBadge = document.getElementById("allDataCountBadge");
  const entryView = document.getElementById("entryView");
  const dataView = document.getElementById("dataView");
  const dataSearchInput = document.getElementById("dataSearchInput");
  const dataSourceFilter = document.getElementById("dataSourceFilter");
  const dataSheetFilter = document.getElementById("dataSheetFilter");
  const dataOrderFilter = document.getElementById("dataOrderFilter");
  const dataPageSize = document.getElementById("dataPageSize");
  const dataSummaryBar = document.getElementById("dataSummaryBar");
  const dataTableBody = document.getElementById("dataTableBody");
  const paginationInfo = document.getElementById("paginationInfo");
  const firstPageBtn = document.getElementById("firstPageBtn");
  const prevPageBtn = document.getElementById("prevPageBtn");
  const nextPageBtn = document.getElementById("nextPageBtn");
  const lastPageBtn = document.getElementById("lastPageBtn");
  const refreshDataViewBtn = document.getElementById("refreshDataViewBtn");

  const form = document.getElementById("quotationForm");
  const salutationSel = document.getElementById("salutation");
  const customerInput = document.getElementById("customer");
  const addressInput = document.getElementById("address");
  const mobileInput = document.getElementById("mobile");
  const emailInput = document.getElementById("email");
  const salesPersonHidden = document.getElementById("salesPerson");
  const dealerHidden = document.getElementById("dealer");
  const remarksInput = document.getElementById("remarks");
  const datePicker = document.getElementById("datePicker");
  const dateDisplayBadge = document.getElementById("dateDisplayBadge");

  const checkBtn = document.getElementById("checkBtn");
  const submitBtn = document.getElementById("submitBtn");
  const resetBtn = document.getElementById("resetBtn");

  const submissionBanner = document.getElementById("submissionBanner");
  const emptyResultsState = document.getElementById("emptyResultsState");
  const addressValidationPanel = document.getElementById("addressValidationPanel");
  const addressValidationBody = document.getElementById("addressValidationBody");
  const duplicatePanel = document.getElementById("duplicatePanel");
  const duplicateSummary = document.getElementById("duplicateSummary");
  const duplicateMatchesList = document.getElementById("duplicateMatchesList");
  const manualReviewBox = document.getElementById("manualReviewBox");
  const confirmManualReview = document.getElementById("confirmManualReview");
  const confirmSubmitBtn = document.getElementById("confirmSubmitBtn");

  // Upload modal
  const uploadModal = document.getElementById("uploadModal");
  const uploadPreviewBody = document.getElementById("uploadPreviewBody");
  const cancelUploadBtn = document.getElementById("cancelUploadBtn");
  const confirmUploadBtn = document.getElementById("confirmUploadBtn");

  // Add entity modal
  const addEntityModal = document.getElementById("addEntityModal");
  const addEntityTitle = document.getElementById("addEntityTitle");
  const addEntityLabel = document.getElementById("addEntityLabel");
  const newEntityInput = document.getElementById("newEntityInput");
  const addEntityError = document.getElementById("addEntityError");
  const cancelEntityBtn = document.getElementById("cancelEntityBtn");
  const saveEntityBtn = document.getElementById("saveEntityBtn");

  // Connect Google Sheet modal
  const connectSheetModal = document.getElementById("connectSheetModal");
  const gsUrlInput = document.getElementById("gsUrlInput");
  const gsCredFileInput = document.getElementById("gsCredFileInput");
  const gsCredJsonInput = document.getElementById("gsCredJsonInput");
  const gsConnectError = document.getElementById("gsConnectError");
  const cancelConnectSheetBtn = document.getElementById("cancelConnectSheetBtn");
  const saveConnectSheetBtn = document.getElementById("saveConnectSheetBtn");

  // Map elements
  const locateMapBtn = document.getElementById("locateMapBtn");
  const mapDrawer = document.getElementById("mapDrawer");
  const mapSearchInput = document.getElementById("mapSearchInput");
  const mapSpinner = document.getElementById("mapSpinner");
  const mapDropdown = document.getElementById("mapDropdown");
  const mapCorrectionNotice = document.getElementById("mapCorrectionNotice");
  const mapSearchBtn = document.getElementById("mapSearchBtn");
  const closeMapBtn = document.getElementById("closeMapBtn");
  const mapStatus = document.getElementById("mapStatus");
  const selectedLocationCard = document.getElementById("selectedLocationCard");
  const verifiedPinBanner = document.getElementById("verifiedPinBanner");

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function isoToDDMMYYYY(iso) {
    if (!iso || !iso.includes("-")) return "--";
    const [y, m, d] = iso.split("-");
    return `${d}-${m}-${y}`;
  }

  function setTodayDate() {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    datePicker.value = `${y}-${m}-${d}`;
    dateDisplayBadge.textContent = `${d}-${m}-${y}`;
  }

  datePicker.addEventListener("change", () => {
    dateDisplayBadge.textContent = isoToDDMMYYYY(datePicker.value);
  });

  function populateSelect(selectEl, items, placeholder, preserveValue = true) {
    const prev = preserveValue ? selectEl.value : "";
    selectEl.innerHTML = "";
    const opt0 = document.createElement("option");
    opt0.value = "";
    opt0.textContent = placeholder;
    selectEl.appendChild(opt0);

    for (const item of items) {
      const opt = document.createElement("option");
      opt.value = item;
      opt.textContent = item;
      selectEl.appendChild(opt);
    }
    if (prev && items.includes(prev)) {
      selectEl.value = prev;
    }
  }

  function createSearchableCombo({
    searchInput,
    hiddenInput,
    listEl,
    clearBtn,
    toggleBtn,
    entityLabel,
    emptyText,
  }) {
    let items = [];
    let filtered = [];
    let activeIndex = -1;
    let showingFullList = false;

    function updateClearBtn() {
      if (searchInput.value.length > 0 || hiddenInput.value) {
        clearBtn.classList.remove("hidden");
      } else {
        clearBtn.classList.add("hidden");
      }
    }

    function escapeRegex(str) {
      return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    }

    function highlightMatch(text, query) {
      const tokens = (query || "")
        .trim()
        .toLowerCase()
        .split(/\s+/)
        .filter(Boolean);
      if (tokens.length === 0) return escapeHtml(text);
      const pattern = new RegExp(`(${tokens.map(escapeRegex).join("|")})`, "gi");
      return escapeHtml(text).replace(pattern, "<mark>$1</mark>");
    }

    function filterItems(rawQuery) {
      if (!rawQuery || rawQuery.length === 0) return [];
      const q = rawQuery.trim().toLowerCase();
      // If user pressed spacebar first, immediately show names ready to select
      if (!q) return items.slice();

      const queryWords = q.split(/\s+/).filter(Boolean);
      const scored = [];

      for (const item of items) {
        const low = item.toLowerCase();
        const words = low.split(/[\s.,/()-]+/).filter(Boolean);

        let rank = 99;
        if (low.startsWith(q)) {
          rank = 1;
        } else if (words.some((w) => w.startsWith(q))) {
          rank = 2;
        } else if (
          queryWords.length > 1 &&
          queryWords.every((qw) => words.some((w) => w.startsWith(qw)) || low.includes(qw))
        ) {
          rank = 3;
        } else if (low.includes(q)) {
          rank = 4;
        }

        if (rank < 99) {
          scored.push({ item, rank });
        }
      }

      scored.sort((a, b) => a.rank - b.rank || a.item.localeCompare(b.item));
      return scored.map((entry) => entry.item);
    }

    function openList(forceAll = false) {
      showingFullList = forceAll;
      const raw = searchInput.value;
      if (!forceAll && raw.length === 0) {
        closeList();
        return;
      }
      filtered = forceAll ? items.slice() : filterItems(raw);
      if (forceAll && hiddenInput.value && filtered.includes(hiddenInput.value)) {
        activeIndex = filtered.indexOf(hiddenInput.value);
      } else {
        activeIndex = filtered.length > 0 ? 0 : -1;
      }
      renderList(forceAll ? "" : raw, forceAll);
      listEl.classList.remove("hidden");
      searchInput.setAttribute("aria-expanded", "true");
      toggleBtn.setAttribute("aria-expanded", "true");
    }

    function closeList() {
      showingFullList = false;
      listEl.classList.add("hidden");
      searchInput.setAttribute("aria-expanded", "false");
      toggleBtn.setAttribute("aria-expanded", "false");
      activeIndex = -1;
    }

    function renderList(query, isFull = false) {
      if (filtered.length === 0) {
        listEl.innerHTML = `<li class="combo-empty">${escapeHtml(emptyText)}</li>`;
        return;
      }
      const headerLabel = isFull
        ? `All ${entityLabel} (${filtered.length})`
        : `${filtered.length} matching ${entityLabel}`;
      const headerHtml = `<li class="combo-meta" aria-hidden="true">${escapeHtml(headerLabel)}</li>`;
      const optionsHtml = filtered
        .map((item, idx) => {
          const isSelected = item === hiddenInput.value;
          const isActive = idx === activeIndex;
          const cls = ["combo-option", isSelected ? "selected" : "", isActive ? "active" : ""]
            .filter(Boolean)
            .join(" ");
          return `<li class="${cls}" role="option" data-combo-idx="${idx}">${highlightMatch(item, query)}</li>`;
        })
        .join("");

      listEl.innerHTML = headerHtml + optionsHtml;

      const activeEl = listEl.querySelector(".combo-option.active");
      if (activeEl) {
        activeEl.scrollIntoView({ block: "nearest" });
      }
    }

    function selectValue(val) {
      hiddenInput.value = val || "";
      searchInput.value = val || "";
      updateClearBtn();
      closeList();
    }

    // Use mousedown so selection happens before input blur fires
    listEl.addEventListener("mousedown", (e) => {
      const li = e.target.closest("[data-combo-idx]");
      if (!li) return;
      e.preventDefault();
      const idx = Number(li.getAttribute("data-combo-idx"));
      if (filtered[idx] !== undefined) {
        selectValue(filtered[idx]);
      }
    });

    // Prevent input blur before toggle button handles click
    toggleBtn.addEventListener("mousedown", (e) => {
      e.preventDefault();
    });

    toggleBtn.addEventListener("click", () => {
      const isOpen = !listEl.classList.contains("hidden");
      if (isOpen && showingFullList) {
        closeList();
      } else {
        searchInput.focus();
        openList(true);
      }
    });

    searchInput.addEventListener("focus", () => {
      if (searchInput.value.length > 0 && searchInput.value !== hiddenInput.value) {
        openList(false);
      }
    });

    searchInput.addEventListener("input", () => {
      const typed = searchInput.value.trim();
      const exact = items.find((item) => item.toLowerCase() === typed.toLowerCase());
      hiddenInput.value = exact || "";
      updateClearBtn();
      if (searchInput.value.length > 0) {
        openList(false);
      } else {
        closeList();
      }
    });

    searchInput.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (listEl.classList.contains("hidden")) {
          openList(searchInput.value.length === 0);
        } else if (filtered.length > 0) {
          activeIndex = (activeIndex + 1) % filtered.length;
          renderList(showingFullList ? "" : searchInput.value, showingFullList);
        }
      } else if (e.key === "ArrowUp") {
        if (!listEl.classList.contains("hidden") && filtered.length > 0) {
          e.preventDefault();
          activeIndex = (activeIndex - 1 + filtered.length) % filtered.length;
          renderList(showingFullList ? "" : searchInput.value, showingFullList);
        }
      } else if (e.key === "Enter") {
        if (!listEl.classList.contains("hidden") && activeIndex >= 0 && filtered[activeIndex]) {
          e.preventDefault();
          selectValue(filtered[activeIndex]);
        }
      } else if (e.key === "Escape") {
        closeList();
      }
    });

    searchInput.addEventListener("blur", () => {
      setTimeout(() => {
        closeList();
        const typed = searchInput.value.trim();
        if (!typed) {
          hiddenInput.value = "";
          searchInput.value = "";
        } else {
          const exact = items.find((item) => item.toLowerCase() === typed.toLowerCase());
          if (exact) {
            hiddenInput.value = exact;
            searchInput.value = exact;
          }
        }
        updateClearBtn();
      }, 120);
    });

    clearBtn.addEventListener("click", () => {
      selectValue("");
      searchInput.focus();
    });

    return {
      setItems(newItems, preserve = true) {
        const prev = preserve ? hiddenInput.value : "";
        items = Array.isArray(newItems) ? newItems.slice() : [];
        if (prev && items.includes(prev)) {
          hiddenInput.value = prev;
          searchInput.value = prev;
        } else if (!preserve) {
          hiddenInput.value = "";
          searchInput.value = "";
        }
        updateClearBtn();
      },
      setValue(val) {
        selectValue(val || "");
      },
      getValue() {
        return hiddenInput.value;
      },
      getTypedText() {
        return searchInput.value.trim();
      },
    };
  }

  const salesPersonCombo = createSearchableCombo({
    searchInput: document.getElementById("salesPersonSearch"),
    hiddenInput: salesPersonHidden,
    listEl: document.getElementById("salesPersonList"),
    clearBtn: document.getElementById("salesPersonClear"),
    toggleBtn: document.getElementById("salesPersonToggle"),
    entityLabel: "Sales Persons",
    emptyText: "No matching Sales Person found — click '+ Add New' to add.",
  });

  const dealerCombo = createSearchableCombo({
    searchInput: document.getElementById("dealerSearch"),
    hiddenInput: dealerHidden,
    listEl: document.getElementById("dealerList"),
    clearBtn: document.getElementById("dealerClear"),
    toggleBtn: document.getElementById("dealerToggle"),
    entityLabel: "Dealers",
    emptyText: "No matching Dealer found — click '+ Add New' to add.",
  });

  function updateGoogleSheetPill(gs) {
    syncSheetBtn.classList.remove("hidden");
    gsheetStatus.classList.remove("hidden");
    if (gs && gs.spreadsheet_url) {
      state.googleSheetUrl = gs.spreadsheet_url;
    }
    if (!gs || !gs.configured) {
      gsheetStatus.className = "badge badge-neutral";
      gsheetStatus.textContent = "Google Sheet: Setup Needed";
      gsheetStatus.title = "Click 'Connect / Update Sheet' to connect Google Sheet credentials";
      syncTimestampText.textContent = "Google Sheet credentials not set yet";
      return;
    }
    if (gs.connected) {
      gsheetStatus.className = "badge badge-ok";
      const cacheTag = gs.from_local_cache ? " (Cached)" : "";
      gsheetStatus.textContent = `Google Sheet: ${gs.total_records.toLocaleString()} rows${cacheTag}`;
      const srcTag = gs.credential_source ? ` · Source: ${gs.credential_source}` : "";
      gsheetStatus.title = `${gs.spreadsheet_title || "Connected"}${srcTag}`;
      syncTimestampText.textContent = gs.synced_at_iso
        ? `Google Sheet synced: ${gs.synced_at_iso}`
        : "Google Sheet connected";
    } else {
      gsheetStatus.className = "badge badge-warn";
      gsheetStatus.textContent = "Google Sheet Offline";
      gsheetStatus.title = gs.error || "Could not reach Google Sheet";
      syncTimestampText.textContent = gs.error ? `Sheet error: ${gs.error}` : "";
    }
  }

  async function refreshStatus() {
    try {
      const res = await fetch("/api/status");
      const data = await res.json();
      state.workbookAvailable = Boolean(data.workbook_available);

      populateSelect(salutationSel, data.salutations || [], "-- Select --");
      if (!salutationSel.value && (data.salutations || []).includes("Mr.")) {
        salutationSel.value = "Mr.";
      }
      salesPersonCombo.setItems(data.sales_persons || []);
      dealerCombo.setItems(data.dealers || []);
      updateGoogleSheetPill(data.google_sheet);

      const gCount = data.google_sheet?.connected ? data.google_sheet.total_records : 0;
      const xCount = state.workbookAvailable ? data.total_scanned_records : 0;
      allDataCountBadge.textContent = Math.max(gCount, xCount).toLocaleString();

      if (state.workbookAvailable) {
        connStatus.className = "badge badge-ok";
        connStatus.textContent = "Excel Uploaded";
        workbookMeta.textContent = `${data.workbook_name} (${data.total_records.toLocaleString()} rows in ${data.primary_sheet})`;
        noWorkbookBanner.classList.add("hidden");
        downloadExcelBtn.classList.remove("hidden");
      } else {
        connStatus.className = "badge badge-neutral";
        connStatus.textContent = "No Excel Uploaded";
        workbookMeta.textContent = data.google_sheet?.connected
          ? "Auto-connected to Google Sheet"
          : "Upload an .xlsx workbook or connect Google Sheet";
        noWorkbookBanner.classList.remove("hidden");
        if (data.google_sheet?.connected) {
          noWorkbookBanner.className = "alert alert-info";
          noWorkbookBannerTitle.textContent = "Google Sheet Auto-Connected:";
          noWorkbookBannerMsg.innerHTML =
            "Duplicate detection is active using your synced Google Sheet cache. Click <strong>Upload Excel</strong> if you also want to save &amp; export new rows into an <code>.xlsx</code> file.";
        } else {
          noWorkbookBanner.className = "alert alert-warning";
          noWorkbookBannerTitle.textContent = "No Active Data Source:";
          noWorkbookBannerMsg.innerHTML =
            "Click <strong>Connect / Update Sheet</strong> or <strong>Upload Excel</strong> to begin.";
        }
        downloadExcelBtn.classList.add("hidden");
      }
    } catch (err) {
      connStatus.className = "badge badge-danger";
      connStatus.textContent = "Server Error";
      workbookMeta.textContent = err.message;
    }
  }

  function clearFieldErrors() {
    document.querySelectorAll(".field-error").forEach((el) => {
      el.textContent = "";
    });
  }

  function showFieldErrors(errors) {
    clearFieldErrors();
    for (const [k, msg] of Object.entries(errors || {})) {
      const el = document.getElementById(`err-${k}`);
      if (el) el.textContent = msg;
    }
  }

  function showBanner(type, html) {
    submissionBanner.className = `status-banner alert-${type}`;
    submissionBanner.innerHTML = html;
    submissionBanner.classList.remove("hidden");
  }

  function hideBanner() {
    submissionBanner.classList.add("hidden");
  }

  function getPayload(confirmReview = false) {
    return {
      salutation: salutationSel.value,
      customer: customerInput.value,
      address: addressInput.value,
      mobile: mobileInput.value,
      email: emailInput.value,
      sales_person: salesPersonCombo.getValue() || salesPersonCombo.getTypedText(),
      dealer: dealerCombo.getValue() || dealerCombo.getTypedText(),
      remarks: remarksInput.value,
      date: isoToDDMMYYYY(datePicker.value),
      confirm_manual_review: confirmReview,
      address_verification: state.addressVerification,
    };
  }

  function renderRecordTable(record) {
    const rowsHtml = COLUMNS_ORDER.map((col) => {
      const val = record[col];
      const disp = val ? escapeHtml(val) : '<span style="color:#94a3b8">Blank</span>';
      return `<tr><th>${escapeHtml(col)}</th><td>${disp}</td></tr>`;
    }).join("");
    return `<table class="record-table"><tbody>${rowsHtml}</tbody></table>`;
  }

  function renderAddressValidation(av) {
    if (!av) {
      addressValidationPanel.classList.add("hidden");
      return;
    }
    addressValidationPanel.classList.remove("hidden");

    const chips = [];
    if (av.detected_city) chips.push(`<span class="badge badge-ok">City: ${escapeHtml(av.detected_city)}</span>`);
    if (av.detected_state) chips.push(`<span class="badge badge-ok">State: ${escapeHtml(av.detected_state)}</span>`);
    if (av.detected_pin) {
      chips.push(
        `<span class="badge ${av.pin_valid ? "badge-ok" : "badge-danger"}">PIN: ${escapeHtml(av.detected_pin)}</span>`
      );
    }

    let html = `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px;">${chips.join("")}</div>`;

    if (av.missing_components && av.missing_components.length > 0) {
      html += `<p style="margin:4px 0;"><strong>Missing / Recommended Components:</strong> ${av.missing_components.map(escapeHtml).join(", ")}</p>`;
    }
    if (av.warnings && av.warnings.length > 0) {
      html += `<ul style="margin:4px 0 8px 18px;color:#92400e;">${av.warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul>`;
    }
    if (av.spelling_suggestions && av.spelling_suggestions.length > 0 && av.suggested_address) {
      const sugList = av.spelling_suggestions
        .map((s) => `<code>${escapeHtml(s.original)}</code> &rarr; <code>${escapeHtml(s.suggested)}</code> (${s.confidence}%)`)
        .join(", ");
      html += `
        <div class="alert alert-info" style="margin-top:8px;">
          <div><strong>Spelling Suggestion:</strong> ${sugList}</div>
          <div style="margin-top:4px;">Suggested: <em>${escapeHtml(av.suggested_address)}</em></div>
          <button type="button" id="applySuggestedAddrBtn" class="btn btn-secondary btn-sm" style="margin-top:6px;">
            Apply Suggested Correction
          </button>
        </div>
      `;
    }
    html += `<div style="font-size:11.5px;color:#64748b;">${escapeHtml(av.notice)}</div>`;
    addressValidationBody.innerHTML = html;

    const applyBtn = document.getElementById("applySuggestedAddrBtn");
    if (applyBtn) {
      applyBtn.addEventListener("click", () => {
        addressInput.value = av.suggested_address;
        runCheck();
      });
    }
  }

  function renderDuplicateCheck(dup) {
    if (!dup) {
      duplicatePanel.classList.add("hidden");
      return;
    }
    duplicatePanel.classList.remove("hidden");
    manualReviewBox.classList.add("hidden");
    confirmManualReview.checked = false;
    confirmSubmitBtn.disabled = true;

    let badgeHtml = `<span class="badge badge-ok">Clear</span>`;
    if (dup.status === "mobile_duplicate" || dup.status === "address_duplicate") {
      badgeHtml = `<span class="badge badge-danger">Duplicate Blocked</span>`;
    } else if (dup.status === "ownership_conflict") {
      badgeHtml = `<span class="badge badge-warn">Area Ownership Conflict</span>`;
    } else if (dup.status === "possible_duplicate") {
      badgeHtml = `<span class="badge badge-warn">Possible Duplicate / Variation</span>`;
    }

    duplicateSummary.innerHTML = `<div style="margin-bottom:8px;">${badgeHtml} <span style="margin-left:6px;">${escapeHtml(dup.summary)}</span></div>`;

    if (dup.requires_manual_review) {
      manualReviewBox.classList.remove("hidden");
    }

    const cards = [];

    for (const m of dup.mobile_matches || []) {
      cards.push(`
        <div class="match-card">
          <div class="match-card-head">
            <span>Mobile Match: ${escapeHtml(m.matched_mobile)}</span>
            <span>Sheet: ${escapeHtml(m.sheet_name)} | Excel Row #${m.row_number}</span>
          </div>
          ${renderRecordTable(m.record)}
        </div>
      `);
    }

    for (const a of dup.address_matches || []) {
      const label = a.same_sales_person
        ? "Address Duplicate (Same Sales Person)"
        : "Area Ownership Conflict (Different Sales Person)";
      cards.push(`
        <div class="match-card">
          <div class="match-card-head">
            <span>${label} — ${a.similarity_score}% Match</span>
            <span>Sheet: ${escapeHtml(a.sheet_name)} | Excel Row #${a.row_number}</span>
          </div>
          <div style="padding:8px 10px;font-size:12.5px;background:#fff;border-bottom:1px solid #edf0f5;">
            <strong>Existing Sales Person:</strong> ${escapeHtml(a.existing_sales_person)} |
            <strong>Submitted Sales Person:</strong> ${escapeHtml(a.submitted_sales_person)}
            ${a.matching_components && a.matching_components.length ? `<br/><strong>Matching Components:</strong> ${a.matching_components.map(escapeHtml).join(" | ")}` : ""}
          </div>
          ${renderRecordTable(a.record)}
        </div>
      `);
    }

    for (const s of dup.suspicious_matches || []) {
      cards.push(`
        <div class="match-card">
          <div class="match-card-head">
            <span>Flagged Variation: ${escapeHtml(s.reason)}</span>
            <span>Sheet: ${escapeHtml(s.sheet_name)} | Excel Row #${s.row_number}</span>
          </div>
          ${renderRecordTable(s.record)}
        </div>
      `);
    }

    duplicateMatchesList.innerHTML = cards.join("");
  }

  async function runCheck() {
    clearFieldErrors();
    hideBanner();
    checkBtn.disabled = true;
    try {
      const res = await fetch("/api/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(getPayload(false)),
      });
      const data = await res.json();
      emptyResultsState.classList.add("hidden");

      if (data.status === "workbook_unavailable") {
        showBanner("warning", `<strong>Workbook Unavailable:</strong> ${escapeHtml(data.message)}`);
        return;
      }

      showFieldErrors(data.field_errors);
      renderAddressValidation(data.address_validation);
      renderDuplicateCheck(data.duplicate_check);

      if (Object.keys(data.field_errors || {}).length > 0) {
        if (data.field_errors.mobile) {
          showBanner("danger", `<strong>Invalid Mobile:</strong> ${escapeHtml(data.field_errors.mobile)}`);
        } else if (data.field_errors.address) {
          showBanner("danger", `<strong>Invalid Address:</strong> ${escapeHtml(data.field_errors.address)}`);
        } else {
          showBanner("danger", "<strong>Validation Error:</strong> Please correct the highlighted fields.");
        }
      } else if (data.duplicate_check?.status === "mobile_duplicate" || data.duplicate_check?.status === "address_duplicate") {
        showBanner("danger", `<strong>Duplicate Blocked:</strong> ${escapeHtml(data.duplicate_check.summary)}`);
      } else if (data.duplicate_check?.status === "ownership_conflict") {
        showBanner("warning", `<strong>Ownership Conflict:</strong> ${escapeHtml(data.duplicate_check.summary)}`);
      } else if (data.duplicate_check?.status === "possible_duplicate") {
        showBanner("warning", `<strong>Manual Review Required:</strong> ${escapeHtml(data.duplicate_check.summary)}`);
      } else {
        showBanner("success", "<strong>Ready to Save:</strong> Validation passed and no duplicates were found.");
      }
    } catch (err) {
      showBanner("danger", `<strong>Check Failed:</strong> ${escapeHtml(err.message)}`);
    } finally {
      checkBtn.disabled = false;
    }
  }

  async function submitRecord(confirmReview = false) {
    clearFieldErrors();
    hideBanner();
    submitBtn.disabled = true;
    confirmSubmitBtn.disabled = true;
    try {
      const res = await fetch("/api/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(getPayload(confirmReview)),
      });
      const data = await res.json();
      emptyResultsState.classList.add("hidden");
      showFieldErrors(data.field_errors);
      renderAddressValidation(data.address_validation);
      renderDuplicateCheck(data.duplicate_check);

      if (data.ok && data.status === "inserted") {
        const locNote = data.verified_location
          ? ` | Location saved (${data.verified_location.latitude}, ${data.verified_location.longitude})`
          : "";
        showBanner(
          "success",
          `<strong>Record Successfully Added:</strong> ${escapeHtml(data.message)} (Backup: <code>${escapeHtml(data.backup_created)}</code>${escapeHtml(locNote)})`
        );
        await refreshStatus();
      } else if (data.status === "workbook_unavailable") {
        showBanner("warning", `<strong>Workbook Unavailable:</strong> ${escapeHtml(data.message)}`);
      } else if (data.status === "file_write_failure") {
        showBanner("danger", `<strong>File Write Failure:</strong> ${escapeHtml(data.message)}`);
      } else if (data.status === "ownership_conflict" || data.status === "possible_duplicate") {
        showBanner("warning", `<strong>Review Required:</strong> ${escapeHtml(data.message)}`);
      } else {
        showBanner("danger", `<strong>Submission Blocked:</strong> ${escapeHtml(data.message || "Check validation errors.")}`);
      }
    } catch (err) {
      showBanner("danger", `<strong>Submission Error:</strong> ${escapeHtml(err.message)}`);
    } finally {
      submitBtn.disabled = false;
      confirmSubmitBtn.disabled = !confirmManualReview.checked;
    }
  }

  checkBtn.addEventListener("click", runCheck);
  submitBtn.addEventListener("click", () => {
    submitRecord(false);
  });

  // Never trigger Save Record on Enter key inside any input/field
  form.addEventListener("submit", (e) => {
    e.preventDefault();
  });
  form.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.tagName !== "TEXTAREA") {
      e.preventDefault();
    }
  });

  function openConnectSheetModal() {
    gsUrlInput.value = state.googleSheetUrl || "";
    gsCredFileInput.value = "";
    gsCredJsonInput.value = "";
    gsConnectError.textContent = "";
    connectSheetModal.classList.remove("hidden");
  }

  cancelConnectSheetBtn.addEventListener("click", () => {
    connectSheetModal.classList.add("hidden");
  });

  saveConnectSheetBtn.addEventListener("click", async () => {
    gsConnectError.textContent = "";
    const file = gsCredFileInput.files?.[0];
    const jsonText = gsCredJsonInput.value.trim();
    if (!file && !jsonText) {
      gsConnectError.textContent = "Please upload your credential .json file or paste the JSON text.";
      return;
    }
    saveConnectSheetBtn.disabled = true;
    saveConnectSheetBtn.textContent = "Connecting...";
    try {
      const fd = new FormData();
      fd.append("sheet_url", gsUrlInput.value.trim());
      if (file) {
        fd.append("credentials_file", file);
      } else {
        fd.append("credentials_json", jsonText);
      }
      const res = await fetch("/api/sheets/connect", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) {
        gsConnectError.textContent = data.detail || "Failed to connect Google Sheet.";
        return;
      }
      connectSheetModal.classList.add("hidden");
      updateGoogleSheetPill(data.google_sheet);
      await refreshStatus();
      showBanner(
        data.google_sheet?.connected ? "success" : "warning",
        data.google_sheet?.connected
          ? `<strong>Google Sheet Connected &amp; Cached:</strong> Loaded ${data.google_sheet.total_records.toLocaleString()} records into local cache.`
          : `<strong>Connection Issue:</strong> ${escapeHtml(data.google_sheet?.error || "Could not fetch sheet.")}`
      );
      if (!dataView.classList.contains("hidden")) {
        loadRecordsTable(1);
      }
    } catch (err) {
      gsConnectError.textContent = err.message;
    } finally {
      saveConnectSheetBtn.disabled = false;
      saveConnectSheetBtn.textContent = "Connect & Cache Data";
    }
  });

  syncSheetBtn.addEventListener("click", async () => {
    syncSheetBtn.disabled = true;
    const origText = syncSheetBtn.textContent;
    syncSheetBtn.textContent = "Updating Cache...";
    try {
      const res = await fetch("/api/sheets/refresh", { method: "POST" });
      const data = await res.json();
      if (data.needs_credentials) {
        openConnectSheetModal();
        return;
      }
      if (res.ok && data.google_sheet) {
        updateGoogleSheetPill(data.google_sheet);
        allDataCountBadge.textContent = data.google_sheet.total_records.toLocaleString();
        showBanner(
          data.google_sheet.connected ? "success" : "warning",
          data.google_sheet.connected
            ? `<strong>Google Sheet Connected &amp; Cached:</strong> Fetched ${data.google_sheet.total_records.toLocaleString()} records into local cache.`
            : `<strong>Google Sheet Offline:</strong> ${escapeHtml(data.google_sheet.error || "Could not refresh.")}`
        );
        if (!dataView.classList.contains("hidden")) {
          loadRecordsTable(1);
        }
      }
    } catch (err) {
      showBanner("warning", `<strong>Google Sheet Sync Failed:</strong> ${escapeHtml(err.message)}`);
    } finally {
      syncSheetBtn.disabled = false;
      syncSheetBtn.textContent = origText;
    }
  });

  confirmManualReview.addEventListener("change", () => {
    confirmSubmitBtn.disabled = !confirmManualReview.checked;
  });

  confirmSubmitBtn.addEventListener("click", () => {
    if (confirmManualReview.checked) {
      submitRecord(true);
    }
  });

  resetBtn.addEventListener("click", () => {
    form.reset();
    salesPersonCombo.setValue("");
    dealerCombo.setValue("");
    clearFieldErrors();
    hideBanner();
    setTodayDate();
    if (Array.from(salutationSel.options).some((o) => o.value === "Mr.")) {
      salutationSel.value = "Mr.";
    }
    clearAddressVerification();
    addressValidationPanel.classList.add("hidden");
    duplicatePanel.classList.add("hidden");
    emptyResultsState.classList.remove("hidden");
  });

  // Excel Upload & Confirmation
  uploadExcelBtn.addEventListener("click", () => {
    excelUploadInput.value = "";
    excelUploadInput.click();
  });

  excelUploadInput.addEventListener("change", async () => {
    const file = excelUploadInput.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);

    uploadPreviewBody.innerHTML = "Inspecting Excel workbook...";
    confirmUploadBtn.disabled = true;
    uploadModal.classList.remove("hidden");

    try {
      const res = await fetch("/api/upload/inspect", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) {
        uploadPreviewBody.innerHTML = `<div class="alert alert-danger">${escapeHtml(data.detail || "Invalid workbook")}</div>`;
        return;
      }

      state.stagingToken = data.staging_token;
      confirmUploadBtn.disabled = false;

      const replaceWarn = data.will_replace_existing
        ? `<div class="alert alert-warning">Confirming will replace the active workbook (<code>${escapeHtml(data.existing_filename)}</code>). A safety backup will be created automatically.</div>`
        : "";

      uploadPreviewBody.innerHTML = `
        ${replaceWarn}
        <p><strong>File:</strong> ${escapeHtml(data.filename)}</p>
        <p><strong>Primary Worksheet:</strong> ${escapeHtml(data.primary_sheet)} (${data.record_count.toLocaleString()} records; ${data.total_scanned_records.toLocaleString()} total across sheets)</p>
        <p><strong>Detected Headers:</strong> ${data.detected_headers.map((h) => `<code>${escapeHtml(h || "(Blank)")}</code>`).join(", ")}</p>
        <p><strong>Sales Persons (${data.sales_persons.length}):</strong></p>
        <div class="pill-list">${data.sales_persons.map((s) => `<span class="pill-item">${escapeHtml(s)}</span>`).join("")}</div>
        <p style="margin-top:10px;"><strong>Dealers (${data.dealers.length}):</strong></p>
        <div class="pill-list">${data.dealers.map((d) => `<span class="pill-item">${escapeHtml(d)}</span>`).join("")}</div>
      `;
    } catch (err) {
      uploadPreviewBody.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
    }
  });

  cancelUploadBtn.addEventListener("click", () => {
    state.stagingToken = null;
    uploadModal.classList.add("hidden");
  });

  confirmUploadBtn.addEventListener("click", async () => {
    if (!state.stagingToken) return;
    confirmUploadBtn.disabled = true;
    try {
      const res = await fetch("/api/upload/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ staging_token: state.stagingToken }),
      });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || "Failed to activate workbook.");
        return;
      }
      uploadModal.classList.add("hidden");
      state.stagingToken = null;
      await refreshStatus();
      showBanner("success", `<strong>Workbook Activated:</strong> ${escapeHtml(data.message)}`);
    } finally {
      confirmUploadBtn.disabled = false;
    }
  });

  // Add New Sales Person / Dealer Modal
  document.querySelectorAll("[data-add-entity]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.addEntityKind = btn.getAttribute("data-add-entity");
      const label = state.addEntityKind === "sales_person" ? "New Sales Person Name" : "New Dealer Name";
      addEntityTitle.textContent = `Add ${label}`;
      addEntityLabel.textContent = label;
      const prefill =
        state.addEntityKind === "sales_person"
          ? (salesPersonCombo.getValue() ? "" : salesPersonCombo.getTypedText())
          : (dealerCombo.getValue() ? "" : dealerCombo.getTypedText());
      newEntityInput.value = prefill;
      addEntityError.textContent = "";
      addEntityModal.classList.remove("hidden");
      newEntityInput.focus();
    });
  });

  cancelEntityBtn.addEventListener("click", () => {
    addEntityModal.classList.add("hidden");
  });

  saveEntityBtn.addEventListener("click", async () => {
    addEntityError.textContent = "";
    const name = newEntityInput.value.trim();
    if (!name) {
      addEntityError.textContent = "Please enter a name.";
      return;
    }
    try {
      const res = await fetch("/api/catalog/add", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: state.addEntityKind, name }),
      });
      const data = await res.json();
      if (!res.ok) {
        addEntityError.textContent = data.detail || "Could not add entry.";
        return;
      }
      salesPersonCombo.setItems(data.sales_persons);
      dealerCombo.setItems(data.dealers);
      if (state.addEntityKind === "sales_person") {
        salesPersonCombo.setValue(data.added);
      } else {
        dealerCombo.setValue(data.added);
      }
      addEntityModal.classList.add("hidden");
    } catch (err) {
      addEntityError.textContent = err.message;
    }
  });

  // Interactive Photon + Leaflet Address Verification
  function clearAddressVerification() {
    state.selectedLocation = null;
    state.addressVerification = null;
    state.originalTypedAddress = "";
    selectedLocationCard.classList.add("hidden");
    selectedLocationCard.innerHTML = "";
    verifiedPinBanner.classList.add("hidden");
    verifiedPinBanner.innerHTML = "";
  }

  function updateVerifiedPinBanner() {
    const av = state.addressVerification;
    if (!av || av.latitude == null || av.longitude == null) {
      verifiedPinBanner.classList.add("hidden");
      verifiedPinBanner.innerHTML = "";
      return;
    }
    const adjNote = av.pin_adjusted ? " (Pin adjusted)" : "";
    verifiedPinBanner.classList.remove("hidden");
    verifiedPinBanner.innerHTML = `
      <span>
        <strong>Verified Coordinates${adjNote}:</strong> ${Number(av.latitude).toFixed(5)}, ${Number(av.longitude).toFixed(5)}
        ${av.location_details?.city ? `· ${escapeHtml(av.location_details.city)}` : ""}
        ${av.location_details?.postcode ? `(${escapeHtml(av.location_details.postcode)})` : ""}
      </span>
      <button type="button" id="clearPinBtn" class="btn-link">Clear Pin</button>
    `;
    const clearPinBtn = document.getElementById("clearPinBtn");
    if (clearPinBtn) {
      clearPinBtn.addEventListener("click", clearAddressVerification);
    }
  }

  function ensureMapInitialized() {
    if (state.map || typeof L === "undefined") return;
    state.map = L.map("leafletMap").setView([22.9734, 78.6569], 5);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(state.map);

    state.map.on("click", async (e) => {
      await handleManualPinAdjustment(e.latlng.lat, e.latlng.lng);
    });
  }

  async function handleManualPinAdjustment(lat, lon) {
    placeMarker(lat, lon, 16, "Resolving adjusted pin...");
    mapStatus.textContent = "Resolving adjusted pin location via Photon...";
    mapSpinner.classList.remove("hidden");
    try {
      const res = await fetch(`/api/geocode/reverse?lat=${lat}&lon=${lon}`);
      const data = await res.json();
      if (data.result) {
        selectLocationItem(data.result, true);
        mapStatus.textContent = data.message;
      } else {
        const fallbackLoc = {
          lat: Number(lat.toFixed(6)),
          lon: Number(lon.toFixed(6)),
          zoom: 16,
          formatted_address: addressInput.value.trim(),
          display_name: `Pinned Coordinates (${lat.toFixed(5)}, ${lon.toFixed(5)})`,
          accuracy: "Manual Map Pin",
          city: "",
          district: "",
          state: "",
          postcode: "",
          location_details: { pin_only: true },
        };
        selectLocationItem(fallbackLoc, true);
        mapStatus.textContent = data.message || "Manual coordinates attached.";
      }
    } catch (err) {
      mapStatus.textContent = `Could not reverse-geocode pin (${err.message}); offline validation still works.`;
    } finally {
      mapSpinner.classList.add("hidden");
    }
  }

  function placeMarker(lat, lon, zoom = 15, popupText = "") {
    if (!state.map) return;
    if (state.marker) {
      state.marker.setLatLng([lat, lon]);
    } else {
      state.marker = L.marker([lat, lon], { draggable: true }).addTo(state.map);
      state.marker.on("dragend", async () => {
        const pos = state.marker.getLatLng();
        await handleManualPinAdjustment(pos.lat, pos.lng);
      });
    }
    if (popupText) {
      state.marker.bindPopup(escapeHtml(popupText)).openPopup();
    }
    state.map.setView([lat, lon], zoom);
  }

  function selectLocationItem(item, pinAdjusted = false) {
    if (!state.originalTypedAddress && addressInput.value.trim()) {
      state.originalTypedAddress = addressInput.value.trim();
    }
    state.selectedLocation = item;
    state.addressVerification = {
      original_address: state.originalTypedAddress || addressInput.value.trim(),
      standardized_address: item.formatted_address || addressInput.value.trim(),
      latitude: item.lat,
      longitude: item.lon,
      pin_adjusted: pinAdjusted,
      location_details: item.location_details || {
        city: item.city || "",
        district: item.district || "",
        state: item.state || "",
        postcode: item.postcode || "",
        accuracy: item.accuracy || "",
      },
    };
    placeMarker(item.lat, item.lon, item.zoom || 15, item.formatted_address || `${item.lat}, ${item.lon}`);
    closeMapDropdown();
    renderSelectedLocationCard(item, pinAdjusted);
    updateVerifiedPinBanner();
  }

  function renderSelectedLocationCard(item, pinAdjusted) {
    const orig = state.originalTypedAddress || addressInput.value.trim();
    const badges = [
      `<span class="badge badge-neutral">${escapeHtml(item.accuracy || "Verified Location")}</span>`,
      pinAdjusted ? `<span class="badge badge-warn">Pin Adjusted</span>` : "",
      item.city ? `<span class="badge badge-ok">${escapeHtml(item.city)}</span>` : "",
      item.state ? `<span class="badge badge-ok">${escapeHtml(item.state)}</span>` : "",
      item.postcode ? `<span class="badge badge-ok">PIN: ${escapeHtml(item.postcode)}</span>` : "",
    ]
      .filter(Boolean)
      .join(" ");

    selectedLocationCard.classList.remove("hidden");
    selectedLocationCard.innerHTML = `
      <div class="selected-loc-head">
        <div style="display:flex;flex-wrap:wrap;gap:6px;">${badges}</div>
        <span class="meta-text">${Number(item.lat).toFixed(5)}, ${Number(item.lon).toFixed(5)}</span>
      </div>
      ${orig ? `<div style="margin-bottom:4px;"><strong>Original Entered:</strong> ${escapeHtml(orig)}</div>` : ""}
      <div><strong>Standardized Address:</strong> ${escapeHtml(item.formatted_address || "Not available")}</div>
      <div style="font-size:11.5px;color:#64748b;margin-top:4px;">
        Drag the map pin or click anywhere on the map to adjust the exact location.
      </div>
      <div class="selected-loc-actions">
        ${
          item.formatted_address
            ? `<button type="button" id="applyStdAddrBtn" class="btn btn-primary btn-sm">Apply Standardized Address</button>`
            : ""
        }
        <button type="button" id="keepOrigPinBtn" class="btn btn-secondary btn-sm">Keep Original + Save Coordinates</button>
      </div>
    `;

    const applyBtn = document.getElementById("applyStdAddrBtn");
    if (applyBtn) {
      applyBtn.addEventListener("click", () => {
        if (!state.originalTypedAddress && addressInput.value.trim()) {
          state.originalTypedAddress = addressInput.value.trim();
        }
        addressInput.value = item.formatted_address;
        if (state.addressVerification) {
          state.addressVerification.original_address = state.originalTypedAddress;
          state.addressVerification.standardized_address = item.formatted_address;
        }
        updateVerifiedPinBanner();
        runCheck();
      });
    }

    const keepBtn = document.getElementById("keepOrigPinBtn");
    if (keepBtn) {
      keepBtn.addEventListener("click", () => {
        if (state.addressVerification) {
          state.addressVerification.original_address = addressInput.value.trim();
        }
        updateVerifiedPinBanner();
        runCheck();
      });
    }
  }

  function closeMapDropdown() {
    mapDropdown.classList.add("hidden");
    mapSearchInput.setAttribute("aria-expanded", "false");
    state.mapActiveIdx = -1;
  }

  function renderMapDropdown(results) {
    state.mapResults = results || [];
    if (state.mapResults.length === 0) {
      mapDropdown.innerHTML = `<li class="combo-empty">No matching location found in India — try adding city or PIN.</li>`;
      mapDropdown.classList.remove("hidden");
      mapSearchInput.setAttribute("aria-expanded", "true");
      return;
    }

    state.mapActiveIdx = 0;
    const header = `<li class="combo-meta" aria-hidden="true">Top ${state.mapResults.length} OpenStreetMap Photon Matches</li>`;
    const rows = state.mapResults
      .map(
        (r, idx) => `
      <li class="combo-option ${idx === state.mapActiveIdx ? "active" : ""}" role="option" data-map-idx="${idx}">
        <div style="display:flex;justify-content:space-between;gap:8px;align-items:center;">
          <strong>${escapeHtml(r.formatted_address)}</strong>
          <span class="badge badge-neutral" style="flex-shrink:0;">${escapeHtml(r.accuracy)}</span>
        </div>
        <div class="map-option-sub">${Number(r.lat).toFixed(4)}, ${Number(r.lon).toFixed(4)}${r.postcode ? ` · PIN ${escapeHtml(r.postcode)}` : ""}</div>
      </li>
    `
      )
      .join("");
    mapDropdown.innerHTML = header + rows;
    mapDropdown.classList.remove("hidden");
    mapSearchInput.setAttribute("aria-expanded", "true");
  }

  mapDropdown.addEventListener("mousedown", (e) => {
    const li = e.target.closest("[data-map-idx]");
    if (!li) return;
    e.preventDefault();
    const idx = Number(li.getAttribute("data-map-idx"));
    if (state.mapResults[idx]) {
      selectLocationItem(state.mapResults[idx], false);
    }
  });

  async function searchMap(autoSelectFirst = false) {
    const q = mapSearchInput.value.trim();
    if (q.length < 2) {
      closeMapDropdown();
      mapStatus.textContent = "Type at least 2 characters to search Indian addresses.";
      return;
    }

    const cacheKey = q.toLowerCase();
    let data = state.mapSearchCache.get(cacheKey);
    if (!data) {
      mapSpinner.classList.remove("hidden");
      mapStatus.textContent = "Searching OpenStreetMap Photon...";
      try {
        const res = await fetch(`/api/geocode/search?q=${encodeURIComponent(q)}`);
        data = await res.json();
        if (data.online) {
          state.mapSearchCache.set(cacheKey, data);
        }
      } catch (err) {
        mapSpinner.classList.add("hidden");
        mapStatus.textContent = `Map search failed (${err.message}). Core offline validation remains available.`;
        return;
      } finally {
        mapSpinner.classList.add("hidden");
      }
    }

    if (data.corrections && data.corrections.length > 0) {
      mapCorrectionNotice.classList.remove("hidden");
      mapCorrectionNotice.innerHTML =
        `<strong>Auto-corrected search:</strong> ` +
        data.corrections
          .map((c) => `<code>${escapeHtml(c.original)}</code> &rarr; <code>${escapeHtml(c.suggested)}</code>`)
          .join(", ") +
        ` &nbsp;(Query: <em>${escapeHtml(data.corrected_query)}</em>)`;
    } else {
      mapCorrectionNotice.classList.add("hidden");
    }

    mapStatus.textContent = data.message || "";
    const results = data.results || [];
    renderMapDropdown(results);
    if (autoSelectFirst && results.length > 0) {
      selectLocationItem(results[0], false);
    }
  }

  locateMapBtn.addEventListener("click", () => {
    mapDrawer.classList.toggle("hidden");
    if (!mapDrawer.classList.contains("hidden")) {
      if (typeof L === "undefined") {
        mapStatus.textContent = "Map library could not load (offline mode). Offline address validation still works.";
      } else {
        ensureMapInitialized();
        setTimeout(() => state.map && state.map.invalidateSize(), 100);
      }
      const currentAddr = addressInput.value.trim();
      if (currentAddr) {
        if (!state.originalTypedAddress) {
          state.originalTypedAddress = currentAddr;
        }
        mapSearchInput.value = currentAddr;
        searchMap(true);
      }
      mapSearchInput.focus();
    }
  });

  closeMapBtn.addEventListener("click", () => {
    closeMapDropdown();
    mapDrawer.classList.add("hidden");
  });

  mapSearchBtn.addEventListener("click", () => searchMap(false));

  mapSearchInput.addEventListener("input", () => {
    clearTimeout(state.mapDebounceTimer);
    const val = mapSearchInput.value.trim();
    if (val.length < 2) {
      closeMapDropdown();
      return;
    }
    state.mapDebounceTimer = setTimeout(() => searchMap(false), 350);
  });

  mapSearchInput.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") {
      if (!mapDropdown.classList.contains("hidden") && state.mapResults.length > 0) {
        e.preventDefault();
        state.mapActiveIdx = (state.mapActiveIdx + 1) % state.mapResults.length;
        renderMapDropdown(state.mapResults);
      }
    } else if (e.key === "ArrowUp") {
      if (!mapDropdown.classList.contains("hidden") && state.mapResults.length > 0) {
        e.preventDefault();
        state.mapActiveIdx = (state.mapActiveIdx - 1 + state.mapResults.length) % state.mapResults.length;
        renderMapDropdown(state.mapResults);
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (!mapDropdown.classList.contains("hidden") && state.mapActiveIdx >= 0 && state.mapResults[state.mapActiveIdx]) {
        selectLocationItem(state.mapResults[state.mapActiveIdx], false);
      } else {
        searchMap(false);
      }
    } else if (e.key === "Escape") {
      closeMapDropdown();
    }
  });

  mapSearchInput.addEventListener("blur", () => {
    setTimeout(closeMapDropdown, 150);
  });

  // Navigation Tabs & View All Data Explorer
  function switchTab(tab) {
    if (tab === "data") {
      tabEntryBtn.classList.remove("active");
      tabEntryBtn.setAttribute("aria-selected", "false");
      tabDataBtn.classList.add("active");
      tabDataBtn.setAttribute("aria-selected", "true");
      entryView.classList.add("hidden");
      dataView.classList.remove("hidden");
      loadRecordsTable(state.dataPage);
    } else {
      tabDataBtn.classList.remove("active");
      tabDataBtn.setAttribute("aria-selected", "false");
      tabEntryBtn.classList.add("active");
      tabEntryBtn.setAttribute("aria-selected", "true");
      dataView.classList.add("hidden");
      entryView.classList.remove("hidden");
    }
  }

  tabEntryBtn.addEventListener("click", () => switchTab("entry"));
  tabDataBtn.addEventListener("click", () => switchTab("data"));

  async function loadRecordsTable(page = 1) {
    state.dataPage = page;
    dataSummaryBar.textContent = "Loading records...";
    const params = new URLSearchParams({
      search: dataSearchInput.value.trim(),
      source: dataSourceFilter.value,
      sheet: dataSheetFilter.value,
      order: dataOrderFilter.value,
      page: String(page),
      page_size: dataPageSize.value,
    });
    try {
      const res = await fetch(`/api/records?${params.toString()}`);
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data?.detail || `HTTP ${res.status}`);
      }
      const total = Number(data.total ?? 0);
      const totalAll = Number(data.total_all ?? 0);
      const curPage = Number(data.page ?? 1);
      const pageSize = Number(data.page_size ?? 50);
      state.dataTotalPages = Number(data.total_pages ?? 1);
      allDataCountBadge.textContent = totalAll.toLocaleString();

      // Populate sheet filter once if needed
      const currentSheetVal = dataSheetFilter.value;
      const existingOpts = Array.from(dataSheetFilter.options).map((o) => o.value);
      const nextOpts = [""].concat(data.sheets || []);
      if (JSON.stringify(existingOpts) !== JSON.stringify(nextOpts)) {
        dataSheetFilter.innerHTML = '<option value="">All Worksheets</option>';
        for (const s of data.sheets || []) {
          const opt = document.createElement("option");
          opt.value = s;
          opt.textContent = s;
          dataSheetFilter.appendChild(opt);
        }
        if (nextOpts.includes(currentSheetVal)) {
          dataSheetFilter.value = currentSheetVal;
        }
      }

      if (total === 0) {
        dataSummaryBar.textContent = `0 matching records (out of ${totalAll.toLocaleString()} total cached records)`;
        dataTableBody.innerHTML = `<tr><td colspan="13" style="text-align:center;padding:24px;color:#64748b;">No records match your current search/filters.</td></tr>`;
      } else {
        const startRow = (curPage - 1) * pageSize + 1;
        const endRow = Math.min(curPage * pageSize, total);
        dataSummaryBar.textContent = `Showing ${startRow.toLocaleString()}–${endRow.toLocaleString()} of ${total.toLocaleString()} matching records (${totalAll.toLocaleString()} total cached)`;
        dataTableBody.innerHTML = (data.items || [])
          .map((item) => {
            const r = item.record || {};
            const srcClass = item.source === "Google Sheet" ? "source-gs" : "source-xl";
            return `
              <tr>
                <td><strong>${item.row_number}</strong></td>
                <td><span class="source-pill ${srcClass}">${escapeHtml(item.source)}</span></td>
                <td>${escapeHtml(item.sheet_name)}</td>
                <td>${escapeHtml(r["Salutation"])}</td>
                <td><strong>${escapeHtml(r["Customer"])}</strong></td>
                <td>${escapeHtml(r["Address"])}</td>
                <td>${escapeHtml(r["Mob. No."])}</td>
                <td>${escapeHtml(r["E-mail"])}</td>
                <td>${escapeHtml(r["Sales Person"])}</td>
                <td>${escapeHtml(r["Offer No."])}</td>
                <td>${escapeHtml(r["Dealer"])}</td>
                <td>${escapeHtml(r["Remarks"])}</td>
                <td style="white-space:nowrap;">${escapeHtml(r["Date"])}</td>
              </tr>
            `;
          })
          .join("");
      }

      paginationInfo.textContent = `Page ${curPage} of ${state.dataTotalPages}`;
      firstPageBtn.disabled = curPage <= 1;
      prevPageBtn.disabled = curPage <= 1;
      nextPageBtn.disabled = curPage >= state.dataTotalPages;
      lastPageBtn.disabled = curPage >= state.dataTotalPages;
    } catch (err) {
      dataSummaryBar.textContent = `Failed to load records: ${err.message}`;
    }
  }

  dataSearchInput.addEventListener("input", () => {
    clearTimeout(state.dataSearchTimer);
    state.dataSearchTimer = setTimeout(() => loadRecordsTable(1), 220);
  });
  dataSourceFilter.addEventListener("change", () => loadRecordsTable(1));
  dataSheetFilter.addEventListener("change", () => loadRecordsTable(1));
  dataOrderFilter.addEventListener("change", () => loadRecordsTable(1));
  dataPageSize.addEventListener("change", () => loadRecordsTable(1));
  refreshDataViewBtn.addEventListener("click", () => loadRecordsTable(state.dataPage));
  firstPageBtn.addEventListener("click", () => loadRecordsTable(1));
  prevPageBtn.addEventListener("click", () => loadRecordsTable(Math.max(1, state.dataPage - 1)));
  nextPageBtn.addEventListener("click", () => loadRecordsTable(Math.min(state.dataTotalPages, state.dataPage + 1)));
  lastPageBtn.addEventListener("click", () => loadRecordsTable(state.dataTotalPages));

  // Init
  setTodayDate();
  refreshStatus();
})();
