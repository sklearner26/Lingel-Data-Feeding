# Excel Workbook Schema Report (`Quotation Details-latest.xlsx`)

## 1. Worksheets Discovered
| Worksheet Name | State | Customer Data Rows | Date Range | Role |
|---|---|---|---|---|
| `Start From-67378- Offer No.` | Visible | 18,491 | `2024-05-10` to `27-11-2026` | **Primary Active Worksheet** (new records appended here) |
| `Sheet1` | Visible (Active in file) | 4,916 | `2023-07-08` to `16-05-2025` | **Historical Worksheet** (scanned for duplicate detection; 4,380+ unique historical offers) |
| `Sheet3` | Visible | 10 | `2024-05-10` to `2024-05-13` | Legacy sample copy of first 10 rows of `Start From-67378- Offer No.` |

> **Important structural notes:**
> - `Start From-67378- Offer No.` contains 5 date-only placeholder rows (e.g., row `2190`, rows `18495–18498`) and 556 trailing blank rows up to `max_row=19053`, plus 10 rows (`8919–8928`) with a leave note in an extra column beyond column J.
> - New records MUST be inserted right after the last actual customer data row (row `18494`, or overwriting/preceding trailing empty/date-only placeholder rows carefully — specifically after the last row containing customer/offer/mobile/address data, or at `last_data_row + 1` while preserving sheet structure). Actually, let's verify rows `18494–18500` so we never overwrite a date-only row silently or insert 500 rows below blank rows! Inserting at `last_customer_row + 1` if empty, or appending cleanly right after `18494` (skipping blank rows) — even better: if `18495..18498` only have `27-11-2026` in Date, inserting at `max_populated_row + 1` (`18499`) keeps `18495-18498` untouched and avoids putting data at row `19054`!

## 2. Actual Column Headers (Row 1, Columns A–J)
| Col | Raw Excel Header | Logical Field | Observed Data Types & Notes |
|---|---|---|---|
| A | `None` (Blank header) | `Salutation` | Strings (`Mr.`, `Mr`, `Mr .`, `Mrs.`, `Ms.`, `M/s.`, `M/S`, `Dr.`, `Arch.`, `Ar.`, etc.); 1,034 blanks in primary sheet |
| B | `Customer` | `Customer` | Customer/Company name string; 27 blanks in primary sheet |
| C | `Address` | `Address` | Free-text Indian addresses, often abbreviated or city-only; 1,570 blanks in primary sheet |
| D | `Mob. No.` | `Mob. No.` | Stored mostly as `float` (e.g. `9876141557.0`), some `str` with multiple numbers (`9818291893 - 9953530027`, `9915002020 & 9815910063`), `11`-digit `91...`, `9`-digit typos, or `#ERROR!`/`F` |
| E | `E-mail` | `E-mail` | Mostly blank (15,173 blanks in primary sheet) |
| F | `Sales Person` | `Sales Person` | 213 raw string variants (mixed casing, typos like `Parphul`, `Mohmad Aziz`, `Gowthman T`, `Srikant G`, and some dealer names mixed in) |
| G | `Offer No.` | `Offer No.` | Strings like `85784/1`; some cells in `Sheet1` carry corrupt date number formats (`#VALUE!` / out-of-range serials) — always blank for new records |
| H | `Dealer` | `Dealer` | 176 raw string variants (typos/casing variants like `Saifen Bauhaus LLP`, `Mad Over Mateel`, `Aakarshan Funiture`, `KB Instalation Services`) |
| I | `Remarks` | `Remarks` | Mostly blank (18,063 blanks in primary sheet) |
| J | `Date` | `Date` | Mixed `datetime.datetime` (format `d-mmmm-yy` / `d-mmm-yy`) and `DD-MM-YYYY` strings (`'27-11-2026'`) |

## 3. Canonical Sales Person & Dealer Lists
- Cleaned and spell-corrected canonical lists are derived from the user-supplied master lists merged with canonicalized non-dealer entries, strictly ensuring **no dealer names appear in the Sales Person list**.
- Alias normalization maps raw workbook spelling variants (e.g., `Gowthman T` -> `Gowthaman T.`, `Mohmad Aziz` -> `Mohammad Aziz`, `Abhishek Patak` -> `Abhishek Pathak`, `Kuldeep Khatan` -> `Kuldeep Khetan`, `Mad Over Mateel` -> `Mad Over Metal`, `Aakarshan Funiture` -> `Aakarshan Furniture`) cleanly for dropdowns and duplicate matching without altering existing Excel cells.
