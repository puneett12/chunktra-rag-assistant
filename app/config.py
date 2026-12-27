"""Single source of truth for configuration. Everything is overridable via .env."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM
    llm_base_url: str = "http://localhost:11434"
    llm_model: str = "qwen2.5:7b-instruct"
    # "openai": an online service with that kind of API. Questions and the passages
    # found for them are then sent to it
    llm_api: Literal["ollama", "openai"] = "ollama"
    llm_api_key: SecretStr = SecretStr("")

    # Models
    embed_model: str = "BAAI/bge-small-en-v1.5"
    rerank_model: str = "BAAI/bge-reranker-base"

    # Chunking
    chunk_size: int = 900
    chunk_overlap: int = 150
    # Prefix each chunk with its document title and section before indexing,
    # so a clause still knows which contract it belongs to. Requires re-ingest.
    contextual_headers: bool = True
    # Strip repeating page footers ("Source: COMPANY, FORM, DATE") and page-number
    # marks before chunking. Requires re-ingest.
    strip_page_furniture: bool = True

    # Retrieval
    candidates: int = 30
    top_k: int = 5
    # Two-stage retrieval: first work out which document(s) the question is
    # about, then search only inside them. Off until the eval says otherwise.
    auto_scope: bool = False
    scope_docs: int = 3      # how many documents stage 1 keeps
    scope_pool: int = 100    # how many cheap candidates vote in stage 1 (no reranker)
    scope_vote: str = "sum"  # "sum": every chunk's vote counts; "norm": divided by sqrt(doc length)
    # Add contract terms to everyday wording ("capped" -> "limitation of
    # liability") before searching. Off until the eval says otherwise.
    glossary: bool = False

    # Paths
    raw_dir: str = "data/raw"
    index_dir: str = "data/processed"
    # Who may see which document (Phase 4). Read at ingest; changes need a re-ingest.
    access_file: str = "data/access.yaml"
    # Demo users and the access tags each holds. Read when the app starts.
    users_file: str = "data/users.yaml"
    # Who asked what, and which documents they were shown. Ignored by git.
    audit_file: str = "data/audit/audit.jsonl"
    # details of unexpected errors. Can quote document text; ignored by git
    error_file: str = "data/logs/errors.log"
    # Everyday wording -> contract terms. Read once, at the first search.
    glossary_file: str = "data/glossary.yaml"

    # Login. Off: anyone can pick a demo user. On: people sign up and log in on
    # the website, and the demo users in users_file become the roles accounts have.
    require_login: bool = False
    site_url: str = "http://localhost:3000"      # where the website is opened
    accounts_file: str = "data/accounts/accounts.db"
    # "Continue with Google" appears when both are set. See README, "Login"
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    # For a version other people can reach (scripts/public.py). With invite_only,
    # sign-up needs a code from: python -m app.accounts invite
    invite_only: bool = False
    # for each person, in any 24 hours; 0 means no limit
    questions_per_day: int = 0
    reviews_per_day: int = 0
    # for everybody together. Admins are not held to these two, nor counted in them
    site_questions_per_day: int = 0
    site_reviews_per_day: int = 0
    sign_ups_per_day: int = 0

    edgar_user_agent: str = "example@example.com"

    @property
    def raw_path(self) -> Path:
        return ROOT / self.raw_dir

    @property
    def index_path(self) -> Path:
        return ROOT / self.index_dir

    @property
    def access_path(self) -> Path:
        return ROOT / self.access_file

    @property
    def users_path(self) -> Path:
        return ROOT / self.users_file

    @property
    def accounts_path(self) -> Path:
        return ROOT / self.accounts_file

    @property
    def site_origin(self) -> str:
        return self.site_url.rstrip("/")

    @property
    def audit_path(self) -> Path:
        return ROOT / self.audit_file

    @property
    def error_path(self) -> Path:
        return ROOT / self.error_file

    # finished answers kept in memory for repeated questions; 0 turns it off
    answer_cache: int = 200

    # The renewal agent: policy limits, reviews waiting for approval, and what
    # was approved. The last two are ignored by git.
    renewal_policy_file: str = "data/renewal_policy.yaml"
    reviews_dir: str = "data/reviews"
    outbox_dir: str = "data/outbox"
    agent_max_steps: int = 10

    @property
    def renewal_policy_path(self) -> Path:
        return ROOT / self.renewal_policy_file

    @property
    def reviews_path(self) -> Path:
        return ROOT / self.reviews_dir

    @property
    def outbox_path(self) -> Path:
        return ROOT / self.outbox_dir

    @property
    def glossary_path(self) -> Path:
        return ROOT / self.glossary_file


settings = Settings()
