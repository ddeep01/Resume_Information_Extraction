"""
Seed 6 preprocessed demonstration recruitment sessions directly into the existing
SQLite database (data/app.db) and session/results storage directories using the
project's existing models, services, classifiers, scoring, and exporter.

- Idempotent: never overwrites or deletes existing sessions.
- Uses real resumes from resumes.zip + preprocessed Qwen2.5-7B JSON extractions
  passed through LLMExtractor.normalize_schema & verify_and_clean_data.
- Respects the 25,000-character threshold: oversized resumes are routed to
  flagged/failed resumes (both JSON and SQLite failed_candidates table).
"""

import json
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

from backend.app.classification.institution_classifier import InstitutionClassifier
from backend.app.classification.publication_classifier import PublicationClassifier
from backend.app.config import settings
from backend.app.llm.base import LLMProvider
from backend.app.llm.extraction import LLMExtractor
from backend.app.models.database import get_db_connection, init_db
from backend.app.pipeline.orchestrator import ExtractionOrchestrator
from backend.app.schemas.candidate import is_secondary_education
from backend.app.services.candidate_service import CandidateService
from backend.app.services.results_exporter import ResultsExporter
from backend.app.services.session_service import SessionService
from backend.app.shortlisting.eligibility import evaluate_candidate_eligibility
from backend.app.shortlisting.ranking import rank_and_shortlist_candidates
from backend.app.shortlisting.scoring import (
    calculate_academic_experience_score,
    calculate_education_score,
    calculate_final_score,
    calculate_industry_experience_score,
    calculate_publication_score,
)


class _NoOpProvider(LLMProvider):
    def generate(self, prompt: str, system: Optional[str] = None) -> str:
        return "{}"


CLEAN_RESUME_POOL: List[str] = [
    "A_Mitesh CV.pdf",
    "Afzal Beg (Resume).pdf",
    "AH CV.pdf",
    "Anibrata Pal_Resume.pdf",
    "BResume-Summary2023_jul24.pdf",
    "Curriculum_Vitae_Rakesh.pdf",
    "CV Updated 20240416.pdf",
    "CV-Anurag Choudhary.pdf",
    "CV.pdf",
    "cv_aakash_daiict.pdf",
    "CV_Arghya_Maity.pdf",
    "CV_Chandan.pdf",
    "CV_CSE_ASHISH SONI .pdf",
    "CV_DAIICT.pdf",
    "CV_RakeshBhatnagar_July 2024.pdf",
    "Dhwanil G_CV (2024).pdf",
    "Dr. Akash Thakkar_CV.pdf",
    "Dr. CVR Latest CV with scholars status 261224.pdf",
    "Dr. Dharmendra Pathak_Resume.pdf",
    "Dr.-Aju-Aravind- C V.pdf",
    "Lokendra_CV_Revised1_DAIICT.pdf",
    "Priya Ranjan Sahoo CV.pdf",
    "Priyanka Sharma_CV.pdf",
    "Resume SPK final.pdf",
    "Resume-09-05-2024.pdf",
    "RESUME.pdf",
    "Resume_Kritishnu Sanyal.pdf",
    "Snehamoy_P_CV.pdf",
    "Sourabh Pal (1).pdf",
    "Sujit Sangram Sahoo_E Ph. D..pdf",
    "Swapnil Shukla_CV & Docs.pdf",
    "Vijay_CV4DAIICT.pdf",
]

