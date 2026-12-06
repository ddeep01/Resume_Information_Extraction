import hashlib
import shutil
from pathlib import Path
from typing import List
from fastapi import APIRouter, HTTPException, UploadFile, File

from backend.app.config import settings
from backend.app.schemas.recruiter import CreateSessionRequest, SessionResponse
from backend.app.schemas.results import ProcessingStatusResponse
from backend.app.services.session_service import SessionService
from backend.app.services.zip_service import SUPPORTED_RESUME_EXTENSIONS
from backend.app.workers.processing_worker import start_background_processing

MAX_INDIVIDUAL_FILE_BYTES = 25 * 1024 * 1024  # 25 MB per resume file

router = APIRouter(prefix="/sessions", tags=["Recruitment Sessions"])
session_service = SessionService()

@router.post("", response_model=SessionResponse, status_code=201)
def create_session(request: CreateSessionRequest):
    return session_service.create_session(request)

@router.get("", response_model=List[SessionResponse])
def list_sessions():
    return session_service.list_sessions()

@router.get("/{session_id}", response_model=SessionResponse)
def get_session(session_id: str):
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session

@router.post("/{session_id}/upload", response_model=SessionResponse)
def upload_resumes(session_id: str, file: UploadFile = File(...)):
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip files are supported")

    session_dir = settings.SESSIONS_DIR / session_id / "uploaded"
    session_dir.mkdir(parents=True, exist_ok=True)
    target_zip = session_dir / "resumes.zip"

    with open(target_zip, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    session_service.update_session_status(session_id, "UPLOADED", "ZIP_UPLOADED")
    return session_service.get_session(session_id)


@router.post("/{session_id}/upload_files", response_model=SessionResponse)
async def upload_individual_resumes(session_id: str, files: List[UploadFile] = File(...)):
    """
    Upload one or more individual resume files (.pdf, .docx, .txt) for a session.
    Validates file types/sizes and deduplicates identical content by SHA-256 hash.
    """
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if not files:
        raise HTTPException(status_code=400, detail="At least one resume file must be provided")

    upload_dir = settings.SESSIONS_DIR / session_id / "uploaded_files"
    upload_dir.mkdir(parents=True, exist_ok=True)

    # Track hashes of already stored files to skip exact duplicates
    seen_hashes = set()
    for existing_file in upload_dir.iterdir():
        if existing_file.is_file():
            seen_hashes.add(hashlib.sha256(existing_file.read_bytes()).hexdigest())

    for upload_file in files:
        safe_name = Path(upload_file.filename or "").name
        if not safe_name:
            raise HTTPException(status_code=400, detail="Uploaded file is missing a valid filename")

        ext = Path(safe_name).suffix.lower()
        if ext not in SUPPORTED_RESUME_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file format for '{safe_name}'. Allowed formats: .pdf, .docx, .txt"
            )

        content = await upload_file.read()
        if not content:
            raise HTTPException(status_code=400, detail=f"Uploaded file '{safe_name}' is empty")
        if len(content) > MAX_INDIVIDUAL_FILE_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"Uploaded file '{safe_name}' exceeds the 25 MB size limit"
            )

        content_hash = hashlib.sha256(content).hexdigest()
        if content_hash in seen_hashes:
            continue  # Skip exact duplicate file content
        seen_hashes.add(content_hash)

        # Disambiguate filename collision when content differs
        target_path = upload_dir / safe_name
        counter = 1
        while target_path.exists():
            stem = Path(safe_name).stem
            target_path = upload_dir / f"{stem}_{counter}{ext}"
            counter += 1

        target_path.write_bytes(content)

    stored_count = sum(1 for p in upload_dir.iterdir() if p.is_file())
    if stored_count == 0:
        raise HTTPException(status_code=400, detail="No valid resume files were stored")

    session_service.update_session_status(session_id, "UPLOADED", "FILES_UPLOADED", total=stored_count)
    return session_service.get_session(session_id)


@router.post("/{session_id}/start", response_model=ProcessingStatusResponse)
def start_processing(session_id: str):
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    uploaded_zip = settings.SESSIONS_DIR / session_id / "uploaded" / "resumes.zip"
    uploaded_files_dir = settings.SESSIONS_DIR / session_id / "uploaded_files"
    has_individual_files = uploaded_files_dir.exists() and any(p.is_file() for p in uploaded_files_dir.iterdir())

    if not uploaded_zip.exists() and not has_individual_files:
        raise HTTPException(status_code=400, detail="No uploaded resumes.zip or individual resume files found for session")

    session_service.update_session_status(session_id, "PROCESSING", "STARTING")
    start_background_processing(session_id)

    return ProcessingStatusResponse(
        session_id=session_id,
        status="PROCESSING",
        stage="STARTING",
        total=session.total_candidates,
        processed=0,
        failed=0,
        shortlisted=0,
        percentage=0.0
    )

@router.get("/{session_id}/status", response_model=ProcessingStatusResponse)
def get_processing_status(session_id: str):
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    total = session.total_candidates or 1
    pct = round((session.processed_candidates / total) * 100.0, 1) if session.total_candidates > 0 else 0.0
    if session.processing_status == "COMPLETED":
        pct = 100.0

    return ProcessingStatusResponse(
        session_id=session_id,
        status=session.processing_status,
        stage=session.current_stage or "INITIAL",
        total=session.total_candidates,
        processed=session.processed_candidates,
        failed=session.failed_candidates,
        shortlisted=session.shortlisted_candidates,
        percentage=pct
    )

@router.delete("/clear")
def clear_all_data():
    return session_service.clear_all_data()

@router.delete("/{session_id}")
def delete_session(session_id: str):
    success = session_service.delete_session(session_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return {"status": "success", "message": f"Session {session_id} deleted successfully"}


