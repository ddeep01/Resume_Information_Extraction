import re
from datetime import datetime
from typing import Dict, Any, List
from backend.app.shortlisting.degree_matcher import matches_required_degree
from backend.app.shortlisting.specialization_matcher import matches_specialization
from backend.app.llm.experience_calculator import compute_experience_interval, merge_intervals

EXCLUDED_PUB_VENUE_PATTERNS = (
    r"\barxiv\b", r"\bbiorxiv\b", r"\bmedrxiv\b", r"\bssrn\b",
    r"\bchemrxiv\b", r"\bresearch\s+square\b", r"\bpreprint\b",
)

EXCLUDED_PUB_STATUS_PATTERNS = (
    r"\bpreprint\b", r"\bunder\s+review\b", r"\bsubmitted\b",
    r"\bin\s+communication\b", r"\bcommunicated\b", r"\bin\s+preparation\b",
    r"\bunpublished\b", r"\bmanuscript\b",
)

def is_eligible_publication(pub: Dict[str, Any]) -> bool:
    """Reject preprints, submitted/under-review/unpublished manuscripts."""
    venue = str(pub.get("venue_name") or "").lower()
    title = str(pub.get("publication_name") or "").lower()
    status = str(pub.get("status") or "").lower()
    pub_type = str(pub.get("publication_type") or "").lower()

    if pub_type == "preprint":
        return False
    for pat in EXCLUDED_PUB_VENUE_PATTERNS:
        if re.search(pat, venue) or re.search(pat, status):
            return False
    for pat in EXCLUDED_PUB_STATUS_PATTERNS:
        if re.search(pat, status) or re.search(pat, venue) or re.search(pat, title):
            return False
    return True

def _sum_experience_union(exp_items: List[Dict[str, Any]]) -> float:
    """Calculate non-overlapping total years for a list of experience records."""
    intervals = []
    undated = 0.0
    for item in exp_items:
        if not isinstance(item, dict):
            continue
        iv = compute_experience_interval(item.get("start_date"), item.get("end_date"), duration_years=item.get("duration_years"))
        if iv is not None:
            intervals.append(iv)
        else:
            undated += float(item.get("duration_years") or 0.0)
    return round(merge_intervals(intervals) + undated, 2)

def filter_publications_by_window(publications: List[Dict[str, Any]], window_years: int, current_year: int = None) -> List[Dict[str, Any]]:
    if current_year is None:
        current_year = datetime.now().year

    min_year = current_year - window_years
    valid_pubs = []
    for pub in publications:
        if not is_eligible_publication(pub):
            pub["in_publication_window"] = False
            continue

        year = pub.get("publication_year")
        if not year and pub.get("published_at"):
            try:
                m = re.search(r"\b(19|20)\d{2}\b", str(pub["published_at"]))
                if m:
                    year = int(m.group(0))
            except Exception:
                pass

        if year and isinstance(year, int):
            if year >= min_year:
                pub["in_publication_window"] = True
                valid_pubs.append(pub)
            else:
                pub["in_publication_window"] = False
        else:
            # Exclude publications with unknown/missing year from eligibility and scoring
            pub["in_publication_window"] = False

    return valid_pubs

