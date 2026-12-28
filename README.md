# Faculty & Recruiter Resume Shortlisting System

An automated resume extraction, evaluation, scoring, and ranking web application built for university faculty and technical recruitment committees. A recruiter creates a selection session with job criteria, uploads resumes (as a `.zip` archive or individual `.pdf` / `.docx` / `.txt` files), and the system extracts structured candidate profiles using a local LLM (`gpt-oss:120b` via Ollama), checks eligibility, scores every candidate, and generates a ranked Top-N shortlist with downloadable reports.

---

## 1. Overview, Problem Solved, and Main Features

### Problem Solved
Screening dozens or hundreds of academic CVs and industry resumes by hand is slow and inconsistent. Resumes vary widely in layout, length (some exceed 10+ pages), and formatting, making it hard to fairly compare candidates across university quality, recent publications, and non-overlapping work experience.

### Main Features
- **Web Dashboard & Session Management**: Create isolated recruitment sessions (`SES-YYYY-NNNN`) with custom degree, specialization, experience, publication, and Top-N requirements.
- **Flexible Resume Upload**: Upload a batch `.zip` archive (with ZipSlip path-traversal protection) or individual `.pdf`, `.docx`, and `.txt` files (with SHA-256 duplicate detection).
- **Multi-Stage Text Extraction**: Extracts text from PDFs (`PyMuPDF` → `pdfminer.six` → optional OCR fallback) and Word documents (`python-docx`), then normalizes Unicode, ligatures, bullets, and hyphenated line breaks.
- **Adaptive Token-Aware LLM Extraction**:
  - Small/normal resumes (`<= 1,500` tokens) are extracted in a single LLM call.
  - Large resumes (`> 1,500` tokens) are recursively split along semantic boundaries (section → paragraph → bullet → sentence → line) with `150`-token overlap, cached per chunk, and merged pairwise via LLM.
  - Resumes exceeding `25,000` characters are routed to **Manual Screening** (`failed_candidates`) instead of failing silently.
- **Tier Classification & Caching**: Classifies universities, employers, and publication venues into **Tier 1 (`1.00`)**, **Tier 2 (`0.66`)**, or **Tier 3 (`0.33`)** and caches results in both JSON files and SQLite so repeated names are instant.
- **Strict Eligibility + Weighted Scoring**: Evaluates degree level, LLM-verified specialization match, non-overlapping experience (interval union), and recent non-preprint publications, then ranks eligible candidates into a Top-N shortlist.
- **Exportable Reports**: Download session results as Markdown (`.md`), JSON (`.json`), or CSV (`.csv`).

---

## 2. How It Works (Complete Flow)

```mermaid
flowchart TD
    A["Recruiter creates session & sets weights (Web UI / POST /api/sessions)"] --> B["Upload resumes (.zip or individual .pdf/.docx/.txt)"]
    B --> C["Start background worker (POST /api/sessions/{id}/start)"]
    C --> D["Stage 1: Discover files & assign CAND-0001..N"]
    D --> E["Stage 2: Extract & clean text (PyMuPDF / pdfminer / python-docx)"]
    E --> F{"Cleaned text > 25,000 chars?"}
    F -- "Yes" --> G["Flag for Manual Screening (failed_candidates)"]
    F -- "No" --> H{"Tokens <= 1,500?"}
    H -- "Yes" --> I["Single-shot Ollama extraction (gpt-oss:120b)"]
    H -- "No" --> J["Recursive semantic split + cached leaf extraction + pairwise LLM merge"]
    I --> K["Schema normalization, anti-pollution & interval-union experience"]
    J --> K
    K --> L["Stage 4 & 5: Batch Tier 1/2/3 classification (Institutions & Venues + Cache)"]
    L --> M["Stage 6: Eligibility filter (Degree, LLM Specialization, Min Exp, Recent Pubs)"]
    M --> N["Stage 7: Component scores & Final Weighted Score (0-100)"]
    N --> O["Stage 8: Rank eligible candidates & assign Top-N Shortlist"]
    O --> P["Save to SQLite + data/sessions/ + results/ & display in Dashboard"]
```

---

