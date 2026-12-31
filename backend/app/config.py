from pydantic_settings import BaseSettings, SettingsConfigDict
class Settings(BaseSettings):
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_model: str = "gemini-3.1-flash-lite"
    gemini_tts_model: str = "gemini-3.8-flash-lite-tts"
    gemini_tts_voice: str = "Charon"
    database_url: str = "sqlite:///./data/jarvis.db"
    api_cors_origins: str = "http://localhost:3000"
    greenhouse_boards: str = ""
    lever_sites: str = ""
    ashby_boards: str = ""
    smartrecruiters_companies: str = ""
    himalayas: bool = True            # remote roles open to India, searched by your target roles
    adzuna_app_id: str = ""           # optional: free key from developer.adzuna.com (searches many Indian job sites)
    adzuna_app_key: str = ""
    # Gmail (optional): an OAuth client from Google Cloud Console, type "Web application"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8010/api/gmail/callback"
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")
    @property
    def cors_origins(self): return [x.strip() for x in self.api_cors_origins.split(",") if x.strip()]
    @property
    def app_url(self): return self.cors_origins[0] if self.cors_origins else "http://localhost:3000"
    @property
    def greenhouse_list(self): return [x.strip() for x in self.greenhouse_boards.split(",") if x.strip()]
    @property
    def ashby_list(self): return [x.strip() for x in self.ashby_boards.split(",") if x.strip()]
    @property
    def smartrecruiters_list(self): return [x.strip() for x in self.smartrecruiters_companies.split(",") if x.strip()]
    @property
    def lever_list(self): return [x.strip() for x in self.lever_sites.split(",") if x.strip()]
settings = Settings()
