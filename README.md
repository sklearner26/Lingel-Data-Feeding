# Smart Quotation Data Feeding

A fast, lightweight web application for entering customer quotations, checking address quality, catching duplicate or disguised entries, and appending verified records directly into your Excel workbook (`Quotation Details-latest.xlsx`)—with no external database or paid API required.

---

## How to Use This App

### 1. Connect or Upload Your Excel Workbook

- **Local use:** Place `Quotation Details-latest.xlsx` in the project folder (or set `EXCEL_FILE_PATH` in `.env`) and start the app. It connects automatically.
- **Upload / Replace:** Click **Upload Excel** in the top bar, choose a `.xlsx` file, review the detected worksheet name, record count, Sales Person list, and Dealer list, then click **Confirm & Activate Workbook**. _(A backup of any existing workbook is saved automatically before replacement.)_

### 2. Enter Customer Quotation Details

1. Choose **Salutation** (`Mr.`, `Ms.`, `Mrs.`, `M/s.`, `Dr.`, `Arch.`, etc.) and enter **Customer** name.
2. Enter the **Address**.
   - Click **Locate & Verify on Map** to search the address on an interactive map, drop/drag a pin to verify exactness (building, street, sector, or city level), and click **Use Address** to populate a clean, detailed address.
   - If you are offline, built-in Indian city, state, PIN, and spelling checks still work automatically.
3. Enter the 10-digit Indian **Mob. No.** (spaces, hyphens, or `+91` are cleaned automatically) and optional **E-mail**.
4. Type in the **Sales Person** (required) or **Dealer** (optional) search bar to filter the dropdown live and select a matching name.
   - If a new Sales Person or Dealer is missing from the dropdown, click **`+ Add New`** beside that field to add and save it.
   - Known Dealer names are automatically blocked from being added as a Sales Person.
5. Pick the **Date** (shown as `DD-MM-YYYY`) and add **Remarks** if needed. **Offer No.** is intentionally left blank for new entries.

### 3. Validate, Review & Save

1. Click **Validate & Check** to inspect address completeness and scan the workbook for duplicates before saving.
2. Review the right-hand panel:
   - **Mobile Duplicate (Blocked):** Shows every matching Excel row and full 10-column record. Cannot be inserted.
   - **Address Duplicate (Blocked):** Same address (`>= 95%` match) under the same Sales Person. Cannot be inserted.
   - **Area Ownership Conflict (Manual Review):** Same address (`>= 95%` match) under a _different_ Sales Person. Displays both Sales Persons and the existing record; tick the confirmation box and click **Confirm Review & Insert Record** only after verifying.
   - **Possible Duplicate / Variation (Manual Review):** Flags `85–94%` address similarity, exact e-mail matches, or similar customer names in the same city/locality.
   - **Clear:** Click **Save Record to Excel** to append the row safely.
3. Click **Download Updated Excel** anytime to download the latest `.xlsx` workbook.

---

## How It Works

Every submission passes through a strict priority pipeline before touching the Excel file:

```mermaid
flowchart TD
    A["Form Submission / Check"] --> B["Field & Format Validation<br/>(10-digit Indian Mobile, Date, Approved Sales Person/Dealer)"]
    B --> C["Priority 1: Exact Normalized Mobile Check<br/>(Handles +91, 0, spaces, multi-number cells)"]
    C -->|Match found| D["HARD BLOCK<br/>Show all matching sheets & Excel rows"]
    C -->|No match| E["Priority 2: Normalized Address + Sales Person<br/>(Exact + RapidFuzz + House/Block/Sector/City/PIN)"]
    E -->|">= 95% + Same Sales Person"| F["HARD BLOCK<br/>Address Duplicate"]
    E -->|">= 95% + Different Sales Person"| G["AREA OWNERSHIP CONFLICT<br/>Require manual review"]
    E -->|"85-94% Address, Exact Email,<br/>or Same Name + City"| H["POSSIBLE VARIATION ALERT<br/>Require manual review"]
    E -->|No match| I["Acquire File Lock -> Re-read Disk -> Re-check<br/>-> Backup -> Atomic OpenPyXL Append"]
```

### Smart Protections Built In

- **Clever-Variation Protection:** Catches attempts to re-submit an existing lead by changing casing, punctuation, word order (`Sec-93` vs `Sector 93`), state/city spellings (`Panjab` -> `Punjab`, `Gurgaon` -> `Gurugram`, `Allahabad` -> `Prayagraj`), omitting mobile numbers while keeping customer + city, or reusing an e-mail.
- **No False City-Only Blocks:** Two different customers in the same city (e.g., `"Chandigarh"` vs `"Chandigarh"` or `"Block A"` vs `"Block B"`) are **not** falsely flagged as duplicates.
- **Concurrency & Crash Safety:** When saving, the app acquires a `FileLock`, re-reads the latest workbook from disk to block simultaneous duplicate submissions, saves a timestamped backup, writes to a temporary copy using `OpenPyXL`, verifies the written row, and atomically replaces the active workbook (`os.replace`).

---

### Column Schema (Columns A–J)

| Col   | Header                 | Requirement & Storage Behavior                                                                  |
| ----- | ---------------------- | ----------------------------------------------------------------------------------------------- |
| **A** | _(Blank / Salutation)_ | Dropdown (`Mr.`, `Ms.`, `Mrs.`, `M/s.`, `Dr.`, `Arch.`, etc.)                                   |
| **B** | `Customer`             | Required customer or company name                                                               |
| **C** | `Address`              | Required multiline address; normalized only during comparison (original text preserved)         |
| **D** | `Mob. No.`             | Required 10-digit Indian mobile; stored cleanly without scientific notation                     |
| **E** | `E-mail`               | Optional; checked for format and exact duplicate e-mail matches                                 |
| **F** | `Sales Person`         | Required; spell-corrected canonical list + workbook entries (**strictly excludes all Dealers**) |
| **G** | `Offer No.`            | Always kept **blank** for new entries                                                           |
| **H** | `Dealer`               | Optional; spell-corrected canonical Dealer list + workbook entries                              |
| **I** | `Remarks`              | Optional notes                                                                                  |
| **J** | `Date`                 | Calendar picker (`DD-MM-YYYY`), stored as an Excel date (`dd-mm-yyyy`)                          |

### Where Data Is Stored

- **Active Workbook:** `EXCEL_FILE_PATH` (defaults locally to `Quotation Details-latest.xlsx`; on Render `/data/Quotation Details-latest.xlsx`).
- **Automatic Backups:** Stored inside `DATA_DIR/backups/` before every insert or workbook replacement (retains the latest 20 backups).
- **Custom Added Names:** New Sales Persons or Dealers added via `+ Add New` are saved in `DATA_DIR/custom_entities.json` so they persist across restarts.

---

## Quick Start

### Run Locally

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

### Deploy on Render

1. Use the included `render.yaml` (Python 3.12, single worker `--workers 1`, health check `/health`).
2. Mount a **Persistent Disk** at `/data` and set:
   - `DATA_DIR=/data`
   - `EXCEL_FILE_PATH=/data/Quotation Details-latest.xlsx`
3. Open the deployed URL and upload `Quotation Details-latest.xlsx` once—all future entries and backups persist on `/data` across restarts.
