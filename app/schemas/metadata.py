"""Pydantic v2 schemas for configurable file metadata extraction & recorder profiles."""
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class FieldPolicy(BaseModel):
    """Storage and visibility policy for one canonical metadata field."""

    store: bool = False
    show_in_ui: bool = False
    export_csv: bool = False
    send_to_llm: bool = False


class MetadataProfile(BaseModel):
    """Ordered recorder extraction profile combining pros, container tags, and filename placeholders."""

    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    enabled: bool = True
    builtin: bool = False
    match_mode: Literal["has_pros", "filename_regex", "always"] = "always"
    match_pattern: str = Field(default="", max_length=500)
    sources: List[Literal["pros", "tags", "filename"]] = Field(
        default_factory=lambda: ["pros", "tags", "filename"]
    )
    filename_template: str = Field(default="", max_length=500)
    tag_mappings: Dict[str, str] = Field(default_factory=dict)
    talkgroup_template: str = Field(default="", max_length=250)


class FileMetadataConfig(BaseModel):
    """Persisted configuration stored in system_settings (key='file_metadata_config')."""

    version: int = 1
    profiles: List[MetadataProfile] = Field(default_factory=list)
    fields: Dict[str, FieldPolicy] = Field(default_factory=dict)


class MetadataFieldCatalogItem(BaseModel):
    """Static definition of one canonical metadata field."""

    key: str
    label: str
    description: str
    core: bool
    pros_key: Optional[str] = None
    placeholder: str
    proscan_specs: List[str] = Field(default_factory=list)


class PlaceholderTokenInfo(BaseModel):
    """Token descriptor shown in the Settings placeholder chip palette."""

    token: str
    field: str
    label: str
    description: str


class MetadataConfigResponse(BaseModel):
    """Response returned by GET/PUT/POST /api/settings/metadata."""

    model_config = ConfigDict(from_attributes=True)

    config: FileMetadataConfig
    field_catalog: List[MetadataFieldCatalogItem]
    placeholder_tokens: List[PlaceholderTokenInfo]
    proscan_tokens: List[PlaceholderTokenInfo]


class MetadataUiPolicyResponse(BaseModel):
    """Lightweight UI/export field policy exposed to authenticated frontend views."""

    fields: Dict[str, FieldPolicy]


class MetadataDbPreview(BaseModel):
    """Exact column & JSON preview that QueueProcessor would save to log_entries."""

    talkgroup: str
    radio_id: Optional[str] = None
    radio_alias: Optional[str] = None
    system_name: Optional[str] = None
    tgid: Optional[str] = None
    frequency: Optional[str] = None
    extra_metadata: Dict[str, Any] = Field(default_factory=dict)


class MetadataTestResponse(BaseModel):
    """Result returned by POST /api/settings/metadata/test live sample tester."""

    filename: str
    matched_profile_id: Optional[str] = None
    matched_profile_name: Optional[str] = None
    raw_sources: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    resolved_fields: Dict[str, str] = Field(default_factory=dict)
    db_preview: MetadataDbPreview
