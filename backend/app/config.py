import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env if present
load_dotenv()

BASE_DIR = Path(__file__).resolve().parents[2]

class Settings:
    PROJECT_NAME: str = "Recruiter Resume Shortlisting & Ranking System"
    VERSION: str = "1.0.0"
    
    # Storage Directories
    DATA_DIR: Path = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
    SESSIONS_DIR: Path = DATA_DIR / "sessions"
    CACHE_DIR: Path = DATA_DIR / "cache"
    TEST_RESUMES_DIR: Path = DATA_DIR / "test_resumes"
    DB_PATH: Path = DATA_DIR / "app.db"
    
    # LLM Settings
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "ollama") # ollama, openai, mock
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-oss:120b")
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "http://localhost:11434")
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "")
    LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.0"))
    
    # Token & Chunking Controls
    # SAFE_INPUT_TOKENS: maximum resume-text tokens per LLM call.
    # Keep this well below the model's context limit to leave room for the
    # prompt template overhead (~3,900 tokens).  llama3.2-3B reliably
    # generates structured JSON for resume chunks up to ~1,500 tokens;
    # larger inputs cause the model to return {} (empty).
    SAFE_INPUT_TOKENS: int = int(os.getenv("SAFE_INPUT_TOKENS", "1500"))
    MAX_INPUT_TOKENS: int = int(os.getenv("MAX_INPUT_TOKENS", "2000"))
    OVERLAP_TOKENS: int = int(os.getenv("OVERLAP_TOKENS", "150"))
    OLLAMA_TIMEOUT: int = int(os.getenv("OLLAMA_TIMEOUT", "600"))
    LLM_MAX_RETRIES: int = int(os.getenv("LLM_MAX_RETRIES", "3"))
    LLM_RETRY_DELAY: float = float(os.getenv("LLM_RETRY_DELAY", "1.0"))
    CHUNK_CACHE_ENABLED: bool = os.getenv("CHUNK_CACHE_ENABLED", "true").lower() == "true"
    
    # Resume Length Threshold (Manual Screening)
    MAX_RESUME_CHAR_LIMIT: int = int(os.getenv("MAX_RESUME_CHAR_LIMIT", "25000"))
    
    # Tier Weights
    TIER_1_SCORE: float = 1.00
    TIER_2_SCORE: float = 0.66
    TIER_3_SCORE: float = 0.33
    
    RESULTS_DIR: Path = Path(os.getenv("RESULTS_DIR", BASE_DIR / "results"))
    
    def __init__(self):
        self.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        self.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self.TEST_RESUMES_DIR.mkdir(parents=True, exist_ok=True)
        self.RESULTS_DIR.mkdir(parents=True, exist_ok=True)

settings = Settings()