## 3. Scoring Method and Formulas (Exact Implementation)

All scoring logic lives in `backend/app/shortlisting/scoring.py` and `backend/app/config.py`.

### Tier Values (`backend/app/config.py`)
- **Tier 1** = `1.00` (e.g., IITs, IISc, NITs, MIT, Stanford, IEEE/ACM Transactions, NeurIPS)
- **Tier 2** = `0.66` (e.g., recognized state/central universities, Scopus-indexed journals)
- **Tier 3** = `0.33` (e.g., unranked/regional colleges or venues, or unknown names)

### Component Scores (each normalized from `0.0` to `1.0`)

1. **Education Score ($S_{\text{edu}}$)** — `calculate_education_score()`
   - Secondary schooling (`10th` / `12th`) is **excluded** (`institution_score = None`).
   - Each higher-education entry gets a degree weight $w_i$:
     - `PhD` or `Post Doctoral` (`PDF`): $w_i = 0.50$
     - `PG` / Master's (`M.Tech`, `M.Sc`, `MBA`, etc.): $w_i = 0.30$
     - `UG` / Bachelor's (`B.Tech`, `B.Sc`, etc.): $w_i = 0.20$
     - `Other` (non-secondary diplomas): $w_i = 0.10$
   - Formula *(defaults to `0.33` if no qualifying higher-education records exist)*:

$$
S_{\text{edu}} = \frac{\sum (\text{institution score}_i \times w_i)}{\sum w_i}
$$

2. **Publication Score ($S_{\text{pub}}$)** — `calculate_publication_score()`
   - Only eligible, non-preprint publications within `publication_window_years` are counted. If none, $S_{\text{pub}} = 0.0$.
   - Let $\text{max target} = \max(\text{minimum publications} \times 2,\; 8)$:

$$
\text{quantity score} = \min\!\left(\frac{\text{count}}{\text{max target}},\; 1.0\right)
$$

$$
\text{avg quality} = \frac{1}{\text{count}} \sum \text{venue score}_i
$$

$$
S_{\text{pub}} = (\text{quantity score} \times 0.40) + (\text{avg quality} \times 0.60)
$$

3. **Academic Experience Score ($S_{\text{acad}}$)** — `calculate_academic_experience_score()`
   - Uses non-overlapping total academic research years (`total_years`) via interval union. If no valid records, $S_{\text{acad}} = 0.0$.

$$
\text{duration score} = \min\!\left(\frac{\text{total years}}{10.0},\; 1.0\right)
$$

$$
\text{avg inst} = \text{average of } \text{institution score} \text{ across academic records}
$$

$$
S_{\text{acad}} = (\text{duration score} \times 0.40) + (\text{avg inst} \times 0.60)
$$

4. **Industry / Professional Experience Score ($S_{\text{ind}}$)** — `calculate_industry_experience_score()`
   - Uses non-overlapping total professional/industry/teaching years (`total_years`) via interval union. If no valid records, $S_{\text{ind}} = 0.0$.

$$
\text{duration score} = \min\!\left(\frac{\text{total years}}{8.0},\; 1.0\right)
$$

$$
\text{avg company} = \text{average of } \text{institution score} \text{ across professional records}
$$

$$
S_{\text{ind}} = (\text{duration score} \times 0.40) + (\text{avg company} \times 0.60)
$$

5. **Final Weighted Score (`0.00` to `100.00`)** — `calculate_final_score()`

$$
\text{Final Score} = \Big(S_{\text{edu}} \cdot W_{\text{edu}} + S_{\text{pub}} \cdot W_{\text{pub}} + S_{\text{acad}} \cdot W_{\text{acad}} + S_{\text{ind}} \cdot W_{\text{ind}}\Big) \times 100
$$

   - Default weights: $W_{\text{edu}} = 0.35$, $W_{\text{pub}} = 0.30$, $W_{\text{acad}} = 0.20$, $W_{\text{ind}} = 0.15$ (must sum to `1.0`).

---

### Worked Example