SESSION_CONFIGS: List[Dict[str, Any]] = [
    {
        "session_id": "SES-2026-0001",
        "job_title": "Assistant Professor - Interdisciplinary Engineering & Sciences",
        "job_description": "Faculty recruitment for Engineering, Computing, and Applied Sciences.",
        "required_degree": "PhD",
        "required_specialization": "Any",
        "minimum_experience": 2.0,
        "minimum_publications": 2,
        "publication_window_years": 7,
        "top_n": 6,
        "scoring_weights": {
            "education": 0.35,
            "publication": 0.30,
            "academic_experience": 0.20,
            "industry_experience": 0.15,
        },
        "files": CLEAN_RESUME_POOL[:26] + [
            "CV- Amit Parikh (2).pdf",
            "Dibakar_Resume_June_2024.pdf",
        ],
    },
    {
        "session_id": "SES-2026-0002",
        "job_title": "Associate Professor - Research & Development",
        "job_description": "Senior faculty recruitment for sponsored research and academic leadership.",
        "required_degree": "PhD",
        "required_specialization": "Any",
        "minimum_experience": 3.0,
        "minimum_publications": 2,
        "publication_window_years": 7,
        "top_n": 5,
        "scoring_weights": {
            "education": 0.30,
            "publication": 0.35,
            "academic_experience": 0.25,
            "industry_experience": 0.10,
        },
        "files": CLEAN_RESUME_POOL[4:30] + [
            "Dr Keyur_CV.pdf",
            "MKS_CV.pdf",
        ],
    },
    {
        "session_id": "SES-2026-0003",
        "job_title": "Senior Assistant Professor - Applied Sciences",
        "job_description": "Faculty hiring for Applied Physics, Chemistry, Mathematics, and Materials.",
        "required_degree": "PhD",
        "required_specialization": "Any",
        "minimum_experience": 4.0,
        "minimum_publications": 3,
        "publication_window_years": 7,
        "top_n": 5,
        "scoring_weights": {
            "education": 0.35,
            "publication": 0.35,
            "academic_experience": 0.20,
            "industry_experience": 0.10,
        },
        "files": CLEAN_RESUME_POOL[2:] + [
            "Updated CV- Dr Soumen Mukherjee.pdf",
            "CV- Amit Parikh (2).pdf",
            "Dr Keyur_CV.pdf",
        ],
    },
    {
        "session_id": "SES-2026-0004",
        "job_title": "Professor - STEM & Computational Research",
        "job_description": "Senior faculty recruitment for Computational Sciences and Engineering.",
        "required_degree": "PhD",
        "required_specialization": "Any",
        "minimum_experience": 3.0,
        "minimum_publications": 3,
        "publication_window_years": 10,
        "top_n": 6,
        "scoring_weights": {
            "education": 0.30,
            "publication": 0.35,
            "academic_experience": 0.25,
            "industry_experience": 0.10,
        },
        "files": CLEAN_RESUME_POOL[:28] + [
            "Dibakar_Resume_June_2024.pdf",
            "Updated CV- Dr Soumen Mukherjee.pdf",
        ],
    },
    {
        "session_id": "SES-2026-0005",
        "job_title": "Lecturer & Research Associate - Quantitative Sciences",
        "job_description": "Teaching and research associate position in Quantitative & Computing disciplines.",
        "required_degree": "M.Sc.",
        "required_specialization": "Any",
        "minimum_experience": 2.0,
        "minimum_publications": 1,
        "publication_window_years": 5,
        "top_n": 6,
        "scoring_weights": {
            "education": 0.35,
            "publication": 0.25,
            "academic_experience": 0.20,
            "industry_experience": 0.20,
        },
        "files": CLEAN_RESUME_POOL[3:] + [
            "MKS_CV.pdf",
            "Dr Keyur_CV.pdf",
        ],
    },
    {
        "session_id": "SES-2026-0006",
        "job_title": "Assistant Professor - Systems, Computing & Analytics",
        "job_description": "Faculty hiring for Systems, Data Analytics, and Communications.",
        "required_degree": "PhD",
        "required_specialization": "Any",
        "minimum_experience": 2.5,
        "minimum_publications": 1,
        "publication_window_years": 6,
        "top_n": 5,
        "scoring_weights": {
            "education": 0.30,
            "publication": 0.30,
            "academic_experience": 0.25,
            "industry_experience": 0.15,
        },
        "files": CLEAN_RESUME_POOL[:27] + [
            "CV- Amit Parikh (2).pdf",
            "MKS_CV.pdf",
            "Updated CV- Dr Soumen Mukherjee.pdf",
        ],
    },
]


def _find_zip_path() -> Path:
    candidates = [
        Path("/Users/angel/.gemini/antigravity/brain/c11bcf2c-49f6-4a10-b659-953fe884830c/.user_uploaded/media_1795775176402_d0903c6b.zip"),
        settings.TEST_RESUMES_DIR / "resumes.zip",
    ]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError("Could not locate resumes.zip")


