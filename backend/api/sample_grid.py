"""Bounded, Chapter 3-only table metadata. Word-visible values stay in BlockEdit.rows."""
from typing import Annotated, Literal

from pydantic import BaseModel, Field

Key = Annotated[str, Field(min_length=1, max_length=80, pattern=r'^[\w-]+$')]


class SampleColumn(BaseModel):
    id: Key
    label: str = Field(min_length=1, max_length=500)
    role: Literal['description', 'part', 'lot', 'base', 'plating', 'lubricant', 'housing', 'custom']
    width: float | None = Field(default=None, ge=5, le=500, allow_inf_nan=False)
    hidden: bool = False
    values: list[Annotated[str, Field(max_length=20000)]] | None = Field(default=None, max_length=249)


class SampleGridState(BaseModel):
    row_ids: list[Key] = Field(max_length=249)
    columns: list[SampleColumn] = Field(min_length=2, max_length=63)