Suppose a session requires `PhD` in `Computer Science`, `minimum_experience = 2.0`, `minimum_publications = 2`, `publication_window_years = 5`, with default weights (`0.35 / 0.30 / 0.20 / 0.15`), and a candidate has:
- **Education**: Ph.D. from MIT (`Tier 1 = 1.00`, $w = 0.50$) and B.Tech from a Tier 2 college (`Tier 2 = 0.66`, $w = 0.20$).

$$
S_{\text{edu}} = \frac{(1.00 \times 0.50) + (0.66 \times 0.20)}{0.50 + 0.20} = \frac{0.632}{0.70} = 0.9029
$$

- **Publications**: `4` eligible papers in the last 5 years, all in Tier 1 venues (`1.00`). Here $\text{max target} = \max(2 \times 2,\; 8) = 8$:

$$
\text{quantity score} = \frac{4}{8} = 0.50, \quad \text{avg quality} = 1.00
$$

$$
S_{\text{pub}} = (0.50 \times 0.40) + (1.00 \times 0.60) = 0.8000
$$

- **Academic Experience**: `2.0` years Postdoc at a Tier 1 institute (`1.00`):

$$
S_{\text{acad}} = \left(\frac{2.0}{10.0} \times 0.40\right) + (1.00 \times 0.60) = 0.08 + 0.60 = 0.6800
$$

- **Professional / Industry Experience**: `4.0` years at a Tier 2 company (`0.66`):

$$
S_{\text{ind}} = \left(\frac{4.0}{8.0} \times 0.40\right) + (0.66 \times 0.60) = 0.20 + 0.396 = 0.5960
$$

- **Final Score**:

$$
\text{Final Score} = (0.9029 \times 0.35 + 0.8000 \times 0.30 + 0.6800 \times 0.20 + 0.5960 \times 0.15) \times 100 = \mathbf{78.14}
$$

---

## 4. Tools and Technologies Used

| Tool / Library | Version | Purpose |
|---|---|---|
| **Python** | `3.11+` | Core backend runtime |
| **Ollama** | Local server | Runs `gpt-oss:120b` locally via HTTP (`/api/generate`) |
| **FastAPI** | `0.141.1` | REST API server and static frontend hosting |
| **Uvicorn** | `0.51.0` | ASGI web server running FastAPI |
| **Pydantic** | `2.13.4` | Request/response validation and candidate schema sanitization |
| **python-multipart** | `0.0.32` | Multipart file upload handling (`.zip` and individual resumes) |
| **PyMuPDF** | `1.27.2.3` | Primary fast PDF text extraction |
| **pdfminer.six** | `20260107` | Secondary PDF text extraction fallback |
| **python-docx** | `1.2.0` | Extracting paragraphs and tables from `.docx` files |
| **python-dotenv** | `1.2.2` | Loading `.env` configuration into `Settings` |
| **requests** | `2.34.2` | HTTP client for calling Ollama `/api/tags` and `/api/generate` |
| **httpx** | `0.28.1` | Async/test HTTP client support |
| **SQLite** | Built-in (`sqlite3`) | Local relational database (`data/app.db`, WAL mode) |
| **HTML / CSS / JS** | Vanilla | Single-page recruiter dashboard (`frontend/`) |

*(Optional: `pytesseract`, `pdf2image`, and `tesseract-ocr` / `poppler` if you need OCR for scanned image-only PDFs; `tiktoken` for exact tokenization instead of the built-in character/word estimator.)*

---

## 5. Folder Structure

