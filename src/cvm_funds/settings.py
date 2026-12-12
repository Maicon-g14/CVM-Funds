from pathlib import Path

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)


class StorageSettings(BaseModel):
    root: Path = Path("./data")

    @property
    def bronze(self) -> Path:
        return self.root / "bronze"


class PipelineSettings(BaseModel):
    workers: int
    restatement_period: int


class CVMSettings(BaseModel):
    base_url: str


class Notify(BaseModel):
    webhook_url: SecretStr = SecretStr("")
    notify_on_success: bool = False


class DatabaseSettings(BaseModel):
    host: str = "localhost"
    port: int = 5432
    name: str
    user: str
    password: SecretStr


class Settings(BaseSettings):
    storage: StorageSettings
    cvm: CVMSettings
    pipeline: PipelineSettings
    notify: Notify = Field(default_factory=Notify)
    db: DatabaseSettings

    model_config = SettingsConfigDict(
        yaml_file="config.yaml",
        env_file=".env",
        env_nested_delimiter="__",
        extra="ignore",
        hide_input_in_errors=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            file_secret_settings,
            YamlConfigSettingsSource(settings_cls),
        )
