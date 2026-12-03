from pydantic import BaseModel, ConfigDict, Field


class ForceSource(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    expected_revision: int = Field(ge=0)
    source_id: str = Field(min_length=1, max_length=128)


class ForceSelection(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    key: str = Field(min_length=1, max_length=200)
    group_id: str = Field(min_length=1, max_length=128)
    row_id: str = Field(min_length=1, max_length=128)
    step_token: str = Field(min_length=1, max_length=64)
    limit: str = Field(pattern=r'^\d{1,12}(\.\d{1,10})?$')
    precision: int = Field(ge=0, le=8, default=1)
    bounded: bool = False
    basis: str = Field(min_length=1, max_length=2000)


class ForceConfirm(ForceSource):
    preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    selections: list[ForceSelection] = Field(min_length=1, max_length=512)
    confirmed_by: str = Field(min_length=1, max_length=255, default='Lab User')


class ForceCopy(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    expected_revision: int = Field(ge=0)
    expected_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class ForceWrite(ForceCopy):
    result_ids: list[str] = Field(min_length=1, max_length=512)


class ForceKeep(ForceCopy):
    result_id: str = Field(min_length=1, max_length=128)
    actual: str = Field(max_length=10000)
    confirmed_by: str = Field(min_length=1, max_length=255, default='Lab User')