```text
LLM_Based_Extraction/
├── backend/
│   └── app/
│       ├── main.py                         # Starts FastAPI, initializes SQLite DB, serves frontend at /
│       ├── config.py                       # Loads .env; single place for default LLM_MODEL (gpt-oss:120b) and limits
│       ├── logging_utils.py                # Saves all terminal stdout/stderr output to logs/terminal_log_*.txt
│       ├── api/
│       │   ├── router.py                   # Combines session and candidate API routes under /api
│       │   ├── sessions.py                 # Create/list/delete sessions, upload ZIP or files, start & poll status
│       │   └── candidates.py               # List/search/filter candidates, Top-N shortlist, flagged & CSV/MD/JSON reports
│       ├── models/
│       │   └── database.py                 # Creates SQLite tables (sessions, candidates, failed_candidates, caches)
│       ├── schemas/
│       │   ├── recruiter.py                # Input/output models for sessions and scoring weights (must sum to 1.0)
│       │   ├── candidate.py                # Structured candidate schema + 10th/12th detection & string cleanup
│       │   └── results.py                  # API response schemas for processing progress and candidate lists
│       ├── pipeline/
│       │   ├── orchestrator.py             # Picks the right extractor (.pdf, .docx, .txt) and cleans the text
│       │   ├── pdf_extractor.py            # Extracts text from PDFs: PyMuPDF -> pdfminer -> optional OCR fallback
│       │   ├── docx_extractor.py           # Extracts paragraphs and tables from Word (.docx) resumes
│       │   └── preprocessor.py             # Cleans Unicode, ligatures, bullets, extra spaces, and hyphenated line wraps
│       ├── llm/
│       │   ├── base.py                     # Base abstract class defining the LLMProvider.generate() interface
│       │   ├── ollama_provider.py          # Sends JSON-mode prompts to local Ollama (/api/generate)
│       │   ├── extraction.py               # Runs single-shot or chunked extraction, normalizes fields & rescues missing info
│       │   ├── prompts.py                  # System/user prompts for extraction, chunk merging, and tier classification
│       │   ├── splitter.py                 # Splits long resumes (>1,500 tokens) at section/paragraph/sentence boundaries
│       │   ├── token_counter.py            # Counts tokens using tiktoken (or char/word estimate if tiktoken is absent)
│       │   ├── chunk_cache.py              # Caches extracted leaf chunks by SHA-256 hash so re-runs are faster
│       │   ├── json_validator.py           # Cleans markdown/commas from LLM output and repairs broken JSON syntax
│       │   ├── merger.py                   # Merges partial JSON results from split chunks pairwise using the LLM
│       │   ├── retry_handler.py            # Retries failed/timed-out LLM calls with backoff
│       │   └── experience_calculator.py    # Parses dates, merges overlapping jobs (interval union) & sums total years
│       ├── classification/
│       │   ├── institution_classifier.py   # Rates universities & employers as Tier 1/2/3 using LLM + DB/JSON cache
│       │   └── publication_classifier.py   # Rates journals & conferences as Tier 1/2/3 using LLM + DB/JSON cache
│       ├── shortlisting/
│       │   ├── degree_matcher.py           # Checks if candidate's highest degree meets required rank (PhD, PG, UG, etc.)
│       │   ├── specialization_matcher.py   # Uses LLM to check if candidate's stream/research matches required field
│       │   ├── eligibility.py              # Applies all mandatory filters (degree, specialization, min exp, recent pubs)
│       │   ├── scoring.py                  # Computes Education, Publication, Academic Exp, Industry Exp & Final Score
│       │   └── ranking.py                  # Sorts eligible candidates by Final Score and marks Top-N as SHORTLISTED
│       ├── services/
│       │   ├── session_service.py          # Creates/updates sessions in SQLite and manages session folders
│       │   ├── zip_service.py              # Safely unpacks ZIPs (ZipSlip check) and assigns CAND-0001..N IDs
│       │   ├── candidate_service.py        # Saves/loads candidate & failed-candidate records from JSON and SQLite
│       │   └── results_exporter.py         # Writes 6 JSON/Markdown summary reports to results/<session_id>/
│       └── workers/
│           └── processing_worker.py        # Background thread running the full 8-stage pipeline for a session
├── frontend/
│   ├── index.html                          # Single-page Recruiter Web Dashboard UI
│   ├── css/app.css                         # Layout and styling for the dashboard
│   └── js/app.js                           # Handles UI interactions, file uploads, status polling & API calls
├── data/
│   ├── app.db                              # SQLite database (auto-initialized on startup)
│   └── sessions/                           # Runtime per-session uploads, extracted text, and candidate JSONs
├── results/                                # Exported JSON and Markdown shortlisting reports per session
├── logs/                                   # Per-run terminal logs (.gitkeep keeps folder in Git)
├── .env.example                            # Template environment variables (copy to .env before running)
├── .gitignore                              # Excludes .env, venv, runtime data, logs, and results from Git
├── requirements.txt                        # All Python dependencies (core + tiktoken + optional OCR)
└── README.md                               # Project documentation and handover guide
```

