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
  const tabAddrBtn = document.getElementById("tabAddrBtn");
  const tabDataBtn = document.getElementById("tabDataBtn");
  const allDataCountBadge = document.getElementById("allDataCountBadge");
  const entryView = document.getElementById("entryView");
  const addressValidatorView = document.getElementById("addressValidatorView");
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
  const clearDataFiltersBtn = document.getElementById("clearDataFiltersBtn");
  const colSourceFilter = document.getElementById("colSourceFilter");
  const colSheetFilter = document.getElementById("colSheetFilter");
  const colFilterControls = Array.from(document.querySelectorAll("[data-col-filter]"));

  const form = document.getElementById("quotationForm");
  const salutationSel = document.getElementById("salutation");
  const customerInput = document.getElementById("customer");
  const addressInput = document.getElementById("address");
  const mobileInput = document.getElementById("mobile");
  const emailInput = document.getElementById("email");
  const salesPersonHidden = document.getElementById("salesPerson");
  const dealerHidden = document.getElementById("dealer");
  const remarksInput = document.getElementById("remarks");
  const offerNoInput = document.getElementById("offerNo");
  const targetRowInput = document.getElementById("targetRowInput");
  const nextBlankRowBadge = document.getElementById("nextBlankRowBadge");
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

  // Smart Address Validator Elements
  const locateMapBtn = document.getElementById("locateMapBtn");
  const verifiedPinBanner = document.getElementById("verifiedPinBanner");
  const avBackBtn = document.getElementById("avBackBtn");
  const avInput = document.getElementById("avInput");
  const avSearchBtn = document.getElementById("avSearchBtn");
  const avIndia = document.getElementById("avIndia");
  const avKeepAll = document.getElementById("avKeepAll");
  const avCorr = document.getElementById("avCorr");
  const avCnt = document.getElementById("avCnt");
  const avSugs = document.getElementById("avSugs");
  const avDym = document.getElementById("avDym");
  const avDetailCard = document.getElementById("avDetailCard");
  const avBadge = document.getElementById("avBadge");
  const avFields = document.getElementById("avFields");
  const avWarn = document.getElementById("avWarn");
  const avApplyBtn = document.getElementById("avApplyBtn");
  const avKeepOrigBtn = document.getElementById("avKeepOrigBtn");
  const avCopyBtn = document.getElementById("avCopyBtn");
  const avAreasCard = document.getElementById("avAreasCard");
  const avPinAreas = document.getElementById("avPinAreas");
  const avNearAreas = document.getElementById("avNearAreas");

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function safeFetchJson(url, options = {}, timeoutMs = 12000) {
    const controller = new AbortController();
    const callerSignal = options.signal;
    const onCallerAbort = () => controller.abort();
    if (callerSignal) {
      if (callerSignal.aborted) {
        controller.abort();
      } else {
        callerSignal.addEventListener("abort", onCallerAbort, { once: true });
      }
    }
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const res = await fetch(url, { ...options, signal: controller.signal });
      const rawText = await res.text();
      let data = {};
      if (rawText) {
        try {
          data = JSON.parse(rawText);
        } catch {
          data = { detail: `Unexpected server response (${res.status}).` };
        }
      }
      return { ok: res.ok, status: res.status, data };
    } finally {
      clearTimeout(timer);
      if (callerSignal) {
        callerSignal.removeEventListener("abort", onCallerAbort);
      }
    }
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

  function updateNextBlankRowUI(nextRow, sheetName = "") {
    if (!nextBlankRowBadge) return;
    if (nextRow !== null && nextRow !== undefined && Number(nextRow) >= 2) {
      const n = Number(nextRow);
      nextBlankRowBadge.innerHTML = `Next Blank Row: <strong>${n.toLocaleString()}</strong>`;
      nextBlankRowBadge.title = sheetName
        ? `Active Sheet: ${sheetName} (next empty quotation row: ${n})`
        : `Next empty quotation row: ${n}`;
      if (targetRowInput) {
        targetRowInput.placeholder = `Auto (${n})`;
      }
    } else {
      nextBlankRowBadge.innerHTML = "Next Blank Row: <strong>--</strong>";
      nextBlankRowBadge.title = "Connect Google Sheet or upload Excel to detect next row";
      if (targetRowInput) {
        targetRowInput.placeholder = "Auto";
      }
    }
  }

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
      if (gs.error) {
        gsheetStatus.className = "badge badge-warn";
        gsheetStatus.textContent = `Google Sheet: ${gs.total_records.toLocaleString()} rows (Stale Cache)`;
        gsheetStatus.title = `${gs.spreadsheet_title || "Connected"} · Refresh failed: ${gs.error}`;
        syncTimestampText.textContent = `Refresh error (showing cached): ${gs.error}`;
      } else {
        gsheetStatus.className = "badge badge-ok";
        const cacheTag = gs.from_local_cache ? " (Cached)" : "";
        gsheetStatus.textContent = `Google Sheet: ${gs.total_records.toLocaleString()} rows${cacheTag}`;
        const srcTag = gs.credential_source ? ` · Source: ${gs.credential_source}` : "";
        gsheetStatus.title = `${gs.spreadsheet_title || "Connected"}${srcTag}`;
        syncTimestampText.textContent = gs.synced_at_iso
          ? `Google Sheet synced: ${gs.synced_at_iso}`
          : "Google Sheet connected";
      }
      if (gs.next_blank_row) {
        updateNextBlankRowUI(gs.next_blank_row, gs.primary_sheet || "");
      }
    } else {
      gsheetStatus.className = "badge badge-warn";
      gsheetStatus.textContent = "Google Sheet Offline";
      gsheetStatus.title = gs.error || "Could not reach Google Sheet";
      syncTimestampText.textContent = gs.error ? `Sheet error: ${gs.error}` : "";
    }
  }

  
  async function refreshStatus(forceGoogleRefresh = false) {
      try {
        const url = forceGoogleRefresh
          ? "/api/status?refresh_google_sheet=true"
          : "/api/status";

        const res = await fetch(url, {
          cache: "no-store"
        });

        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }

        const data = await res.json();
        state.workbookAvailable = Boolean(data.workbook_available);

        populateSelect(salutationSel, data.salutations || [], "-- Select --");

        if (!salutationSel.value && (data.salutations || []).includes("Mr.")) {
          salutationSel.value = "Mr.";
        }

        salesPersonCombo.setItems(data.sales_persons || []);
        dealerCombo.setItems(data.dealers || []);

        updateGoogleSheetPill(data.google_sheet);
        updateNextBlankRowUI(data.next_blank_row, data.primary_sheet || "");

        const gCount = data.google_sheet?.connected
          ? data.google_sheet.total_records
          : 0;

        const xCount = state.workbookAvailable
          ? data.total_scanned_records
          : 0;

        allDataCountBadge.textContent = Math.max(gCount, xCount).toLocaleString();

        if (state.workbookAvailable) {
          connStatus.className = "badge badge-ok";
          connStatus.textContent = "Excel Uploaded";

          workbookMeta.textContent =
            `${data.workbook_name} (${data.total_records.toLocaleString()} rows in ${data.primary_sheet})`;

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
            noWorkbookBannerTitle.textContent = "Google Sheet Connected:";

            noWorkbookBannerMsg.innerHTML =
              "Duplicate detection and saving are active directly on your connected Google Sheet's active worksheet (and cache auto-refreshes after save).";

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
      offer_no: offerNoInput ? offerNoInput.value : "",
      dealer: dealerCombo.getValue() || dealerCombo.getTypedText(),
      remarks: remarksInput.value,
      date: isoToDDMMYYYY(datePicker.value),
      target_row:
        targetRowInput && targetRowInput.value.trim() !== ""
          ? Number(targetRowInput.value.trim())
          : null,
      confirm_manual_review: confirmReview,
      address_verification: state.addressVerification,
    };
  }

  function formatExcelCell(val) {
    return val ? escapeHtml(val) : '<span class="cell-blank">Blank</span>';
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
    if (dup.status === "high_priority_duplicate") {
      badgeHtml = `<span class="badge badge-danger">Highest Priority Duplicate (Mobile + Address)</span>`;
    } else if (dup.status === "mobile_duplicate" || dup.status === "address_duplicate") {
      badgeHtml = `<span class="badge badge-danger">Duplicate Blocked</span>`;
    } else if (dup.status === "ownership_conflict") {
      badgeHtml = `<span class="badge badge-warn">Area Ownership Conflict</span>`;
    } else if (dup.status === "mobile_only_match") {
      badgeHtml = `<span class="badge badge-warn">Mobile-Only Match (Different Site)</span>`;
    } else if (dup.status === "possible_duplicate") {
      badgeHtml = `<span class="badge badge-warn">Possible Duplicate / Variation</span>`;
    }

    duplicateSummary.innerHTML = `<div style="margin-bottom:8px;">${badgeHtml} <span style="margin-left:6px;">${escapeHtml(dup.summary)}</span></div>`;

    if (dup.requires_manual_review) {
      manualReviewBox.classList.remove("hidden");
    }

    const rows = [];
    const seenKeys = new Set();

    function pushMatchRow(item, { matchLabel, similarity = null, isMobile = false, comps = [], record = {} }) {
      const key = `${item.sheet_name}::${item.row_number}`;
      if (seenKeys.has(key)) return;
      seenKeys.add(key);

      const numSim = typeof similarity === "number" ? similarity : null;
      const isRed = numSim !== null && numSim > 80;
      const rowClass = isRed ? "dup-row-red" : isMobile ? "dup-row-mobile" : "";
      const simClass = isRed ? "dup-sim-red" : numSim !== null && numSim >= 55 ? "dup-sim-warn" : "dup-sim-neutral";
      const simText = numSim !== null ? `${numSim}%` : "Exact Mob";
      const compsText = comps && comps.length ? comps.map(escapeHtml).join(" | ") : '<span class="cell-blank">--</span>';

      const dataCells = COLUMNS_ORDER.map((col) => {
        const extra = col === "Date" ? ' style="white-space:nowrap;"' : "";
        return `<td${extra}>${formatExcelCell(record[col])}</td>`;
      }).join("");

      rows.push(`
        <tr class="${rowClass}">
          <td><strong>${rows.length + 1}</strong></td>
          <td style="white-space:nowrap;"><strong>${escapeHtml(matchLabel)}</strong></td>
          <td><span class="dup-sim-pill ${simClass}">${escapeHtml(simText)}</span></td>
          <td><strong>${item.row_number}</strong></td>
          <td>${escapeHtml(item.sheet_name)}</td>
          ${dataCells}
          <td>${compsText}</td>
        </tr>
      `);
    }

    // Use backend-sorted prioritized_matches (ranked by Geographic Depth -> Site Identity -> Similarity) when available.
    if (Array.isArray(dup.prioritized_matches) && dup.prioritized_matches.length > 0) {
      for (const p of dup.prioritized_matches) {
        const siteCls = p.site_classification || "";
        let label = p.priority_label || "Match";
        if (!p.priority_label) {
          if (p.match_source === "both") label = "Top Priority (Mobile + Site)";
          else if (siteCls === "exact_site_match") label = "Exact Site Match";
          else if (siteCls === "strong_site_match" || p.classification === "strong") label = "Strong Site Match";
          else if (siteCls === "possible_site_match" || p.classification === "possible") label = "Possible Site Match";
          else if (siteCls === "same_locality_different_property") label = "Same Locality, Different Property";
          else if (siteCls === "mobile_only_match" || p.match_source === "mobile") label = "Mobile-Only Match";
          else label = "Weak Locality / City Match";
        }
        pushMatchRow(p, {
          matchLabel: label,
          similarity: typeof p.similarity_score === "number" ? Number(p.similarity_score) : null,
          isMobile: Boolean(p.mobile_matched),
          comps: p.matching_components || [],
          record: p.record || {},
        });
      }
    } else {
      // Legacy fallback ordering
      for (const h of dup.high_priority_matches || []) {
        pushMatchRow(h, {
          matchLabel: "Top Priority (Mobile + Address)",
          similarity: Number(h.similarity_score),
          isMobile: true,
          comps: h.matching_components,
          record: h.record,
        });
      }

      for (const m of dup.mobile_matches || []) {
        pushMatchRow(m, {
          matchLabel: "Mobile Exact Match",
          similarity: m.address_matched ? Number(m.address_similarity_score) : null,
          isMobile: true,
          record: m.record,
        });
      }

      for (const a of dup.address_matches || []) {
        const tierLabel =
          a.classification === "strong"
            ? "Strong Address Match"
            : a.classification === "possible"
              ? "Possible Address Match"
              : "Weak Address Match";
        pushMatchRow(a, {
          matchLabel: tierLabel,
          similarity: Number(a.similarity_score),
          comps: a.matching_components,
          record: a.record,
        });
      }

      for (const w of dup.weak_matches || []) {
        pushMatchRow(w, {
          matchLabel: "Weak Locality / City Match",
          similarity: Number(w.similarity_score),
          comps: w.matching_components,
          record: w.record,
        });
      }

      for (const s of dup.suspicious_matches || []) {
        pushMatchRow(s, {
          matchLabel: `Flagged: ${s.reason || "Variation"}`,
          similarity: typeof s.confidence === "number" ? Number(s.confidence) : null,
          record: s.record,
        });
      }
    }

    if (rows.length === 0) {
      duplicateMatchesList.innerHTML = "";
      return;
    }

    const colHeaders = COLUMNS_ORDER.map((col) => `<th>${escapeHtml(col)}</th>`).join("");
    duplicateMatchesList.innerHTML = `
      <div class="dup-legend">
        <span class="dup-legend-item"><span class="dup-swatch dup-swatch-red"></span> Red Row = Similarity &gt; 80%</span>
        <span class="dup-legend-item"><span class="dup-swatch dup-swatch-mobile"></span> Amber Row = Mobile Exact Match (&le; 80%)</span>
        <span class="meta-text" style="margin-left:auto;">${rows.length} matching row(s) shown in Excel table format</span>
      </div>
      <div class="table-scroll dup-table-scroll">
        <table class="data-grid-table dup-excel-table">
          <thead>
            <tr>
              <th>#</th>
              <th>Match Type</th>
              <th>Similarity %</th>
              <th>Row #</th>
              <th>Sheet</th>
              ${colHeaders}
              <th>Matching / Shared Components</th>
            </tr>
          </thead>
          <tbody>
            ${rows.join("")}
          </tbody>
        </table>
      </div>
    `;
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
      } else if (
        data.duplicate_check?.status === "high_priority_duplicate" ||
        data.duplicate_check?.status === "mobile_duplicate" ||
        data.duplicate_check?.status === "address_duplicate"
      ) {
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
    const offerVal = (offerNoInput?.value || "").trim();
    if (!offerVal) {
      showFieldErrors({ offer_no: "Offer No. is required before saving." });
      showBanner("danger", "<strong>Offer No. Required:</strong> Saving denied — please enter Offer No. before saving.");
      offerNoInput?.focus();
      return;
    }

    const rawRowStr = targetRowInput ? targetRowInput.value.trim() : "";
    if (rawRowStr !== "") {
      const parsedRow = Number(rawRowStr);
      if (!Number.isInteger(parsedRow) || parsedRow < 2) {
        showFieldErrors({ target_row: "Row number must be 2 or higher." });
        showBanner("danger", "<strong>Invalid Row Number:</strong> Enter a valid integer row number (2 or higher), or leave blank for auto.");
        targetRowInput?.focus();
        return;
      }
    }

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
        const storageNote =
          data.storage === "google_sheet"
            ? ` (Sheet: <code>${escapeHtml(data.target_sheet)}</code> | Row #${data.inserted_row}${escapeHtml(locNote)})`
            : data.backup_created
              ? ` (Backup: <code>${escapeHtml(data.backup_created)}</code>${escapeHtml(locNote)})`
              : escapeHtml(locNote);
        showBanner(
          "success",
          `<strong>Record Successfully Added:</strong> ${escapeHtml(data.message)}${storageNote}`
        );
        if (targetRowInput) {
          targetRowInput.value = "";
        }
        if (data.next_blank_row) {
          updateNextBlankRowUI(data.next_blank_row, data.primary_sheet || data.target_sheet || "");
        }
        await refreshStatus();
      } else if (data.status === "workbook_unavailable") {
        showBanner("warning", `<strong>Workbook Unavailable:</strong> ${escapeHtml(data.message)}`);
      } else if (data.status === "file_write_failure") {
        showBanner("danger", `<strong>Sheet Save Failed:</strong> ${escapeHtml(data.message)}`);
      } else if (data.status === "ownership_conflict" || data.status === "possible_duplicate") {
        showBanner("warning", `<strong>Review Required:</strong> ${escapeHtml(data.message)}`);
      } else {
        if (data.field_errors?.offer_no) {
          offerNoInput?.focus();
        }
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
        const refreshedOk = Boolean(data.google_sheet.connected && !data.google_sheet.error);
        showBanner(
          refreshedOk ? "success" : "warning",
          refreshedOk
            ? `<strong>Google Sheet Connected &amp; Refreshed:</strong> Fetched ${data.google_sheet.total_records.toLocaleString()} live records from ${escapeHtml(data.google_sheet.primary_sheet || "active sheet")}.`
            : `<strong>Live Refresh Failed:</strong> ${escapeHtml(data.google_sheet.error || "Could not refresh from Google Sheets.")}`
        );
        if (!dataView.classList.contains("hidden")) {
          loadRecordsTable(1, false);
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
    } catch (err) {
      showBanner("danger", `<strong>Activation Failed:</strong> ${escapeHtml(err?.message || "Could not activate workbook.")}`);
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

  // Smart Address Validator & Interactive Map Verification
  function clearAddressVerification() {
    state.addressVerification = null;
    state.originalTypedAddress = "";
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

  /* ---- Text Helpers ---- */
  const AV_ABBR = {
    rd: "road", st: "street", nr: "near", apt: "apartment", sec: "sector", colny: "colony",
    colni: "colony", nagr: "nagar", ngr: "nagar", mrg: "marg", blk: "block", bldg: "building",
    flr: "floor", chwk: "chowk", mkt: "market", stn: "station", dist: "district", sq: "square",
    hwy: "highway", ext: "extension", opp: "opposite",
  };
  const AV_STOP = new Set(["india", "bharat"]);
  const avNormalize = (s) =>
    String(s || "")
      .toLowerCase()
      .replace(/[.,;#()/\\-]/g, " ")
      .split(/\s+/)
      .filter(Boolean)
      .map((t) => AV_ABBR[t] || t)
      .join(" ");
  const avSkel = (w) =>
    w
      .replace(/ph/g, "f")
      .replace(/kh/g, "k")
      .replace(/sh|ss/g, "s")
      .replace(/w/g, "v")
      .replace(/z/g, "j")
      .replace(/x/g, "ks")
      .replace(/(.)\1+/g, "$1")
      .replace(/[aeiouyh]/g, "");

  function avLev(a, b) {
    const m = a.length;
    const n = b.length;
    if (!m) return n;
    if (!n) return m;
    let p = Array.from({ length: n + 1 }, (_, i) => i);
    for (let i = 1; i <= m; i++) {
      const c = [i];
      for (let j = 1; j <= n; j++) {
        c[j] = Math.min(p[j] + 1, c[j - 1] + 1, p[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      }
      p = c;
    }
    return p[n];
  }
  const avRatio = (a, b) => {
    const L = Math.max(a.length, b.length);
    return L ? 1 - avLev(a, b) / L : 1;
  };
  const avTokSim = (a, b) =>
    a === b ? 1 : Math.max(avRatio(a, b), avSkel(a) && avSkel(b) ? avRatio(avSkel(a), avSkel(b)) * 0.95 : 0);

  /* ---- Vocabulary (Spell Checker) ---- */
  const AV_VOC = new Map();
  function avAddVoc(p) {
    const d = avNormalize(String(p || ""));
    if (d.length < 3 || /\d/.test(d)) return;
    AV_VOC.set(d.replace(/ /g, ""), d);
    if (d.includes(" ")) {
      d.split(" ").forEach((w) => {
        if (w.length >= 3) AV_VOC.set(w, w);
      });
    }
  }
  (
    "sector|road|street|lane|marg|chowk|market|bazaar|nagar|colony|vihar|enclave|extension|phase|block|plot|flat|house|floor|tower|apartment|society|complex|building|gate|station|airport|hospital|school|college|university|temple|mandir|masjid|church|park|garden|mall|metro|stand|crossing|circle|square|highway|expressway|bypass|flyover|bridge|area|town|city|village|district|tehsil|ward|pocket|main|near|opposite|behind|beside|gali|mohalla|basti|pur|ganj|abad|garh|khurd|kalan|puram|halli|wadi|naka|layout|stage|kunj|kutir|bhawan|niwas|sadan|villa|residency|heights|greens|gardens|estate|arcade|plaza|centre|center|institute|office|gandhi|nehru|patel|shastri|ambedkar|tilak|subhash|bose|azad|bahadur|rajiv|indira|sardar|mahatma|vivekananda|laxmi|lakshmi|ganesh|shiv|hanuman|durga|krishna|radha|sai|ashok|kabir|tagore|rani|raja|maharaj|lal|new|old|east|west|north|south|central|greater|upper|lower|uttar|pradesh|india|" +
    "delhi|new delhi|noida|greater noida|noida extension|gurugram|gurgaon|faridabad|ghaziabad|mumbai|navi mumbai|thane|pune|nagpur|nashik|aurangabad|kolkata|howrah|chennai|coimbatore|madurai|bengaluru|bangalore|mysuru|mysore|hyderabad|secunderabad|ahmedabad|surat|vadodara|rajkot|jaipur|jodhpur|udaipur|kota|ajmer|bikaner|lucknow|kanpur|varanasi|prayagraj|allahabad|agra|meerut|mathura|gorakhpur|bareilly|aligarh|moradabad|saharanpur|jhansi|patna|gaya|ranchi|jamshedpur|dhanbad|bhopal|indore|jabalpur|gwalior|ujjain|raipur|bilaspur|bhilai|chandigarh|mohali|panchkula|ludhiana|amritsar|jalandhar|patiala|shimla|dehradun|haridwar|rishikesh|haldwani|srinagar|jammu|guwahati|shillong|imphal|aizawl|kohima|agartala|itanagar|gangtok|bhubaneswar|cuttack|puri|visakhapatnam|vijayawada|guntur|tirupati|thiruvananthapuram|kochi|kozhikode|thrissur|mangaluru|hubballi|belagavi|panaji|margao|puducherry|sonipat|panipat|rohtak|hisar|ambala|karnal|kurukshetra|bhiwadi|alwar|sikar|bhilwara|" +
    "uttar pradesh|madhya pradesh|maharashtra|rajasthan|gujarat|punjab|haryana|bihar|jharkhand|west bengal|odisha|chhattisgarh|karnataka|kerala|tamil nadu|telangana|andhra pradesh|assam|meghalaya|manipur|mizoram|nagaland|tripura|sikkim|arunachal pradesh|himachal pradesh|uttarakhand|jammu kashmir|goa|ladakh|" +
    "connaught place|karol bagh|lajpat nagar|saket|dwarka|rohini|pitampura|janakpuri|vasant kunj|vasant vihar|hauz khas|nehru place|okhla|mayur vihar|preet vihar|laxmi nagar|shahdara|chandni chowk|paharganj|rajouri garden|punjabi bagh|model town|civil lines|kashmere gate|sarojini nagar|defence colony|greater kailash|malviya nagar|kalkaji|badarpur|sarita vihar|indirapuram|vaishali|vasundhara|kaushambi|raj nagar|crossing republik|sushant lok|golf course road|cyber city|manesar|sohna|botanical garden|pari chowk|knowledge park|jewar|dadri|dankaur|bisrakh|andheri|bandra|borivali|dadar|kurla|powai|juhu|worli|colaba|malad|goregaon|vashi|koregaon park|hinjewadi|kothrud|viman nagar|whitefield|koramangala|indiranagar|jayanagar|electronic city|marathahalli|banjara hills|jubilee hills|gachibowli|madhapur|hitech city|adyar|velachery|salt lake|park street|new town|bodakdev|navrangpura|vastrapur|mansarovar|hazratganj|gomti nagar|aliganj|alambagh|aminabad|kakadeo|george town|katra|tagore town|naini|jhunsi|phaphamau|kydganj|lukerganj|sangam|bamrauli|shivkuti"
  )
    .split("|")
    .forEach(avAddVoc);

  function avTokenCands(t) {
    if (t.length < 3 || /\d/.test(t) || AV_STOP.has(t)) return [{ w: t, s: 1, keep: true }];
    if (AV_VOC.has(t)) return [{ w: AV_VOC.get(t), s: 1 }];
    const out = [];
    const thr = t.length <= 4 ? 0.7 : 0.65;
    for (const [k, d] of AV_VOC) {
      let s = avTokSim(t, k);
      if (k.startsWith(t) && t.length >= 3) s = Math.max(s, 0.9);
      if (s >= thr && (k[0] === t[0] || avSkel(k) === avSkel(t))) out.push({ w: d, s });
    }
    out.sort((a, b) => b.s - a.s || a.w.length - b.w.length);
    const seen = new Set();
    const u = out.filter((o) => !seen.has(o.w) && seen.add(o.w)).slice(0, 4);
    return u.length ? u : [{ w: t, s: 1, keep: true, unk: true }];
  }

  function avAnalyze(text) {
    const toks = avNormalize(text).split(" ").filter(Boolean);
    const cands = toks.map(avTokenCands);
    const needs = cands.map((c, i) => !c[0].keep && c[0].w !== toks[i]);
    const unk = toks.filter((t, i) => cands[i][0].unk);
    let beam = [{ w: [], s: 0 }];
    cands.forEach((c) => {
      beam = beam
        .flatMap((b) => c.slice(0, 4).map((o) => ({ w: [...b.w, o.w], s: b.s + o.s })))
        .sort((a, b) => b.s - a.s)
        .slice(0, 14);
    });
    const base = toks.join(" ");
    const vars = beam
      .map((b) => ({ w: b.w, text: b.w.join(" "), s: toks.length ? b.s / toks.length : 0 }))
      .filter((v) => v.text !== base && v.s >= 0.6)
      .slice(0, 8);
    return { toks, cands, needs, unk, vars };
  }

  /* ---- Scoring & Query Variants ---- */
  function avScore(q, lab) {
    const qt = avNormalize(q).split(" ").filter((t) => t && !/^\d+$/.test(t) && !AV_STOP.has(t));
    if (!qt.length) return 0;
    const ln = avNormalize(lab);
    const lt = ln.split(" ");
    const flat = ln.replace(/ /g, "");
    let sum = 0;
    qt.forEach((t) => {
      sum += t.length >= 4 && flat.includes(t) ? 1 : Math.max(...lt.map((l) => avTokSim(t, l)), 0);
    });
    return sum / qt.length;
  }

  function avVariants(q) {
    const n = avNormalize(q);
    const noPin = n.replace(/\b\d{6}\b/, "").trim();
    const noNum = noPin.split(" ").filter((t) => !/^\d+[a-z]?$/.test(t)).join(" ");
    const noNear = noNum.replace(/\b(near|opposite|behind|beside)\b(\s+\S+){1,2}/, "").replace(/\s+/g, " ").trim();
    const toks = noNear.split(" ");
    const out = [n, noNum, noNear];
    for (let i = 1; i < toks.length - 1 && out.length < 7; i++) out.push(toks.slice(i).join(" "));
    return [...new Set(out.filter((x) => x && x.length > 2))];
  }

  /* ---- Same-Origin Backend Geocoder Proxy (Photon handled server-side) ---- */
  const avFromBackend = (r) => {
    const d = r?.location_details || {};
    return {
      lat: Number(r.lat),
      lon: Number(r.lon),
      zoom: Number(r.zoom) || 15,
      name: r.name || d.name || "",
      accuracy: r.accuracy || "",
      fields: {
        house: d.housenumber || d.house || "",
        road: d.street || d.road || "",
        locality: d.locality || r.district || d.district || "",
        city: r.city || d.city || "",
        state: r.state || d.state || "",
        pin: r.postcode || d.postcode || "",
      },
    };
  };

  const avHouseClean = (h) => String(h || "").replace(/\s*\(from your input\)$/i, "").trim();

  const avLabel = (c) =>
    [c.name, avHouseClean(c.fields.house), c.fields.road, c.fields.locality, c.fields.city, c.fields.state, c.fields.pin]
      .filter((x, i, a) => x && a.indexOf(x) === i)
      .join(", ");

  const avResultCache = new Map();
  const avReverseCache = new Map();
  let avSearchAbort = null;
  let avReverseAbort = null;
  let avAreasAbort = null;
  let avInFlightKey = "";

  function avCacheSet(map, key, val) {
    if (map.has(key)) map.delete(key);
    map.set(key, val);
    while (map.size > 150) {
      const oldest = map.keys().next().value;
      map.delete(oldest);
    }
  }

  async function avGeocodeProxy(q, alt, india, limit = 8, signal) {
    const key = `${india ? "IN" : "ANY"}|${limit}|${q.toLowerCase()}|${(alt || "").toLowerCase()}`;
    if (avResultCache.has(key)) {
      return avResultCache.get(key);
    }
    const params = new URLSearchParams({
      q,
      india: india ? "true" : "false",
      limit: String(limit),
    });
    if (alt && alt.toLowerCase() !== q.toLowerCase()) {
      params.set("alt", alt);
    }
    const { ok, data } = await safeFetchJson(`/api/geocode?${params.toString()}`, { signal }, 12000);
    if (!ok) {
      return {
        online: false,
        list: [],
        used: q,
        message: data?.message || data?.detail || "Address search service is temporarily unavailable.",
      };
    }
    const list = (data.results || []).map(avFromBackend);
    const payload = {
      online: data.online !== false,
      list,
      used: data.corrected_query || q,
      message: data.message || "",
    };
    if (payload.online) {
      avCacheSet(avResultCache, key, payload);
    }
    return payload;
  }

  async function avReverse(lat, lon) {
    const rlat = Number(lat).toFixed(5);
    const rlon = Number(lon).toFixed(5);
    const key = `${rlat},${rlon}`;
    if (avReverseCache.has(key)) {
      return avReverseCache.get(key);
    }
    if (avReverseAbort) {
      avReverseAbort.abort();
    }
    avReverseAbort = new AbortController();
    try {
      const { ok, data } = await safeFetchJson(
        `/api/geocode/reverse?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`,
        { signal: avReverseAbort.signal },
        10000
      );
      if (ok && data?.result) {
        const parsed = avFromBackend(data.result);
        avCacheSet(avReverseCache, key, parsed);
        return parsed;
      }
      return null;
    } catch (err) {
      if (err?.name === "AbortError") throw err;
      return null;
    }
  }

  function avCloseAlts(toks) {
    const groups = [];
    toks.forEach((t, i) => {
      if (t.length < 3 || /\d/.test(t) || AV_STOP.has(t)) return;
      const out = [];
      for (const [k, d] of AV_VOC) {
        if (d === t) continue;
        const s = avTokSim(t, k);
        const prefixHit = d.startsWith(t + " ") || t.startsWith(d + " ");
        if (prefixHit || (s >= 0.78 && (k[0] === t[0] || avSkel(k) === avSkel(t)))) {
          out.push({ w: d, s: prefixHit ? Math.max(s, 0.92) : s });
        }
      }
      out.sort((a, b) => b.s - a.s || a.w.length - b.w.length);
      const seen = new Set([t]);
      const alts = out.filter((o) => !seen.has(o.w) && seen.add(o.w)).slice(0, 4);
      if (alts.length) groups.push({ index: i, token: t, alts });
    });
    return groups;
  }

  const avLearn = (list) =>
    list.forEach((c) => [c.name, c.fields.road, c.fields.locality, c.fields.city, c.fields.state].forEach(avAddVoc));

  function avRank(list, qs, maxItems = 8) {
    const seen = new Set();
    const n = Math.max(list.length, 1);
    return list
      .map((c, i) => ({
        ...c,
        sc: Math.min(1, Math.max(...qs.map((q) => avScore(q, avLabel(c)))) * 0.85 + 0.15 * (1 - i / n)),
      }))
      .sort((a, b) => b.sc - a.sc)
      .filter((c) => {
        const k = c.lat.toFixed(4) + "," + c.lon.toFixed(4);
        return !seen.has(k) && seen.add(k);
      })
      .slice(0, maxItems);
  }

  /* ---- Multi-layer Leaflet Map (with CARTO -> Esri fallback) ---- */
  /* ---- Multi-layer Leaflet Map (OSM-first, with graceful fallback) ---- */
  let avMap = null;
  let avMarker = null;
  let avAreaLayer = null;

  function ensureAvMapInitialized() {
    if (avMap || typeof L === "undefined") return;

    const osmAttr  = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
    const cartoAttr = osmAttr + ' &copy; <a href="https://carto.com/attributions">CARTO</a>';
    const esriAttr  = 'Tiles &copy; <a href="https://www.esri.com/">Esri</a>';

    // OSM is intentionally first so it becomes the default & the first item in the layer control.
    const base = {
      "OpenStreetMap": L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: osmAttr,
      }),
      "Street (CARTO)": L.tileLayer(
        "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png",
        { subdomains: "abcd", maxZoom: 19, attribution: cartoAttr }
      ),
      "Street (Esri)": L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 19, attribution: esriAttr }
      ),
      "Satellite": L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 19, attribution: esriAttr }
      ),
    };

    // Default = OpenStreetMap
    avMap = L.map("avMap", {
      layers: [base["OpenStreetMap"]],
      worldCopyJump: true,
    }).setView([22.5, 79], 5);

    L.control.layers(base, null, { position: "topright", collapsed: true }).addTo(avMap);

    // --- Graceful fallback: OSM -> CARTO -> Esri (first layer that keeps failing, up to 4 tile errors) ---
    const chain = ["OpenStreetMap", "Street (CARTO)", "Street (Esri)"];
    let chainIdx = 0;
    let errCount = 0;

    const attachFallback = (name) => {
      errCount = 0;
      base[name].on("tileerror", () => {
        if (++errCount < 4) return;
        if (chainIdx >= chain.length - 1) return;        // exhausted
        const nextName = chain[++chainIdx];
        avMap.removeLayer(base[name]);
        base[nextName].addTo(avMap);
        console.warn(`[map] "${name}" tiles failed repeatedly → switched to "${nextName}"`);
        attachFallback(nextName);
      });
    };
    attachFallback("OpenStreetMap");

    avAreaLayer = L.layerGroup().addTo(avMap);

    avMap.on("click", (e) => {
      avPick(e.latlng.lat, e.latlng.lng).catch(() => {});
    });
  }

  function avPlace(lat, lon, zoom) {
    ensureAvMapInitialized();
    if (!avMap) return;
    if (avMarker) {
      avMarker.setLatLng([lat, lon]);
    } else {
      avMarker = L.marker([lat, lon], { draggable: true }).addTo(avMap);
      avMarker.on("dragend", () => {
        const ll = avMarker.getLatLng();
        avPick(ll.lat, ll.lng).catch(() => {});
      });
    }
    avMap.setView([lat, lon], zoom || 16);
  }

  let avCurQ = "";
  let avOrigText = "";
  let avOrigAn = null;
  let avCurAn = null;
  let avLastList = [];
  let avBusy = 0;
  let avCurrent = null;
  let avPinAdjusted = false;
  let avTimer = null;

  async function avPick(lat, lon) {
    avPlace(lat, lon, avMap && avMap.getZoom() < 15 ? 16 : avMap?.getZoom() || 16);
    avPinAdjusted = true;
    const keepAll = Boolean(avKeepAll && avKeepAll.checked);
    try {
      const c = await avReverse(lat, lon);
      if (c) {
        c.lat = lat;
        c.lon = lon;
        if (!keepAll || !avLastList.length) avLastList = [c];
        await avChoose(c, avCurQ, true, true);
      } else {
        const manual = {
          lat: Number(lat.toFixed(6)),
          lon: Number(lon.toFixed(6)),
          name: "Manual Map Pin",
          fields: { house: "", road: "", locality: "", city: "", state: "", pin: "" },
        };
        if (!keepAll || !avLastList.length) avLastList = [manual];
        await avChoose(manual, avCurQ, true, true);
      }
    } catch (err) {
      if (err?.name === "AbortError") return;
      avWarn.textContent = "Reverse geocoding unavailable; pinned coordinates preserved.";
    }
  }

  /* ---- Validator Pipeline (1 deduplicated same-origin request per search) ---- */
  async function avProcess(text, o = {}) {
    const clean = String(text || "").trim();
    if (clean.length < 2) return;

    const india = avIndia.checked;
    avCurQ = clean;
    let an = avAnalyze(clean);
    avCurAn = an;
    if (avOrigText) {
      avOrigAn = avAnalyze(avOrigText);
    }
    avRenderCorr();

    const altQuery =
      an.needs.some(Boolean) && an.vars[0]
        ? an.vars[0].text
        : avOrigText && avOrigText !== clean
          ? avOrigText
          : "";
    const reqKey = `${india ? "IN" : "ANY"}|8|${clean.toLowerCase()}|${altQuery.toLowerCase()}`;

    if (avInFlightKey === reqKey && !o.force) {
      return;
    }

    if (avSearchAbort) {
      avSearchAbort.abort();
    }
    avSearchAbort = new AbortController();
    avInFlightKey = reqKey;
    const id = ++avBusy;

    avSugs.innerHTML = '<div class="av-note">Searching…</div>';
    avDym.innerHTML = "";
    avCnt.textContent = "";

    try {
      const fc = await avGeocodeProxy(clean, altQuery, india, 8, avSearchAbort.signal);
      if (id !== avBusy) return;

      if (!fc.online) {
        avSugs.innerHTML = `<div class="av-note">${escapeHtml(
          fc.message || "Address search service is temporarily unavailable. You can still pick a pin on the map."
        )}</div>`;
        avCnt.textContent = "";
        return;
      }

      let list = fc.list || [];
      avLearn(list);
      an = avAnalyze(clean);
      avCurAn = an;
      if (avOrigText) {
        avOrigAn = avAnalyze(avOrigText);
      }
      avRenderCorr();

      const qs = [clean];
      if (altQuery && altQuery !== clean) qs.push(altQuery);
      list = avRank(list, qs, 8);
      avLastList = list;
      avRenderSugs(list, clean, fc.used, fc.message);
      if (o.auto && list[0]) {
        await avChoose(list[0], clean, false, false);
      }
    } catch (err) {
      if (err?.name === "AbortError") return;
      avSugs.innerHTML =
        '<div class="av-note">Address lookup timed out or failed. Please try again or pick directly on the map.</div>';
    } finally {
      if (avInFlightKey === reqKey) {
        avInFlightKey = "";
      }
    }
  }

  function avSetText(txt) {
    if (!avOrigText) {
      avOrigText = avInput.value.trim();
      avOrigAn = avOrigText ? avAnalyze(avOrigText) : null;
    }
    avInput.value = txt;
    avProcess(txt, { auto: true, deep: true });
  }

  function avRenderCorr() {
    const an = avCurAn;
    const keepAll = Boolean(avKeepAll && avKeepAll.checked);
    if (!an || !an.toks.length) {
      avCorr.innerHTML = "";
      return;
    }
    let h = "";
    if (avOrigText) {
      h += `<div class="av-note">Original: <span class="av-lnk" id="avRestore">${escapeHtml(avOrigText)}</span> (click to restore)</div>`;
    }

    const activeNorm = avNormalize(avInput.value.trim());
    const hasNeeds = an.needs.some(Boolean);
    const preservedAn = !hasNeeds && keepAll && avOrigAn && avOrigAn.needs.some(Boolean) ? avOrigAn : null;
    const dispAn = hasNeeds ? an : preservedAn;

    if (!hasNeeds) {
      h += `<div class="av-ok">✓ Spelling looks good${
        an.unk.length ? ` <span class="av-note">· not in dictionary, kept as typed: ${escapeHtml(an.unk.join(", "))}</span>` : ""
      }</div>`;
    }

    if (dispAn && dispAn.needs.some(Boolean)) {
      const title = hasNeeds
        ? "Spelling corrections"
        : "Spelling suggestions (kept visible — click any to switch)";
      h += `<div class="av-ctitle">${title}</div>`;
      dispAn.needs.forEach((n, i) => {
        if (n) {
          h += `<div class="av-trow"><span class="av-orig">${escapeHtml(dispAn.toks[i])}</span> &rarr; ${dispAn.cands[i]
            .map((c) => {
              const isCur = !hasNeeds && an.toks.includes(c.w);
              return `<span class="av-chip av-cc${isCur ? " active-var" : ""}" data-src="${
                dispAn === avOrigAn ? "orig" : "cur"
              }" data-i="${i}" data-w="${escapeHtml(c.w)}">${escapeHtml(c.w)}</span>`;
            })
            .join("")}</div>`;
        }
      });
      if (dispAn.vars.length) {
        h +=
          '<div class="av-note" style="margin-top:10px">Full variations (click to apply):</div><div class="av-chips" style="margin-top:4px">' +
          dispAn.vars
            .map((v, k) => {
              const isCur = v.text === activeNorm;
              return `<span class="av-chip av-vc${isCur ? " active-var" : ""}" data-src="${
                dispAn === avOrigAn ? "orig" : "cur"
              }" data-k="${k}">${v.w
                .map((w, i) => (w !== dispAn.toks[i] ? `<b>${escapeHtml(w)}</b>` : escapeHtml(w)))
                .join(" ")} <small>${Math.round(v.s * 100)}%</small></span>`;
            })
            .join("") +
          "</div>";
      }
    } else if (keepAll && !hasNeeds) {
      const alts = avCloseAlts(an.toks);
      if (alts.length) {
        h += '<div class="av-ctitle">Related / similar spellings (click to try)</div>';
        alts.forEach((g) => {
          h += `<div class="av-trow"><span class="av-note">${escapeHtml(g.token)}</span> &rarr; ${g.alts
            .map((a) => `<span class="av-chip av-cc" data-src="cur" data-i="${g.index}" data-w="${escapeHtml(a.w)}">${escapeHtml(a.w)}</span>`)
            .join("")}</div>`;
        });
      }
    }

    avCorr.innerHTML = h;
    avCorr.querySelectorAll(".av-cc").forEach((el) => {
      el.addEventListener("click", () => {
        const srcAn = el.dataset.src === "orig" && avOrigAn ? avOrigAn : an;
        const t2 = srcAn.toks.slice();
        t2[+el.dataset.i] = el.dataset.w;
        avSetText(t2.join(" "));
      });
    });
    avCorr.querySelectorAll(".av-vc").forEach((el) => {
      el.addEventListener("click", () => {
        const srcAn = el.dataset.src === "orig" && avOrigAn ? avOrigAn : an;
        avSetText(srcAn.vars[+el.dataset.k].text);
      });
    });
    const r = document.getElementById("avRestore");
    if (r) {
      r.addEventListener("click", () => {
        const o = avOrigText;
        avOrigText = "";
        avOrigAn = null;
        avInput.value = o;
        avProcess(o, { auto: true, deep: true });
      });
    }
  }

  function avRenderSugs(list, q, used, serverMsg = "") {
    avCnt.textContent = list.length ? `(${list.length})` : "";
    if (!list.length) {
      avSugs.innerHTML = `<div class="av-note">${escapeHtml(
        serverMsg || "No match. Try a spelling correction above, fewer words (area + city), or click the map."
      )}</div>`;
      return;
    }
    if (used && avNormalize(q) !== avNormalize(used)) {
      avDym.innerHTML = `<div class="av-dym">Searched using cleaned query: <b>${escapeHtml(used)}</b></div>`;
    }
    avSugs.innerHTML = list
      .map(
        (c, i) =>
          `<div class="av-sug" data-i="${i}"><span class="av-pct">${Math.round(c.sc * 100)}%</span><b>${escapeHtml(
            c.name || c.fields.road || c.fields.locality || "Place"
          )}${i === 0 ? '<span class="av-best">best</span>' : ""}</b><small>${escapeHtml(avLabel(c))}</small></div>`
      )
      .join("");
    avSugs.querySelectorAll(".av-sug").forEach((el) => {
      el.addEventListener("click", () => {
        avChoose(list[+el.dataset.i], avCurQ, false, false).catch(() => {});
      });
    });
  }

  const AV_FIELDS = [
    ["house", "House / Plot no."],
    ["road", "Road / Street"],
    ["locality", "Locality / Area"],
    ["city", "City / District"],
    ["state", "State"],
    ["pin", "PIN code"],
  ];

  async function avChoose(c, q, fromMap, pinAdjusted = false) {
    avCurrent = c;
    avPinAdjusted = pinAdjusted;
    avSugs.querySelectorAll(".av-sug").forEach((el, i) => el.classList.toggle("on", avLastList[i] === c));
    if (!fromMap) avPlace(c.lat, c.lon, c.zoom || 16);
    if (!c.fields.pin || !c.fields.road) {
      try {
        const r = await avReverse(c.lat, c.lon);
        if (r) {
          for (const k in r.fields) {
            if (!c.fields[k]) c.fields[k] = r.fields[k];
          }
        }
      } catch (err) {
        if (err?.name === "AbortError") return;
      }
    }
    if (!c.fields.house) {
      const m = avNormalize(avCurQ).match(/^(?:house|plot|flat|no)?\s*(\d+[a-z]?(?:\/\d+)?)\b/);
      if (m) c.fields.house = m[1] + " (from your input)";
    }
    const have = AV_FIELDS.filter(([k]) => c.fields[k]).length;
    const pct = Math.round((have / AV_FIELDS.length) * 100);
    const col = pct >= 84 ? "#16a34a" : pct >= 50 ? "#d97706" : "#dc2626";
    avBadge.innerHTML = `<span class="av-badge" style="background:${col}">${pct}% complete</span>${
      avPinAdjusted ? ' <span class="badge badge-warn">Pin Adjusted</span>' : ""
    }`;
    avFields.innerHTML = AV_FIELDS.map(
      ([k, n]) => `<span>${n}</span><span class="${c.fields[k] ? "" : "av-miss"}">${escapeHtml(c.fields[k] || "missing")}</span>`
    ).join("");
    const w = [];
    const typed = (avCurQ.match(/\b\d{6}\b/) || [])[0];
    if (typed && c.fields.pin && typed !== c.fields.pin) {
      w.push(`PIN mismatch: typed ${typed} but the map says ${c.fields.pin}.`);
    }
    const miss = AV_FIELDS.filter(([k]) => !c.fields[k]).map((x) => x[1]);
    if (miss.length) w.push("Missing details (optional): " + miss.join(", ") + ".");
    avWarn.textContent = w.join(" ");
    avDetailCard.classList.remove("hidden");
    avLoadAreas(c).catch(() => {});
  }

  async function avLoadAreas(c) {
    if (avAreasAbort) {
      avAreasAbort.abort();
    }
    avAreasAbort = new AbortController();
    const signal = avAreasAbort.signal;

    avAreasCard.classList.remove("hidden");
    if (avAreaLayer) avAreaLayer.clearLayers();
    avPinAreas.innerHTML = '<span class="av-note">Loading…</span>';
    avNearAreas.innerHTML = '<span class="av-note">Loading…</span>';

    try {
      const params = new URLSearchParams({
        lat: String(c.lat),
        lon: String(c.lon),
        pin: String(c.fields.pin || ""),
      });
      const { ok, data } = await safeFetchJson(`/api/geocode/areas?${params.toString()}`, { signal }, 10000);
      if (signal.aborted) return;

      const pinAreas = ok ? data.pin_areas || [] : [];
      if (pinAreas.length) {
        avPinAreas.innerHTML = pinAreas
          .map((p) => `<span class="av-chip" data-geo="${escapeHtml(p.query)}">${escapeHtml(p.name)}</span>`)
          .join("");
        avPinAreas.querySelectorAll(".av-chip[data-geo]").forEach((el) => {
          el.addEventListener("click", async () => {
            try {
              const r = await avGeocodeProxy(el.dataset.geo, "", true, 1);
              const g = r.list && r.list[0];
              if (g) {
                avPlace(g.lat, g.lon, 15);
                await avPick(g.lat, g.lon);
              }
            } catch {
              // keep current map state cleanly on lookup error
            }
          });
        });
      } else if (data?.pin_status === "none") {
        avPinAreas.innerHTML = '<span class="av-note">No PIN code found.</span>';
      } else {
        avPinAreas.innerHTML = '<span class="av-note">PIN lookup unavailable.</span>';
      }

      const nearAreas = ok ? data.nearby_areas || [] : [];
      nearAreas.forEach((e) => avAddVoc(e.name));
      if (nearAreas.length) {
        avNearAreas.innerHTML = nearAreas
          .map((e, i) => `<span class="av-chip" data-i="${i}">${escapeHtml(e.name)}</span>`)
          .join("");
        if (avAreaLayer && typeof L !== "undefined") {
          nearAreas.forEach((e) =>
            L.circleMarker([e.lat, e.lon], { radius: 5, color: "#d97706", weight: 2, fillOpacity: 0.5 })
              .bindTooltip(e.name)
              .addTo(avAreaLayer)
          );
        }
        avNearAreas.querySelectorAll(".av-chip[data-i]").forEach((el) => {
          el.addEventListener("click", () => {
            const e = nearAreas[+el.dataset.i];
            if (e) avPick(e.lat, e.lon).catch(() => {});
          });
        });
      } else if (data?.nearby_status === "ok") {
        avNearAreas.innerHTML = '<span class="av-note">None found in OpenStreetMap.</span>';
      } else {
        avNearAreas.innerHTML = '<span class="av-note">Nearby lookup unavailable.</span>';
      }
    } catch (err) {
      if (err?.name === "AbortError") return;
      avPinAreas.innerHTML = '<span class="av-note">PIN lookup unavailable.</span>';
      avNearAreas.innerHTML = '<span class="av-note">Nearby lookup unavailable.</span>';
    }
  }

  function applyValidatedAddressToForm(useStandardized) {
    if (!avCurrent) return;
    const stdAddr = avLabel(avCurrent);
    const orig = state.originalTypedAddress || avOrigText || addressInput.value.trim() || avInput.value.trim();
    if (useStandardized && stdAddr) {
      addressInput.value = stdAddr;
    } else if (!addressInput.value.trim() && orig) {
      addressInput.value = orig;
    }
    state.originalTypedAddress = orig;
    state.addressVerification = {
      original_address: orig,
      standardized_address: stdAddr || addressInput.value.trim(),
      latitude: Number(avCurrent.lat),
      longitude: Number(avCurrent.lon),
      pin_adjusted: Boolean(avPinAdjusted),
      location_details: {
        name: avCurrent.name || "",
        house: avHouseClean(avCurrent.fields.house),
        road: avCurrent.fields.road || "",
        locality: avCurrent.fields.locality || "",
        city: avCurrent.fields.city || "",
        state: avCurrent.fields.state || "",
        postcode: avCurrent.fields.pin || "",
      },
    };
    updateVerifiedPinBanner();
    switchTab("entry");
    if (addressInput.value.trim().length >= 3) {
      runCheck();
    }
  }

  avApplyBtn.addEventListener("click", () => applyValidatedAddressToForm(true));
  avKeepOrigBtn.addEventListener("click", () => applyValidatedAddressToForm(false));
  avCopyBtn.addEventListener("click", () => {
    if (!avCurrent) return;
    const text = JSON.stringify(
      {
        input: avOrigText || avCurQ,
        corrected: avCurQ,
        lat: avCurrent.lat,
        lon: avCurrent.lon,
        ...avCurrent.fields,
      },
      null,
      2
    );
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard
        .writeText(text)
        .then(() => {
          avCopyBtn.textContent = "Copied";
          setTimeout(() => {
            avCopyBtn.textContent = "Copy JSON";
          }, 1200);
        })
        .catch(() => {
          avCopyBtn.textContent = "Copy failed";
          setTimeout(() => {
            avCopyBtn.textContent = "Copy JSON";
          }, 1200);
        });
    }
  });

  locateMapBtn.addEventListener("click", () => {
    const currentAddr = addressInput.value.trim();
    if (currentAddr) {
      state.originalTypedAddress = currentAddr;
      avOrigText = "";
      avOrigAn = null;
      avInput.value = currentAddr;
    }
    switchTab("address");
    if (currentAddr) {
      avProcess(currentAddr, { deep: true, auto: true });
    }
    avInput.focus();
  });

  avBackBtn.addEventListener("click", () => switchTab("entry"));

  avInput.addEventListener("input", () => {
    clearTimeout(avTimer);
    if (avSearchAbort) {
      avSearchAbort.abort();
      avInFlightKey = "";
    }
    avOrigText = "";
    avOrigAn = null;
    const v = avInput.value.trim();
    avCurQ = v;
    avCurAn = avAnalyze(v);
    avRenderCorr();
    if (v.length < 3) {
      avSugs.innerHTML = '<div class="av-note">Start typing above.</div>';
      avDym.innerHTML = "";
      avCnt.textContent = "";
      return;
    }
    avTimer = setTimeout(() => avProcess(v), 500);
  });

  const avSubmitSearch = () => {
    const v = avInput.value.trim();
    if (v) {
      clearTimeout(avTimer);
      avProcess(v, { deep: true, auto: true, force: true });
    }
  };
  avSearchBtn.addEventListener("click", avSubmitSearch);
  avInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      avSubmitSearch();
    }
  });
  avIndia.addEventListener("change", () => {
    const v = avInput.value.trim();
    if (v.length >= 3) avProcess(v, { deep: true, force: true });
  });
  avKeepAll.addEventListener("change", () => {
    avRenderCorr();
    const v = avInput.value.trim();
    if (v.length >= 3) avProcess(v, { deep: true, force: true });
  });

  window.addEventListener("beforeunload", () => {
    if (avSearchAbort) avSearchAbort.abort();
    if (avReverseAbort) avReverseAbort.abort();
    if (avAreasAbort) avAreasAbort.abort();
  });

  // Navigation Tabs & View All Data Explorer
  function switchTab(tab) {
    const tabs = [
      { key: "entry", btn: tabEntryBtn, view: entryView },
      { key: "address", btn: tabAddrBtn, view: addressValidatorView },
      { key: "data", btn: tabDataBtn, view: dataView },
    ];
    tabs.forEach(({ key, btn, view }) => {
      const active = key === tab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
      view.classList.toggle("hidden", !active);
    });
    if (tab === "data") {
      loadRecordsTable(state.dataPage);
    } else if (tab === "address") {
      ensureAvMapInitialized();
      if (avMap) {
        setTimeout(() => avMap.invalidateSize(), 60);
      }
    }
  }

  tabEntryBtn.addEventListener("click", () => switchTab("entry"));
  tabAddrBtn.addEventListener("click", () => switchTab("address"));
  tabDataBtn.addEventListener("click", () => switchTab("data"));

  function syncFilterActiveClasses() {
    for (const el of colFilterControls) {
      const key = el.getAttribute("data-col-filter");
      const val = (el.value || "").trim();
      const active = key === "source" ? val !== "all" && val !== "" : val !== "";
      el.classList.toggle("col-filter-active", active);
    }
  }

  function populateSheetSelect(selectEl, sheets, defaultLabel) {
    if (!selectEl) return;
    const currentVal = selectEl.value;
    const existingOpts = Array.from(selectEl.options).map((o) => o.value);
    const nextOpts = [""].concat(sheets || []);
    if (JSON.stringify(existingOpts) !== JSON.stringify(nextOpts)) {
      selectEl.innerHTML = `<option value="">${defaultLabel}</option>`;
      for (const s of sheets || []) {
        const opt = document.createElement("option");
        opt.value = s;
        opt.textContent = s;
        selectEl.appendChild(opt);
      }
      if (nextOpts.includes(currentVal)) {
        selectEl.value = currentVal;
      }
    }
  }

  async function loadRecordsTable(page = 1, forceGoogleRefresh = false) {
    state.dataPage = page;
    dataSummaryBar.textContent = forceGoogleRefresh ? "Refreshing live Google Sheet records..." : "Loading records...";
    syncFilterActiveClasses();
    const params = new URLSearchParams({
      search: dataSearchInput.value.trim(),
      source: dataSourceFilter.value,
      sheet: dataSheetFilter.value,
      order: dataOrderFilter.value,
      page: String(page),
      page_size: dataPageSize.value,
    });
    if (forceGoogleRefresh) {
      params.set("refresh_google_sheet", "true");
    }
    for (const el of colFilterControls) {
      const key = el.getAttribute("data-col-filter");
      if (!key || key === "source" || key === "sheet") continue;
      const val = (el.value || "").trim();
      if (val) params.set(key, val);
    }
    try {
      const res = await fetch(`/api/records?${params.toString()}`, { cache: "no-store" });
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

      populateSheetSelect(dataSheetFilter, data.sheets, "All Worksheets");
      populateSheetSelect(colSheetFilter, data.sheets, "All Sheets");
      if (colSheetFilter && colSheetFilter.value !== dataSheetFilter.value) {
        colSheetFilter.value = dataSheetFilter.value;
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
  dataSourceFilter.addEventListener("change", () => {
    if (colSourceFilter) colSourceFilter.value = dataSourceFilter.value;
    loadRecordsTable(1);
  });
  dataSheetFilter.addEventListener("change", () => {
    if (colSheetFilter) colSheetFilter.value = dataSheetFilter.value;
    loadRecordsTable(1);
  });
  for (const el of colFilterControls) {
    const key = el.getAttribute("data-col-filter");
    if (key === "source") {
      el.addEventListener("change", () => {
        dataSourceFilter.value = el.value;
        loadRecordsTable(1);
      });
    } else if (key === "sheet") {
      el.addEventListener("change", () => {
        dataSheetFilter.value = el.value;
        loadRecordsTable(1);
      });
    } else {
      el.addEventListener("input", () => {
        clearTimeout(state.dataSearchTimer);
        state.dataSearchTimer = setTimeout(() => loadRecordsTable(1), 220);
      });
    }
  }
  if (clearDataFiltersBtn) {
    clearDataFiltersBtn.addEventListener("click", () => {
      dataSearchInput.value = "";
      dataSourceFilter.value = "all";
      dataSheetFilter.value = "";
      for (const el of colFilterControls) {
        const key = el.getAttribute("data-col-filter");
        el.value = key === "source" ? "all" : "";
      }
      loadRecordsTable(1);
    });
  }
  dataOrderFilter.addEventListener("change", () => loadRecordsTable(1));
  dataPageSize.addEventListener("change", () => loadRecordsTable(1));
  refreshDataViewBtn.addEventListener("click", async () => {
    refreshDataViewBtn.disabled = true;
    try {
      await loadRecordsTable(state.dataPage, true);
      await refreshStatus(false);
    } finally {
      refreshDataViewBtn.disabled = false;
    }
  });
  firstPageBtn.addEventListener("click", () => loadRecordsTable(1));
  prevPageBtn.addEventListener("click", () => loadRecordsTable(Math.max(1, state.dataPage - 1)));
  nextPageBtn.addEventListener("click", () => loadRecordsTable(Math.min(state.dataTotalPages, state.dataPage + 1)));
  lastPageBtn.addEventListener("click", () => loadRecordsTable(state.dataTotalPages));

  // Init
  setTodayDate();
  refreshStatus(true);
})();