def evaluate_candidate_eligibility(
    candidate_data: Dict[str, Any],
    required_degree: str,
    required_specialization: str,
    minimum_experience: float,
    minimum_publications: int,
    publication_window_years: int
) -> tuple[bool, List[str], List[Dict[str, Any]], float]:
    """
    Evaluates candidate eligibility based on recruiter session requirements.
    Returns: (eligible: bool, reasons: List[str], filtered_publications: List[Dict], total_experience: float)
    """
    reasons = []
    is_eligible = True

    # 1. Degree Evaluation
    education_list = candidate_data.get("education", [])
    degree_ok, degree_reason = matches_required_degree(required_degree, education_list)
    reasons.append(degree_reason)
    if not degree_ok:
        is_eligible = False

    # 2. Specialization Evaluation (prioritize highest relevant degree stream + pass available profile context)
    high_level_streams = [
        item.get("stream") or "" for item in education_list
        if item.get("stream") and str(item.get("qualification_type") or "").lower() in ("phd", "post doctoral")
    ]
    all_streams = [item.get("stream") or "" for item in education_list if item.get("stream")]
    streams_to_check = high_level_streams if high_level_streams else all_streams

    # Build optional context from already-extracted profile fields (no extraction/schema changes)
    thesis_title = candidate_data.get("thesis_title") or candidate_data.get("dissertation")
    if not thesis_title:
        for edu_item in education_list:
            if isinstance(edu_item, dict):
                t = edu_item.get("thesis_title") or edu_item.get("thesis") or edu_item.get("dissertation")
                if t:
                    thesis_title = t
                    break

    research_interests = (
        candidate_data.get("research_interests")
        or candidate_data.get("research_areas")
        or candidate_data.get("research_area")
    )
    pub_titles = [
        str(p.get("publication_name")).strip()
        for p in (candidate_data.get("publications") or [])
        if isinstance(p, dict) and p.get("publication_name")
    ][:10]
    edu_degrees = [
        f"{item.get('degree') or ''} ({item.get('stream')})".strip()
        for item in education_list
        if isinstance(item, dict) and item.get("stream")
    ]

    candidate_context = {
        "education_degrees": edu_degrees,
        "thesis_title": thesis_title,
        "research_interests": research_interests,
        "publication_titles": pub_titles,
    }

    spec_ok, spec_reason = matches_specialization(
        required_specialization,
        streams_to_check,
        candidate_context=candidate_context,
    )
    reasons.append(spec_reason)
    if not spec_ok:
        is_eligible = False

    # 3. Experience Evaluation (Academic + Professional / Industry, non-overlapping union)
    exp = candidate_data.get("experience", [])
    if isinstance(exp, list):
        acad_exp_list = [item for item in exp if isinstance(item, dict) and item.get("experience_type") == "academic"]
        ind_exp_list = [item for item in exp if isinstance(item, dict) and item.get("experience_type") in ("professional", "industry")]
        explicit_years = 0.0
        exp_basis = "extracted_history"
    elif isinstance(exp, dict):
        acad_exp_list = exp.get("academic", []) or []
        ind_exp_list = exp.get("professional", []) or exp.get("industry", []) or []
        explicit_years = float(exp.get("explicitly_mentioned_years") or 0.0)
        exp_basis = exp.get("calculation_basis", "calculated_from_history")
    else:
        acad_exp_list = []
        ind_exp_list = []
        explicit_years = 0.0
        exp_basis = "not_specified"

    total_acad_years = _sum_experience_union(acad_exp_list)
    total_ind_years = _sum_experience_union(ind_exp_list)
    all_exp_items = acad_exp_list + ind_exp_list

    if all_exp_items:
        total_relevant_exp = _sum_experience_union(all_exp_items)
        if total_relevant_exp == 0.0:
            cand_total = candidate_data.get("total_experience")
            total_relevant_exp = float(cand_total) if cand_total is not None else explicit_years
    else:
        cand_total = candidate_data.get("total_experience")
        total_relevant_exp = float(cand_total) if cand_total is not None and float(cand_total) > 0.0 else explicit_years

    total_relevant_exp = round(total_relevant_exp, 2)

    if total_relevant_exp >= minimum_experience:
        basis_note = f" [{exp_basis}]" if exp_basis != "not_specified" else ""
        reasons.append(f"Minimum experience met: candidate has {total_relevant_exp} yrs relevant experience (Academic: {total_acad_years} yrs, Professional: {total_ind_years} yrs){basis_note} vs required {minimum_experience} yrs")
    else:
        is_eligible = False
        reasons.append(f"Minimum experience NOT met: candidate has {total_relevant_exp} yrs relevant experience vs required {minimum_experience} yrs")

    # 4. Publication Evaluation within Window
    pubs = candidate_data.get("publications", [])
    window_pubs = filter_publications_by_window(pubs, publication_window_years)
    relevant_pub_count = len(window_pubs)

    if relevant_pub_count >= minimum_publications:
        reasons.append(f"Publication criteria met: {relevant_pub_count} publications within the last {publication_window_years} years vs required {minimum_publications}")
    else:
        is_eligible = False
        reasons.append(f"Publication criteria NOT met: {relevant_pub_count} publications within the last {publication_window_years} years vs required {minimum_publications}")

    return is_eligible, reasons, window_pubs, total_relevant_exp
