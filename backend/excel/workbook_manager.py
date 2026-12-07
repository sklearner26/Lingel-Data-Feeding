"""Workbook lifecycle manager: path resolution, upload inspection, locking, and custom lists."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from filelock import FileLock

from backend.catalog import canonicalize_dealer, canonicalize_sales_person, is_dealer_name
from backend.config import (
    ACTIVE_WORKBOOK_PATH,
    BACKUP_DIR,
    CUSTOM_ENTITIES_PATH,
    DATA_DIR,
    MAX_UPLOAD_SIZE_BYTES,
)
from backend.excel.excel_reader import WorkbookData, invalidate_cache, load_workbook_data
from backend.excel.excel_writer import create_backup


class WorkbookManager:
    """Manages uploaded Excel workbook access, locking, and custom catalog entries."""

    def __init__(
        self,
        excel_path: Path | None = None,
        data_dir: Path | None = None,
        backup_dir: Path | None = None,
        custom_entities_path: Path | None = None,
    ) -> None:
        self.data_dir = data_dir or DATA_DIR
        self.backup_dir = backup_dir or (self.data_dir / "backups" if data_dir else BACKUP_DIR)
        self.custom_entities_path = custom_entities_path or (
            self.data_dir / "custom_entities.json" if data_dir else CUSTOM_ENTITIES_PATH
        )
        self.active_path = excel_path or (
            self.data_dir / "Quotation Details-latest.xlsx" if data_dir else ACTIVE_WORKBOOK_PATH
        )
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    @property
    def lock_path(self) -> Path:
        return self.data_dir / f"{self.active_path.name}.lock"

    def get_lock(self, timeout: float = 60.0) -> FileLock:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return FileLock(str(self.lock_path), timeout=timeout)

    def is_available(self) -> bool:
        return self.active_path.exists() and self.active_path.is_file()

    def load_custom_entities(self) -> dict[str, list[str]]:
        if not self.custom_entities_path.exists():
            return {"sales_persons": [], "dealers": []}
        try:
            data = json.loads(self.custom_entities_path.read_text(encoding="utf-8"))
            return {
                "sales_persons": list(data.get("sales_persons", [])),
                "dealers": list(data.get("dealers", [])),
            }
        except Exception:
            return {"sales_persons": [], "dealers": []}

    def add_custom_entity(self, kind: str, name: str) -> str:
        """Persist a new custom Sales Person or Dealer name."""
        cleaned = " ".join(name.strip().split())
        if not cleaned:
            raise ValueError("Name cannot be empty.")

        entities = self.load_custom_entities()
        if kind == "sales_person":
            if is_dealer_name(cleaned):
                raise ValueError(f"'{cleaned}' is a Dealer name and cannot be added as a Sales Person.")
            canonical = canonicalize_sales_person(cleaned)
            existing_low = {s.lower() for s in entities["sales_persons"]}
            if canonical.lower() not in existing_low:
                entities["sales_persons"].append(canonical)
        elif kind == "dealer":
            canonical = canonicalize_dealer(cleaned)
            existing_low = {d.lower() for d in entities["dealers"]}
            if canonical.lower() not in existing_low:
                entities["dealers"].append(canonical)
        else:
            raise ValueError("Invalid entity kind.")

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.custom_entities_path.write_text(json.dumps(entities, indent=2), encoding="utf-8")
        return canonical

    def get_workbook_data(self, *, use_cache: bool = True) -> WorkbookData:
        if not self.is_available():
            raise FileNotFoundError(
                f"No active Excel workbook found at '{self.active_path}'. Please upload an .xlsx workbook."
            )
        custom = self.load_custom_entities()
        return load_workbook_data(
            self.active_path,
            use_cache=use_cache,
            extra_sales_persons=custom["sales_persons"],
            extra_dealers=custom["dealers"],
        )

    def stage_and_inspect_upload(self, filename: str, content: bytes) -> dict[str, Any]:
        """Validate uploaded bytes as an .xlsx workbook, stage in data_dir/staging, and return schema preview."""
        if not filename or not filename.lower().endswith(".xlsx"):
            raise ValueError("Only .xlsx Excel files are supported.")
        if len(content) == 0:
            raise ValueError("Uploaded file is empty.")
        if len(content) > MAX_UPLOAD_SIZE_BYTES:
            raise ValueError(
                f"Uploaded file exceeds maximum allowed size of {MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB."
            )

        staging_dir = self.data_dir / "staging"
        staging_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename).name
        staged_path = staging_dir / f"staged_{os.getpid()}_{safe_name}"
        staged_path.write_bytes(content)

        try:
            custom = self.load_custom_entities()
            wb_data = load_workbook_data(
                staged_path,
                use_cache=False,
                extra_sales_persons=custom["sales_persons"],
                extra_dealers=custom["dealers"],
            )
            primary = next(s for s in wb_data.sheets if s.sheet_name == wb_data.primary_sheet)
            return {
                "staging_token": staged_path.name,
                "filename": safe_name,
                "primary_sheet": wb_data.primary_sheet,
                "record_count": wb_data.primary_record_count,
                "total_scanned_records": wb_data.total_scanned_records,
                "sheets": [
                    {
                        "sheet_name": s.sheet_name,
                        "record_count": s.record_count,
                        "headers": s.raw_headers,
                        "latest_date": s.latest_date,
                    }
                    for s in wb_data.sheets
                ],
                "detected_headers": primary.raw_headers,
                "sales_persons": wb_data.sales_persons,
                "dealers": wb_data.dealers,
                "will_replace_existing": self.is_available(),
                "existing_filename": self.active_path.name if self.is_available() else None,
            }
        except Exception:
            if staged_path.exists():
                staged_path.unlink(missing_ok=True)
            raise

    def confirm_staged_upload(self, staging_token: str) -> WorkbookData:
        """Atomically activate a previously staged upload after user confirmation."""
        staging_dir = self.data_dir / "staging"
        staged_path = (staging_dir / Path(staging_token).name).resolve()
        if not staged_path.exists() or staged_path.parent != staging_dir.resolve():
            raise FileNotFoundError("Staged workbook expired or not found. Please upload again.")

        with self.get_lock():
            self.active_path.parent.mkdir(parents=True, exist_ok=True)
            if self.is_available():
                create_backup(self.active_path, self.backup_dir)
            tmp_dest = self.active_path.with_name(f".replace_{os.getpid()}.tmp.xlsx")
            shutil.copy2(staged_path, tmp_dest)
            os.replace(tmp_dest, self.active_path)
            staged_path.unlink(missing_ok=True)
            invalidate_cache(self.active_path)

        return self.get_workbook_data(use_cache=False)
