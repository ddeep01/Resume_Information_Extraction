import csv
import io
import json
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from backend.app.config import settings
from backend.app.schemas.candidate import CandidateSchema
from backend.app.schemas.results import CandidateListResponse
from backend.app.services.candidate_service import CandidateService
from backend.app.services.session_service import SessionService
from backend.app.services.results_exporter import ResultsExporter

router = APIRouter(prefix="/sessions/{session_id}", tags=["Candidates"])
candidate_service = CandidateService()
session_service = SessionService()

@router.get("/candidates", response_model=CandidateListResponse)
def list_candidates(
    session_id: str,
    search: Optional[str] = Query(None, description="Search candidate name, email, or designation"),
    status: Optional[str] = Query(None, description="Filter: shortlisted | eligible | ineligible"),
    sort_by: Optional[str] = Query("final_score", description="Sort: final_score | rank | name")
):
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    candidates = candidate_service.get_session_candidates(session_id, search=search, status_filter=status, sort_by=sort_by)
    eligible_count = sum(1 for c in candidates if c.shortlisting.eligible)
    shortlisted_count = sum(1 for c in candidates if c.shortlisting.shortlisted)

    return CandidateListResponse(
        session_id=session_id,
        total=len(candidates),
        eligible_count=eligible_count,
        shortlisted_count=shortlisted_count,
        candidates=candidates
    )

@router.get("/shortlist", response_model=CandidateListResponse)
def get_shortlist(session_id: str):
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    candidates = candidate_service.get_session_candidates(session_id, status_filter="shortlisted", sort_by="rank")
    return CandidateListResponse(
        session_id=session_id,
        total=len(candidates),
        eligible_count=len(candidates),
        shortlisted_count=len(candidates),
        candidates=candidates
    )

@router.get("/candidates/{candidate_id}", response_model=CandidateSchema)
def get_candidate_detail(session_id: str, candidate_id: str):
    candidate = candidate_service.get_candidate(session_id, candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return candidate

@router.get("/failed_candidates")
def get_failed_candidates(session_id: str):
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    failed_list = candidate_service.get_failed_candidates(session_id)
    manual_screening_list = [
        f for f in failed_list
        if "manual screening required" in str(f.get("error") or "").lower()
    ]
    processing_failed_list = [
        f for f in failed_list
        if "manual screening required" not in str(f.get("error") or "").lower()
    ]
    return {
        "session_id": session_id,
        "failed_count": len(failed_list),
        "manual_screening_count": len(manual_screening_list),
        "processing_failed_count": len(processing_failed_list),
        "failed_candidates": failed_list
    }

@router.get("/report")
def download_session_report(
    session_id: str,
    format: str = Query("md", description="Report format: md | json | csv")
):
    session = session_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    fmt = format.lower().strip()
    if fmt not in ("md", "json", "csv"):
        raise HTTPException(status_code=400, detail="Unsupported format. Use md, json, or csv.")

    candidates = candidate_service.get_session_candidates(session_id, sort_by="final_score")
    cand_dicts = [c.model_dump() for c in candidates]

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Rank", "Candidate ID", "Full Name", "Email", "Designation",
            "Source File", "Eligible", "Shortlisted", "Education Score",
            "Publication Score", "Academic Exp Score", "Industry Exp Score",
            "Final Score", "Reasons"
        ])
        for c in candidates:
            s = c.shortlisting
            p = c.personal_information
            writer.writerow([
                s.rank if s.rank is not None else "",
                c.candidate_id,
                p.full_name or "",
                p.email or "",
                p.current_designation or "",
                c.source_file,
                "Yes" if s.eligible else "No",
                "Yes" if s.shortlisted else "No",
                round(s.education_score * 100, 1),
                round(s.publication_score * 100, 1),
                round(s.academic_experience_score * 100, 1),
                round(s.industry_experience_score * 100, 1),
                round(s.final_score, 2),
                "; ".join(s.reasons or [])
            ])
        return Response(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{session_id}_report.csv"'}
        )

    res_dir = settings.RESULTS_DIR / session_id
    target_file = res_dir / ("shortlisting_and_top2_result.md" if fmt == "md" else "shortlisting_and_top2_result.json")
    if not target_file.exists():
        ResultsExporter.export_session_results(session.model_dump(), cand_dicts)

    content = target_file.read_text(encoding="utf-8")
    media_type = "text/markdown; charset=utf-8" if fmt == "md" else "application/json; charset=utf-8"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{session_id}_report.{fmt}"'}
    )