---

## 6. Step-by-Step Setup & Running Guide

### Prerequisites
- **Python 3.11+** (3.9+ works) and `pip`
- **Ollama** installed ([https://ollama.com](https://ollama.com)) with `gpt-oss:120b` pulled (requires sufficient GPU/RAM for a 120B model, or a remote Ollama host)
- **Git**

### Step 1: Clone the Repository
```bash
git clone <your-repo-url>
cd LLM_Based_Extraction
```

### Step 2: Create Virtual Environment & Install Dependencies
```bash
python -m venv venv

# Windows (PowerShell):
.\venv\Scripts\activate
# Linux / macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### Step 3: Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
# Windows (PowerShell):
Copy-Item .env.example .env
# Linux / macOS:
cp .env.example .env
```

Default `.env` values:
```ini
LLM_PROVIDER="ollama"
LLM_MODEL="gpt-oss:120b"
LLM_BASE_URL="http://localhost:11434"
LLM_TEMPERATURE=0.0
SAFE_INPUT_TOKENS=1500
OVERLAP_TOKENS=150
OLLAMA_TIMEOUT=600
MAX_RESUME_CHAR_LIMIT=25000
```
- **API Key**: No cloud API key is needed because the system uses local Ollama.

### Step 4: Database Setup
No manual database setup is required. On startup, `backend/app/main.py` automatically creates SQLite at `data/app.db` with all required tables (`sessions`, `candidates`, `failed_candidates`, `institution_cache`, `publication_venue_cache`).

### Step 5: Pull & Start Ollama
```bash
ollama pull gpt-oss:120b
ollama serve
```

### Step 6: Start the Web Server
```bash
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```
Open **`http://localhost:8000/`** in your browser.

### Sample Input & Output
- **Sample Input**: Upload any `.pdf`, `.docx`, or `.txt` resume (or a `.zip` archive of resumes) via the Web UI or API.
- **Create Session Request (`POST /api/sessions`)**:
  ```json
  {
    "job_title": "Assistant Professor - Computer Science",
    "required_degree": "PhD",
    "required_specialization": "Computer Science",
    "minimum_experience": 2.0,
    "minimum_publications": 2,
    "publication_window_years": 5,
    "top_n": 2,
    "scoring_weights": {
      "education": 0.35,
      "publication": 0.30,
      "academic_experience": 0.20,
      "industry_experience": 0.15
    }
  }
  ```
- **Sample Output (`GET /api/sessions/{session_id}/shortlist`)**:
  Returns ranked candidates with `eligible: true`, `shortlisted: true`, `rank: 1`, `final_score` (0–100), component scores, and plain-English eligibility `reasons`. Full reports are also written to `results/<session_id>/`.

---

## 7. Evaluation Results

### PDF Text Extraction Benchmark
Comparison of PDF text extraction tools (higher **F1** / **BLEU** is better; lower **CER** is better):

| Tool | F1 Score | CER (lower is better) | BLEU |
|---|---|---|---|
| **PyMuPDF** *(Primary)* | `0.921` | `0.107` | `0.858` |
| **pdfminer** *(Fallback)* | `0.923` | `0.153` | `0.843` |
| **pdfplumber** | `0.877` | `0.096` | `0.793` |

`PyMuPDF` is used as the primary extractor (highest BLEU `0.858`, near-best F1 `0.921`, and lower CER than `pdfminer`), with `pdfminer` as the automatic fallback.

### LLM Structured Extraction Benchmark
Comparison of structured resume extraction accuracy across evaluated models:

| Model | Personal Info | Education F1 | Publications | Experience F1 | Overall Score |
|---|---|---|---|---|---|
| **`gpt-oss:20b`** | `97.3%` | `99.0%` | `90.2%` | `80.8%` | **`91.6%`** |
| `llama3.1:8b` | `85.6%` | `100.0%` | `64.7%` | `92.4%` | `83.3%` |
| `qwen2.5:7b` | `72.1%` | `86.7%` | `73.4%` | `80.3%` | `76.2%` |
| `mistral:7b` | `79.3%` | `84.2%` | `64.9%` | `75.3%` | `75.7%` |

*(Note: Production config is set to `gpt-oss:120b` via Ollama; the benchmark table above shows the evaluated comparison results including `gpt-oss:20b` at `91.6%` overall.)*

### Verified End-to-End Smoke Run (Current Branch)
- Live `uvicorn` server verified: `GET /health` (`200 OK`) and `GET /` (`200 OK`).
- Full API + pipeline flow (`create session` → `upload_files` → `run_session_processing` → `status` → `candidates` → `shortlist` → `report?format=csv` → `delete session`) verified via FastAPI `TestClient` with a mocked Ollama provider.

---

## 8. Troubleshooting Common Errors

| Error / Symptom | Cause | Fix |
|---|---|---|
| `LLM Connection Error: Ollama is unreachable at http://localhost:11434` | Ollama is not running or `LLM_BASE_URL` is wrong | Start Ollama (`ollama serve`) and verify `curl http://localhost:11434/api/tags`. |
| Ollama returns `model 'gpt-oss:120b' not found` | Model not pulled locally | Run `ollama pull gpt-oss:120b`. |
| `Scoring weights must sum to 1.0` (`422`) | Weights in session form don't total `100%` | Ensure `education + publication + academic_experience + industry_experience = 1.0`. |
| Candidate appears under **Manual Screening** | Cleaned resume text `> 25,000` chars | Expected behavior; review manually or increase `MAX_RESUME_CHAR_LIMIT` in `.env`. |
| Scanned PDF extracts empty text | PDF is image-only and OCR libs aren't installed | Install `tesseract-ocr`, `poppler-utils`, `pytesseract`, and `pdf2image`. |
| `Address already in use` on port `8000` | Another process is using port `8000` | Run on another port: `python -m uvicorn backend.app.main:app --port 8080`. |

---

## 9. Limitations and Future Work

- **Requires Running Ollama Instance**: There is no offline heuristic-only fallback if Ollama is unreachable; processing will fail until Ollama is running.
- **Hardware Requirements**: `gpt-oss:120b` is a 120B-parameter model and requires high-VRAM GPUs (or a remote Ollama server via `LLM_BASE_URL`).
- **Single-Node Background Threads & SQLite**: Background jobs run in Python daemon threads (`threading.Thread`) and store state in local SQLite (`data/app.db`), which is ideal for single-server use rather than multi-worker scaling.
- **Scanned PDFs**: OCR is optional and requires system-level Tesseract + Poppler installation.
- **Future Work**: Move background jobs to Celery + Redis, migrate SQLite to PostgreSQL, store uploaded resumes in S3/GCS, and run a formal accuracy benchmark on `gpt-oss:120b`.

---

## 10. Handover Notes (Model, Weights, Cost & Deployment)

- **How to Change the Model**:
  - Edit `LLM_MODEL` in `.env` (for your machine) or the default in `backend/app/config.py` (`LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-oss:120b")`). That is the single place controlling the model across extraction, merging, and classification.
- **How to Change Scoring Weights**:
  - Recruiters can adjust weights per session directly in the Web UI (default: `35%` Education, `30%` Publication, `20%` Academic Exp, `15%` Industry Exp). To change the code defaults, update `ScoringWeights` in `backend/app/schemas/recruiter.py`.
- **API Cost**:
  - **$0 API cost** when running locally via Ollama. The only cost is the compute/GPU hardware hosting Ollama.
- **What Is Needed for Deployment**:
  - A Linux/Windows server (or cloud GPU VM such as Lightning AI / AWS / GCP) with Python 3.11+, Ollama running `gpt-oss:120b`, persistent disk for `data/` and `results/`, and port `8000` exposed behind a reverse proxy (e.g., Nginx with HTTPS and authentication, since the app currently has no user login).

---

## 11. Project Report

For a detailed explanation of the system architecture, extraction pipeline, and scoring formulas, see [docs/Project_Report.pdf](docs/Project_Report.pdf).
