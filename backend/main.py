"""FastAPI application entrypoint for Smart Quotation Data Feeding."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
import threading
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from backend.catalog import CANONICAL_DEALERS, CANONICAL_SALES_PERSONS, canonicalize_dealer, canonicalize_sales_person, is_dealer_name
from backend.config import BASE_DIR, SALUTATION_OPTIONS
from backend.excel.excel_reader import get_cached_workbook_data
from backend.excel.workbook_manager import WorkbookManager
from backend.services.geocode_service import (
    lookup_area_details,
    reverse_geocode_location,
    search_address_location,
)
from backend.services.submission_service import SubmissionService
from backend.sheets.google_sheets_reader import GoogleSheetsReader, compute_snapshot_next_row

FRONTEND_DIR = BASE_DIR / "frontend"
TEMPLATES = Jinja2Templates(directory=str(FRONTEND_DIR / "templates"))


class AddressVerificationMeta(BaseModel):
    original_address: str | None = ""
    standardized_address: str | None = ""
    latitude: float | None = None
    longitude: float | None = None
    pin_adjusted: bool = False
    location_details: dict[str, Any] = Field(default_factory=dict)


class QuotationPayload(BaseModel):
    salutation: str | None = ""
    customer: str = ""
    address: str = ""
    mobile: str = ""
    email: str | None = ""
    sales_person: str = ""
    offer_no: str | None = ""
    dealer: str | None = ""
    remarks: str | None = ""
    date: str = ""
    target_row: int | None = Field(default=None, ge=2)
    confirm_manual_review: bool = False
    address_verification: AddressVerificationMeta | None = None


class ConfirmUploadPayload(BaseModel):
    staging_token: str = Field(..., min_length=1)


class AddCatalogPayload(BaseModel):
    kind: str = Field(..., pattern="^(sales_person|dealer)$")
    name: str = Field(..., min_length=1, max_length=120)


def create_app(
    manager: WorkbookManager | None = None,
    sheets_reader: GoogleSheetsReader | None = None,
) -> FastAPI:
    wb_manager = manager or WorkbookManager()
    # In default production/local startup (manager is None), auto-wire GoogleSheetsReader if configured.
    # In isolated unit tests passing a custom manager, keep sheets_reader None unless explicitly passed.
    gs_reader = sheets_reader if sheets_reader is not None else (GoogleSheetsReader() if manager is None else None)
    submission_service = SubmissionService(wb_manager, sheets_reader=gs_reader)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Auto-connect to Google Sheet on startup and populate local Render cache in background
        if manager is None and gs_reader is not None and gs_reader.is_configured():
            threading.Thread(
                target=lambda: gs_reader.fetch_snapshot(force_refresh=True),
                daemon=True,
            ).start()
        yield

    app = FastAPI(
        title="Smart Quotation Data Feeding",
        description="Auto-connected Google Sheets + Excel duplicate detection with local cache & data viewer.",
        version="1.2.0",
        lifespan=lifespan,
    )

    app.state.workbook_manager = wb_manager
    app.state.sheets_reader = gs_reader
    app.state.submission_service = submission_service

    static_dir = FRONTEND_DIR / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        return TEMPLATES.TemplateResponse(request, "index.html")

    @app.get("/health")
    async def health():
        available = wb_manager.is_available()
        info: dict[str, Any] = {
            "status": "ok",
            "workbook_available": available,
            "workbook_name": wb_manager.active_path.name if available else None,
        }
        if available:
            cached = get_cached_workbook_data(wb_manager.active_path)
            if cached is not None:
                info["primary_sheet"] = cached.primary_sheet
                info["total_records"] = cached.primary_record_count
        return info

    def _gsheet_status(force_refresh: bool = False) -> dict[str, Any]:
        if gs_reader is None:
            return {
                "configured": False,
                "connected": False,
                "spreadsheet_url": "",
                "spreadsheet_title": None,
                "total_records": 0,
                "sheets": [],
                "synced_at_iso": None,
                "from_local_cache": False,
                "error": "Google Sheet reader unavailable.",
            }
        if not gs_reader.is_configured():
            return {
                "configured": False,
                "connected": False,
                "credential_source": gs_reader.credential_source(),
                "spreadsheet_url": gs_reader.sheet_url,
                "spreadsheet_title": None,
                "total_records": 0,
                "sheets": [],
                "synced_at_iso": None,
                "from_local_cache": False,
                "error": "Google Sheet credentials not configured yet.",
            }
        snap = gs_reader.fetch_snapshot(force_refresh=force_refresh)
        active_sheet, next_blank_row = (
            (snap.primary_sheet, snap.next_blank_row)
            if snap.primary_sheet and snap.next_blank_row
            else compute_snapshot_next_row(snap)
        )
        return {
            "configured": True,
            "connected": snap.connected,
            "credential_source": gs_reader.credential_source(),
            "spreadsheet_url": gs_reader.sheet_url,
            "spreadsheet_title": snap.spreadsheet_title,
            "total_records": snap.total_records,
            "sheets": snap.sheets_summary,
            "primary_sheet": active_sheet,
            "next_blank_row": next_blank_row,
            "synced_at_iso": snap.synced_at_iso,
            "from_local_cache": snap.from_local_cache,
            "error": snap.error,
        }

    @app.get("/api/status")
    async def api_status(
        refresh_google_sheet: bool = Query(False),
    ):
        gs_info = _gsheet_status(force_refresh=refresh_google_sheet)
        if refresh_google_sheet:
            submission_service.invalidate_record_index()
        if not wb_manager.is_available():
            custom = wb_manager.load_custom_entities()
            sales_set = {sp for sp in CANONICAL_SALES_PERSONS if sp and not is_dealer_name(sp)}
            for sp in custom["sales_persons"]:
                if sp and not is_dealer_name(sp):
                    sales_set.add(canonicalize_sales_person(sp))
            dealer_set = set(CANONICAL_DEALERS)
            for d in custom["dealers"]:
                if d:
                    dealer_set.add(canonicalize_dealer(d))
            return {
                "workbook_available": False,
                "workbook_name": wb_manager.active_path.name,
                "primary_sheet": gs_info.get("primary_sheet"),
                "next_blank_row": gs_info.get("next_blank_row"),
                "total_records": 0,
                "total_scanned_records": 0,
                "sheets": [],
                "sales_persons": sorted(sales_set, key=str.lower),
                "dealers": sorted(dealer_set, key=str.lower),
                "salutations": list(SALUTATION_OPTIONS),
                "google_sheet": gs_info,
            }
        try:
            wb_data = wb_manager.get_workbook_data(use_cache=True)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to read workbook: {exc}") from exc

        excel_next_row = max(
            (int(r["_row_number"]) for r in wb_data.records if r["_sheet_name"] == wb_data.primary_sheet),
            default=1,
        ) + 1
        active_next_row = (
            gs_info.get("next_blank_row")
            if gs_info.get("connected") and gs_info.get("next_blank_row")
            else excel_next_row
        )
        return {
            "workbook_available": True,
            "workbook_name": wb_manager.active_path.name,
            "primary_sheet": gs_info.get("primary_sheet") if gs_info.get("connected") else wb_data.primary_sheet,
            "next_blank_row": active_next_row,
            "total_records": wb_data.primary_record_count,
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
            "sales_persons": wb_data.sales_persons,
            "dealers": wb_data.dealers,
            "salutations": wb_data.salutations,
            "google_sheet": gs_info,
        }

    @app.post("/api/sheets/refresh")
    async def refresh_google_sheet():
        if gs_reader is None or not gs_reader.is_configured():
            gs_info = _gsheet_status(force_refresh=False)
            return {
                "ok": False,
                "needs_credentials": True,
                "google_sheet": gs_info,
            }
        gs_info = _gsheet_status(force_refresh=True)
        submission_service.invalidate_record_index()
        return {
            "ok": bool(gs_info["connected"] and not gs_info.get("error")),
            "needs_credentials": False,
            "google_sheet": gs_info,
        }

    @app.post("/api/sheets/connect")
    async def connect_google_sheet(
        sheet_url: str = Form(""),
        credentials_json: str = Form(""),
        credentials_file: UploadFile | None = File(None),
    ):
        target_reader = gs_reader or GoogleSheetsReader(
            cache_path=wb_manager.data_dir / "gsheet_cache.json",
            saved_credentials_path=wb_manager.data_dir / "google_credentials.json",
            saved_config_path=wb_manager.data_dir / "google_sheet_config.json",
        )
        raw_creds = credentials_json.strip()
        if credentials_file is not None and credentials_file.filename:
            raw_bytes = await credentials_file.read()
            if len(raw_bytes) > 512 * 1024:
                raise HTTPException(status_code=400, detail="Credential JSON file is too large.")
            raw_creds = raw_bytes.decode("utf-8")

        try:
            target_reader.save_credentials_and_url(
                sheet_url=sheet_url or target_reader.sheet_url,
                credentials_raw=raw_creds or None,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not target_reader.is_configured():
            raise HTTPException(status_code=400, detail="Please provide a Google service account JSON file or JSON text.")

        snap = target_reader.fetch_snapshot(force_refresh=True)
        if gs_reader is None:
            submission_service.sheets_reader = target_reader
        submission_service.invalidate_record_index()
        active_sheet, next_blank_row = compute_snapshot_next_row(snap)
        return {
            "ok": snap.connected,
            "google_sheet": {
                "configured": True,
                "connected": snap.connected,
                "spreadsheet_url": target_reader.sheet_url,
                "spreadsheet_title": snap.spreadsheet_title,
                "total_records": snap.total_records,
                "sheets": snap.sheets_summary,
                "primary_sheet": active_sheet,
                "next_blank_row": next_blank_row,
                "synced_at_iso": snap.synced_at_iso,
                "from_local_cache": snap.from_local_cache,
                "error": snap.error,
            },
        }

    @app.get("/api/records")
    async def list_all_records(
        search: str = Query("", max_length=200),
        source: str = Query("all"),
        sheet: str = Query(""),
        row_number: str = Query("", max_length=40),
        salutation: str = Query("", max_length=40),
        customer: str = Query("", max_length=120),
        address: str = Query("", max_length=200),
        mobile: str = Query("", max_length=60),
        email: str = Query("", max_length=120),
        sales_person: str = Query("", max_length=120),
        offer_no: str = Query("", max_length=80),
        dealer: str = Query("", max_length=120),
        remarks: str = Query("", max_length=200),
        date: str = Query("", max_length=60),
        order: str = Query("newest"),
        page: int = Query(1, ge=1),
        page_size: int = Query(50, ge=1, le=200),
        refresh_google_sheet: bool = Query(False),
    ):
        return submission_service.list_records(
            search=search,
            source=source,
            sheet=sheet,
            row_number=row_number,
            salutation=salutation,
            customer=customer,
            address=address,
            mobile=mobile,
            email=email,
            sales_person=sales_person,
            offer_no=offer_no,
            dealer=dealer,
            remarks=remarks,
            date=date,
            order=order,
            page=page,
            page_size=page_size,
            refresh_google_sheet=refresh_google_sheet,
        )

    @app.post("/api/upload/inspect")
    async def inspect_upload(file: UploadFile = File(...)):
        content = await file.read()
        try:
            preview = wb_manager.stage_and_inspect_upload(file.filename or "", content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid Excel workbook: {exc}") from exc
        return preview

    @app.post("/api/upload/confirm")
    async def confirm_upload(payload: ConfirmUploadPayload):
        try:
            wb_data = wb_manager.confirm_staged_upload(payload.staging_token)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not activate workbook: {exc}") from exc
        return {
            "ok": True,
            "message": f"Workbook '{wb_manager.active_path.name}' activated successfully.",
            "primary_sheet": wb_data.primary_sheet,
            "total_records": wb_data.primary_record_count,
            "total_scanned_records": wb_data.total_scanned_records,
            "sales_persons": wb_data.sales_persons,
            "dealers": wb_data.dealers,
            "salutations": wb_data.salutations,
        }

    @app.get("/api/download")
    async def download_workbook():
        if not wb_manager.is_available():
            raise HTTPException(status_code=404, detail="No active Excel workbook available for download.")
        return FileResponse(
            path=str(wb_manager.active_path),
            filename=wb_manager.active_path.name,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @app.post("/api/catalog/add")
    async def add_catalog_entry(payload: AddCatalogPayload):
        try:
            canonical = wb_manager.add_custom_entity(payload.kind, payload.name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        status_data = await api_status()
        return {
            "ok": True,
            "added": canonical,
            "kind": payload.kind,
            "sales_persons": status_data["sales_persons"],
            "dealers": status_data["dealers"],
        }

    @app.post("/api/check")
    async def check_quotation(payload: QuotationPayload):
        result = submission_service.validate_and_check(payload.model_dump())
        return JSONResponse(content=result)

    @app.post("/api/submit")
    async def submit_quotation(payload: QuotationPayload):
        result = submission_service.submit_record(payload.model_dump())
        return JSONResponse(content=result)

    @app.get("/api/geocode")
    def geocode_proxy(
        q: str = Query("", max_length=300),
        alt: str = Query("", max_length=300),
        india: bool = Query(True),
        limit: int = Query(8, ge=1, le=8),
    ):
        try:
            return search_address_location(q, limit=limit, india_only=india, alt_query=alt)
        except Exception:
            return {
                "online": False,
                "cached": False,
                "original_query": q,
                "corrected_query": q,
                "corrections": [],
                "partial_fallback": False,
                "results": [],
                "message": "Address lookup service is temporarily unavailable.",
            }

    @app.get("/api/geocode/search")
    def geocode_search(
        q: str = Query("", max_length=300),
        india: bool = Query(True),
        limit: int = Query(8, ge=1, le=8),
    ):
        try:
            return search_address_location(q, limit=limit, india_only=india)
        except Exception:
            return {
                "online": False,
                "cached": False,
                "original_query": q,
                "corrected_query": q,
                "corrections": [],
                "partial_fallback": False,
                "results": [],
                "message": "Address lookup service is temporarily unavailable.",
            }

    @app.get("/api/geocode/reverse")
    def geocode_reverse(
        lat: float = Query(..., ge=-90.0, le=90.0),
        lon: float = Query(..., ge=-180.0, le=180.0),
        india: bool = Query(False),
    ):
        try:
            return reverse_geocode_location(lat, lon, india_only=india)
        except Exception:
            return {
                "online": False,
                "cached": False,
                "result": None,
                "message": "Reverse geocoding is temporarily unavailable.",
            }

    @app.get("/api/geocode/areas")
    def geocode_areas(
        lat: float = Query(..., ge=-90.0, le=90.0),
        lon: float = Query(..., ge=-180.0, le=180.0),
        pin: str = Query("", max_length=12),
    ):
        try:
            return lookup_area_details(lat=lat, lon=lon, pin=pin)
        except Exception:
            return {
                "cached": False,
                "pin_status": "unavailable",
                "nearby_status": "unavailable",
                "pin_areas": [],
                "nearby_areas": [],
            }

    return app


app = create_app()
