import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from backend.app.main import app

client = TestClient(app)

def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"

def test_create_and_get_session():
    payload = {
        "job_title": "Test Professor",
        "job_description": "Faculty position test",
        "required_degree": "PhD",
        "required_specialization": "Computer Science",
        "minimum_experience": 3.0,
        "minimum_publications": 5,
        "publication_window_years": 5,
        "top_n": 5,
        "scoring_weights": {
            "education": 0.35,
            "publication": 0.30,
            "academic_experience": 0.20,
            "industry_experience": 0.15
        }
    }

    create_res = client.post("/api/sessions", json=payload)
    assert create_res.status_code == 201
    session_data = create_res.json()
    assert "session_id" in session_data
    session_id = session_data["session_id"]

    get_res = client.get(f"/api/sessions/{session_id}")
    assert get_res.status_code == 200
    assert get_res.json()["job_title"] == "Test Professor"

def test_upload_and_status():
    payload = {
        "job_title": "Upload Test",
        "required_degree": "PhD",
        "required_specialization": "Computer Science",
        "minimum_experience": 2.0,
        "minimum_publications": 2,
        "publication_window_years": 5,
        "top_n": 5
    }
    create_res = client.post("/api/sessions", json=payload)
    session_id = create_res.json()["session_id"]

    zip_path = Path("data/test_resumes/resumes.zip")
    if zip_path.exists():
        with open(zip_path, "rb") as f:
            upload_res = client.post(f"/api/sessions/{session_id}/upload", files={"file": ("resumes.zip", f, "application/zip")})
        assert upload_res.status_code == 200

        status_res = client.get(f"/api/sessions/{session_id}/status")
        assert status_res.status_code == 200
        assert status_res.json()["session_id"] == session_id

def test_delete_single_session():
    payload = {
        "job_title": "Delete Test Session",
        "required_degree": "PhD",
        "required_specialization": "Computer Science",
        "minimum_experience": 1.0,
        "minimum_publications": 1,
        "publication_window_years": 5,
        "top_n": 5
    }
    create_res = client.post("/api/sessions", json=payload)
    session_id = create_res.json()["session_id"]

    del_res = client.delete(f"/api/sessions/{session_id}")
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "success"

    get_res = client.get(f"/api/sessions/{session_id}")
    assert get_res.status_code == 404

def test_clear_all_data():
    res = client.delete("/api/sessions/clear")
    assert res.status_code == 200
    assert res.json()["status"] == "success"

    list_res = client.get("/api/sessions")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 0


def test_upload_single_and_multiple_individual_resumes_with_deduplication():
    payload = {
        "job_title": "Individual Upload Test",
        "required_degree": "PhD",
        "required_specialization": "Computer Science",
        "minimum_experience": 2.0,
        "minimum_publications": 1,
        "publication_window_years": 5,
        "top_n": 3
    }
    create_res = client.post("/api/sessions", json=payload)
    assert create_res.status_code == 201
    session_id = create_res.json()["session_id"]

    # Upload 2 distinct files + 1 exact duplicate content file
    files = [
        ("files", ("alice.txt", b"Alice PhD Computer Science 4 years experience", "text/plain")),
        ("files", ("bob.txt", b"Bob PhD Computer Science 3 years experience", "text/plain")),
        ("files", ("alice_copy.txt", b"Alice PhD Computer Science 4 years experience", "text/plain")),
    ]
    upload_res = client.post(f"/api/sessions/{session_id}/upload_files", files=files)
    assert upload_res.status_code == 200
    data = upload_res.json()
    assert data["processing_status"] == "UPLOADED"
    assert data["current_stage"] == "FILES_UPLOADED"
    assert data["total_candidates"] == 2  # Duplicate skipped

    # Verify same filename with DIFFERENT content is disambiguated instead of overwritten
    more_files = [
        ("files", ("alice.txt", b"Different Alice resume content", "text/plain")),
    ]
    upload_res_2 = client.post(f"/api/sessions/{session_id}/upload_files", files=more_files)
    assert upload_res_2.status_code == 200
    assert upload_res_2.json()["total_candidates"] == 3

    # Clean up
    client.delete(f"/api/sessions/{session_id}")


