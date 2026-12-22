from typing import List, Dict, Any
from backend.app.schemas.candidate import is_secondary_education
from backend.app.llm.experience_calculator import compute_experience_interval, merge_intervals

def _sum_non_overlapping_years(items: List[Dict[str, Any]]) -> float:
    intervals = []
    undated = 0.0
    for item in items:
        iv = compute_experience_interval(item.get("start_date"), item.get("end_date"), duration_years=item.get("duration_years"))
        if iv is not None:
            intervals.append(iv)
        else:
            undated += float(item.get("duration_years") or 0.0)
    return round(merge_intervals(intervals) + undated, 2)

def calculate_education_score(education_list: List[Dict[str, Any]]) -> float:
    if not education_list:
        return 0.33

    total_weight = 0.0
    weighted_score = 0.0

    for edu in education_list:
        inst_score_val = edu.get("institution_score")
        # 10th and 12th must NOT receive institution tier or score and must NOT contribute to education scoring
        if inst_score_val is None:
            continue
        if is_secondary_education(edu.get("degree"), edu.get("qualification_type")):
            continue

        try:
            inst_score = float(inst_score_val)
        except (ValueError, TypeError):
            continue

        qtype = (edu.get("qualification_type") or "").upper()
        deg_str = (edu.get("degree") or "").upper()

        if "PHD" in qtype or "POST DOCTORAL" in qtype or "PDF" in qtype:
            w = 0.50
        elif "PG" in qtype or "MASTER" in deg_str or "M.TECH" in deg_str:
            w = 0.30
        elif "UG" in qtype or "BACHELOR" in deg_str or "B.TECH" in deg_str:
            w = 0.20
        else:
            w = 0.10

        weighted_score += inst_score * w
        total_weight += w

    if total_weight > 0:
        return round(weighted_score / total_weight, 4)
    return 0.33

def calculate_publication_score(window_publications: List[Dict[str, Any]], target_min_pubs: int = 5) -> float:
    if not window_publications:
        return 0.0

    count = len(window_publications)
    # 1. Quantity component (max out at 2x target_min_pubs)
    max_target = max(target_min_pubs * 2, 8)
    quantity_score = min(count / max_target, 1.0)

    # 2. Quality component (venue tiers)
    venue_scores = [float(pub.get("venue_score") or 0.33) for pub in window_publications]
    avg_quality = sum(venue_scores) / len(venue_scores) if venue_scores else 0.33

    # Weighted combination: 40% quantity, 60% quality
    combined = (quantity_score * 0.4) + (avg_quality * 0.6)
    return round(combined, 4)

def calculate_academic_experience_score(academic_exp_list: List[Dict[str, Any]]) -> float:
    if not academic_exp_list:
        return 0.0

    valid_items = [
        item for item in academic_exp_list
        if (item.get("institution") or item.get("role") or float(item.get("duration_years") or 0.0) > 0)
    ]
    if not valid_items:
        return 0.0

    total_years = _sum_non_overlapping_years(valid_items)

    # Duration score capped at 10 years (40% weightage)
    duration_score = min(total_years / 10.0, 1.0)

    # Institution tier score (60% weightage) - average across all relevant organizations
    inst_scores = [float(item.get("institution_score") or 0.33) for item in valid_items]
    avg_inst = sum(inst_scores) / len(inst_scores) if inst_scores else 0.33

    combined = (duration_score * 0.40) + (avg_inst * 0.60)
    return round(combined, 4)

def calculate_industry_experience_score(industry_exp_list: List[Dict[str, Any]]) -> float:
    if not industry_exp_list:
        return 0.0

    valid_items = [
        item for item in industry_exp_list
        if (item.get("company") or item.get("role") or float(item.get("duration_years") or 0.0) > 0)
    ]
    if not valid_items:
        return 0.0

    total_years = _sum_non_overlapping_years(valid_items)

    # Duration score capped at 8 years (40% weightage)
    duration_score = min(total_years / 8.0, 1.0)

    # Company tier score (60% weightage) - average across all relevant organizations
    company_scores = [float(item.get("institution_score") or item.get("company_score") or 0.33) for item in valid_items]
    avg_company = sum(company_scores) / len(company_scores) if company_scores else 0.33

    combined = (duration_score * 0.40) + (avg_company * 0.60)
    return round(combined, 4)

def calculate_final_score(
    education_score: float,
    publication_score: float,
    academic_exp_score: float,
    industry_exp_score: float,
    weights: Dict[str, float]
) -> float:
    w_edu = weights.get("education", 0.35)
    w_pub = weights.get("publication", 0.30)
    w_acad = weights.get("academic_experience", 0.20)
    w_ind = weights.get("industry_experience", 0.15)

    final_normalized = (
        (education_score * w_edu) +
        (publication_score * w_pub) +
        (academic_exp_score * w_acad) +
        (industry_exp_score * w_ind)
    )

    return round(final_normalized * 100.0, 2)