def _load_qwen_records() -> List[Tuple[str, str, str, Dict[str, Any]]]:
    llm_dir = BASE_DIR / "evaluation" / "result_llm" / "data" / "qwen2.5_7b"
    records = []
    for lf in sorted(llm_dir.glob("R-*.json")):
        d = json.loads(lf.read_text(encoding="utf-8"))
        pi = d.get("personal_information", {})
        records.append((lf.name, (pi.get("full_name") or "").strip(), (pi.get("email") or "").strip(), d))
    return records


def _match_qwen_record(cleaned_text: str, records: List[Tuple[str, str, str, Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    head = cleaned_text[:1500].lower()
    best_score = 0
    best_data = None
    for _, fname, email, d in records:
        score = 0
        if email and email.lower().split(",")[0].strip() in head:
            score += 10
        tokens = [t for t in fname.lower().replace("dr.", "").replace("dr", "").split() if len(t) > 2]
        if tokens and all(t in head for t in tokens):
            score += 5 + len(tokens)
        elif tokens and sum(1 for t in tokens if t in head) >= max(1, len(tokens) - 1):
            score += sum(1 for t in tokens if t in head)
        if score > best_score:
            best_score = score
            best_data = d
    return best_data


def seed_sessions() -> None:
    init_db(settings.DB_PATH)
    session_service = SessionService()
    candidate_service = CandidateService()
    orchestrator = ExtractionOrchestrator()
    extractor = LLMExtractor(provider=_NoOpProvider())
    inst_classifier = InstitutionClassifier()
    inst_classifier.provider = _NoOpProvider()
    inst_classifier.retry_handler.max_retries = 1
    inst_classifier.retry_handler.base_delay = 0.0
    pub_classifier = PublicationClassifier()
    pub_classifier.provider = _NoOpProvider()
    pub_classifier.retry_handler.max_retries = 1
    pub_classifier.retry_handler.base_delay = 0.0

    zip_path = _find_zip_path()
    qwen_records = _load_qwen_records()

    # Extract all PDFs from zip into a temporary directory once
    with tempfile.TemporaryDirectory() as tmp_dir:
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(tmp_dir)

        pdf_by_name: Dict[str, Path] = {}
        for p in Path(tmp_dir).rglob("*"):
            if p.is_file() and p.suffix.lower() in (".pdf", ".docx", ".txt"):
                if not p.name.startswith("._") and "__MACOSX" not in str(p):
                    pdf_by_name[p.name] = p

        # Cache parsed + verified resume extractions by filename so we don't recompute
        extracted_cache: Dict[str, Tuple[str, str, Optional[Dict[str, Any]]]] = {}

        base_time = datetime.now() - timedelta(hours=6)

        for idx_s, cfg in enumerate(SESSION_CONFIGS):
            session_id = cfg["session_id"]
            if session_service.get_session(session_id) is not None:
                print(f"[SKIP] Session {session_id} already exists in DB — preserving existing data.")
                continue

            print(f"\n=== Seeding {session_id}: {cfg['job_title']} ===")
            session_dir = settings.SESSIONS_DIR / session_id
            for sub in ["uploaded", "extracted", "raw_text", "cleaned_text", "candidates", "results", "failed_candidates"]:
                (session_dir / sub).mkdir(parents=True, exist_ok=True)

            created_at = (base_time + timedelta(minutes=idx_s * 35)).isoformat()
            completed_at = (base_time + timedelta(minutes=idx_s * 35 + 4)).isoformat()

            # Insert session row first so FK constraints are satisfied
            conn = get_db_connection(settings.DB_PATH)
            try:
                conn.execute(
                    """
                    INSERT INTO sessions (
                        session_id, job_title, job_description, required_degree, required_specialization,
                        minimum_experience, minimum_publications, publication_window_years, top_n,
                        scoring_weights, processing_status, current_stage, total_candidates,
                        processed_candidates, failed_candidates, shortlisted_candidates,
                        created_at, completed_at, is_demo
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        cfg["job_title"],
                        cfg["job_description"],
                        cfg["required_degree"],
                        cfg["required_specialization"],
                        cfg["minimum_experience"],
                        cfg["minimum_publications"],
                        cfg["publication_window_years"],
                        cfg["top_n"],
                        json.dumps(cfg["scoring_weights"]),
                        "COMPLETED",
                        "COMPLETED",
                        len(cfg["files"]),
                        0,
                        0,
                        0,
                        created_at,
                        completed_at,
                        1,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

            candidate_results: List[Dict[str, Any]] = []
            processed_count = 0
            failed_count = 0

            for idx_c, filename in enumerate(cfg["files"], start=1):
                cand_id = f"CAND-{idx_c:04d}"
                src_pdf = pdf_by_name.get(filename)
                if not src_pdf:
                    print(f"  [WARN] File not found in zip: {filename}")
                    failed_count += 1
                    continue

                dest_pdf = session_dir / "extracted" / filename
                shutil.copy2(src_pdf, dest_pdf)

                if filename not in extracted_cache:
                    raw_text, cleaned_text, _ = orchestrator.process_file(src_pdf)
                    if len(cleaned_text) > settings.MAX_RESUME_CHAR_LIMIT:
                        extracted_cache[filename] = (raw_text, cleaned_text, None)
                    else:
                        matched = _match_qwen_record(cleaned_text, qwen_records)
                        norm = extractor.normalize_schema(matched or {})
                        verified = extractor.verify_and_clean_data(norm, raw_text=cleaned_text)
                        extracted_cache[filename] = (raw_text, cleaned_text, verified)

                raw_text, cleaned_text, verified = extracted_cache[filename]
                (session_dir / "raw_text" / f"{cand_id}.txt").write_text(raw_text, encoding="utf-8")
                (session_dir / "cleaned_text" / f"{cand_id}.txt").write_text(cleaned_text, encoding="utf-8")

                if verified is None or len(cleaned_text) > settings.MAX_RESUME_CHAR_LIMIT:
                    reason = f"Resume exceeds the maximum character limit ({settings.MAX_RESUME_CHAR_LIMIT:,}). Manual screening required."
                    failed_data = {
                        "candidate_id": cand_id,
                        "filename": filename,
                        "source_file": str(dest_pdf),
                        "error": reason,
                        "raw_text": raw_text,
                    }
                    candidate_service.save_failed_candidate(session_id, failed_data)
                    failed_count += 1
                    print(f"  [FLAGGED] {cand_id} ({filename}) -> {reason}")
                    continue

                raw_extracted = json.loads(json.dumps(verified))
                p_info = raw_extracted.get("personal_information", {})
                education_raw = raw_extracted.get("education", [])
                exp_raw = raw_extracted.get("experience", {})
                acad_exp_raw = exp_raw.get("academic", []) or []
                prof_exp_raw = exp_raw.get("professional", []) or exp_raw.get("industry", []) or []

                inst_names = [
                    edu.get("university") or edu.get("institution") or ""
                    for edu in education_raw
                    if not is_secondary_education(edu.get("degree"), edu.get("qualification_type"))
                ]
                inst_names += [a.get("institution") or "" for a in acad_exp_raw]
                inst_names += [p.get("company") or p.get("institution") or "" for p in prof_exp_raw]
                inst_names = [i for i in inst_names if i and i.strip()]
                batch_insts = inst_classifier.classify_batch(inst_names) if inst_names else {}

                education_classified = []
                for edu in education_raw:
                    if is_secondary_education(edu.get("degree"), edu.get("qualification_type")):
                        edu["institution_tier"] = None
                        edu["institution_score"] = None
                        education_classified.append(edu)
                        continue
                    inst_name = (edu.get("university") or edu.get("institution") or "").strip()
                    res = batch_insts.get(inst_name) or inst_classifier.classify(inst_name)
                    edu["institution_tier"] = res["tier"]
                    edu["institution_score"] = res["score"]
                    education_classified.append(edu)

                acad_classified = []
                for a in acad_exp_raw:
                    inst_name = (a.get("institution") or "").strip()
                    res = batch_insts.get(inst_name) or inst_classifier.classify(inst_name)
                    a_copy = dict(a)
                    a_copy["institution_tier"] = res["tier"]
                    a_copy["institution_score"] = res["score"]
                    acad_classified.append(a_copy)

                prof_classified = []
                for p in prof_exp_raw:
                    inst_name = (p.get("company") or p.get("institution") or "").strip()
                    res = batch_insts.get(inst_name) or inst_classifier.classify(inst_name)
                    p_copy = dict(p)
                    p_copy["institution_tier"] = res["tier"]
                    p_copy["institution_score"] = res["score"]
                    p_copy["company_score"] = res["score"]
                    prof_classified.append(p_copy)

                experience_classified = {
                    "academic": acad_classified,
                    "professional": prof_classified,
                    "industry": prof_classified,
                    "calculated_total_years": exp_raw.get("calculated_total_years"),
                    "explicitly_mentioned_years": exp_raw.get("explicitly_mentioned_years"),
                }

                pubs_raw = raw_extracted.get("publications", [])
                venue_names = [
                    (pub.get("venue_name") or pub.get("publisher") or "").strip()
                    for pub in pubs_raw
                    if (pub.get("venue_name") or pub.get("publisher") or "").strip()
                ]
                batch_pubs = pub_classifier.classify_batch(venue_names) if venue_names else {}
                pubs_classified = []
                for pub in pubs_raw:
                    venue = (pub.get("venue_name") or pub.get("publisher") or "").strip()
                    v_res = batch_pubs.get(venue) or pub_classifier.classify(venue)
                    pub["venue_tier"] = v_res["tier"]
                    pub["venue_score"] = v_res["score"]
                    pubs_classified.append(pub)

                candidate_dict = {
                    "candidate_id": cand_id,
                    "source_file": filename,
                    "personal_information": p_info,
                    "education": education_classified,
                    "publications": pubs_classified,
                    "experience": experience_classified,
                    "total_experience": raw_extracted.get("total_experience", 0.0),
                }

                is_eligible, reasons, window_pubs, total_exp = evaluate_candidate_eligibility(
                    candidate_dict,
                    required_degree=cfg["required_degree"],
                    required_specialization=cfg["required_specialization"],
                    minimum_experience=cfg["minimum_experience"],
                    minimum_publications=cfg["minimum_publications"],
                    publication_window_years=cfg["publication_window_years"],
                )
                candidate_dict["publications"] = window_pubs
                candidate_dict["total_experience"] = total_exp

                edu_score = calculate_education_score(education_classified)
                pub_score = calculate_publication_score(window_pubs, target_min_pubs=cfg["minimum_publications"])
                acad_score = calculate_academic_experience_score(acad_classified)
                ind_score = calculate_industry_experience_score(prof_classified)
                final_score = calculate_final_score(
                    edu_score, pub_score, acad_score, ind_score, cfg["scoring_weights"]
                )

                candidate_dict["shortlisting"] = {
                    "eligible": is_eligible,
                    "shortlisted": False,
                    "education_score": edu_score,
                    "publication_score": pub_score,
                    "academic_experience_score": acad_score,
                    "industry_experience_score": ind_score,
                    "final_score": final_score,
                    "rank": None,
                    "reasons": reasons,
                }
                candidate_results.append(candidate_dict)
                processed_count += 1

            final_candidates = rank_and_shortlist_candidates(candidate_results, top_n=cfg["top_n"])
            shortlisted_count = sum(1 for c in final_candidates if c["shortlisting"]["shortlisted"])

            for cand in final_candidates:
                candidate_service.save_candidate(session_id, cand)

            (session_dir / "results" / "all_candidates.json").write_text(
                json.dumps(final_candidates, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            shortlisted_list = [c for c in final_candidates if c["shortlisting"]["shortlisted"]]
            (session_dir / "results" / "shortlist.json").write_text(
                json.dumps(shortlisted_list, indent=2, ensure_ascii=False), encoding="utf-8"
            )

            session_meta = {
                "session_id": session_id,
                "job_title": cfg["job_title"],
                "required_degree": cfg["required_degree"],
                "required_specialization": cfg["required_specialization"],
                "minimum_experience": cfg["minimum_experience"],
                "minimum_publications": cfg["minimum_publications"],
                "publication_window_years": cfg["publication_window_years"],
                "top_n": cfg["top_n"],
                "scoring_weights": cfg["scoring_weights"],
            }
            ResultsExporter.export_session_results(session_meta, final_candidates)

            conn = get_db_connection(settings.DB_PATH)
            try:
                conn.execute(
                    """
                    UPDATE sessions
                    SET processed_candidates=?, failed_candidates=?, shortlisted_candidates=?
                    WHERE session_id=?
                    """,
                    (processed_count, failed_count, shortlisted_count, session_id),
                )
                conn.commit()
            finally:
                conn.close()

            print(
                f"  [DONE] {session_id}: Processed={processed_count}, Shortlisted={shortlisted_count}, Flagged={failed_count}"
            )


if __name__ == "__main__":
    seed_sessions()