def test_upload_individual_files_validation_errors():
    payload = {
        "job_title": "Validation Test",
        "required_degree": "PhD",
        "required_specialization": "Computer Science",
        "minimum_experience": 1.0,
        "minimum_publications": 0,
        "publication_window_years": 5,
        "top_n": 2
    }
    session_id = client.post("/api/sessions", json=payload).json()["session_id"]

    # Unsupported extension
    bad_ext = client.post(
        f"/api/sessions/{session_id}/upload_files",
        files=[("files", ("resume.exe", b"binary", "application/octet-stream"))]
    )
    assert bad_ext.status_code == 400
    assert "Unsupported file format" in bad_ext.json()["detail"]

    # Empty file
    empty_file = client.post(
        f"/api/sessions/{session_id}/upload_files",
        files=[("files", ("empty.pdf", b"", "application/pdf"))]
    )
    assert empty_file.status_code == 400
    assert "empty" in empty_file.json()["detail"].lower()

    # Starting without any uploaded files fails cleanly
    start_res = client.post(f"/api/sessions/{session_id}/start")
    assert start_res.status_code == 400

    client.delete(f"/api/sessions/{session_id}")


def test_individual_files_processing_pipeline_end_to_end(monkeypatch):
    from backend.app.workers import processing_worker

    class DummyExtractor:
        def extract_candidate_data(self, cleaned_text, candidate_id="CAND"):
            return {
                "personal_information": {"full_name": f"Dr. {candidate_id}", "email": "test@example.com"},
                "education": [{"qualification_type": "PhD", "degree": "PhD", "stream": "Computer Science", "university": "IIT Delhi", "year": "2020"}],
                "publications": [{"publication_type": "journal", "publication_name": "Paper A", "venue_name": "IEEE", "publication_year": 2024}],
                "experience": {"academic": [], "professional": [{"institution": "IIT Delhi", "role": "Assistant Professor", "duration_years": 4.0}]},
                "total_experience": 4.0
            }

    class DummyClassifier:
        def classify_batch(self, names):
            return {n: {"tier": "Tier 1", "score": 1.0, "reason": "Mock"} for n in names}

        def classify(self, name):
            return {"tier": "Tier 1", "score": 1.0, "reason": "Mock"}

    monkeypatch.setattr(processing_worker, "LLMExtractor", DummyExtractor)
    monkeypatch.setattr(processing_worker, "InstitutionClassifier", DummyClassifier)
    monkeypatch.setattr(processing_worker, "PublicationClassifier", DummyClassifier)
    monkeypatch.setattr(
        "backend.app.shortlisting.eligibility.matches_specialization",
        lambda req, streams, candidate_context=None, **kw: (True, "Specialization exact match (llm)")
    )

    payload = {
        "job_title": "Pipeline Individual Test",
        "required_degree": "PhD",
        "required_specialization": "Computer Science",
        "minimum_experience": 2.0,
        "minimum_publications": 1,
        "publication_window_years": 5,
        "top_n": 1
    }
    session_id = client.post("/api/sessions", json=payload).json()["session_id"]

    files = [
        ("files", ("cand1.txt", b"Dr. One PhD in Computer Science at IIT Delhi 2020. Paper A IEEE 2024. Assistant Professor 4 years.", "text/plain")),
        ("files", ("cand2.txt", b"Dr. Two PhD in Computer Science at IIT Delhi 2020. Paper A IEEE 2024. Assistant Professor 4 years.", "text/plain")),
    ]
    up_res = client.post(f"/api/sessions/{session_id}/upload_files", files=files)
    assert up_res.status_code == 200

    # Run worker synchronously for deterministic test verification
    processing_worker.run_session_processing(session_id)

    session_res = client.get(f"/api/sessions/{session_id}")
    assert session_res.status_code == 200
    s_data = session_res.json()
    assert s_data["processing_status"] == "COMPLETED"
    assert s_data["total_candidates"] == 2
    assert s_data["processed_candidates"] == 2
    assert s_data["shortlisted_candidates"] == 1

    shortlist_res = client.get(f"/api/sessions/{session_id}/shortlist")
    assert shortlist_res.status_code == 200
    assert shortlist_res.json()["shortlisted_count"] == 1

    client.delete(f"/api/sessions/{session_id}")


