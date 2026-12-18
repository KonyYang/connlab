"""Request shape for replacing a whole, reviewed Chapter 3 photo sequence."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

Slot = Annotated[str, Field(pattern=r'^photo-[1-9]\d{0,8}$')]


class LinkedSample(BaseModel):
    row: int = Field(ge=1, le=250)
    part: str = Field(min_length=1, max_length=1000)


class PlannedPhoto(BaseModel):
    slot_id: Slot | None = None
    replaced_slot_id: Slot | None = None
    source_id: str | None = Field(default=None, min_length=1, max_length=100)
    file_index: int | None = Field(default=None, ge=0, lt=40)
    rotation_degrees: Literal[0, 90, 180, 270] = 0
    sample_rows: list[LinkedSample] = Field(default_factory=list, max_length=249)
    caption: str = Field(default='', max_length=500)

    @model_validator(mode='after')
    def check_source(self):
        if sum(s is not None for s in (self.slot_id, self.source_id, self.file_index)) != 1:
            raise ValueError('Choose a Word photo, project photo or file for each position.')
        if self.slot_id and self.replaced_slot_id:
            raise ValueError('Use a new image when replacing a Word photo.')
        return self


class PhotoGroup(BaseModel):
    caption: str = Field(default='', max_length=2000)
    layout: Literal['auto', 'single', 'pairs', 'first', 'triples'] = 'auto'
    photos: list[PlannedPhoto] = Field(min_length=1, max_length=40)


class PhotoPlan(BaseModel):
    # Omitting photo_plan leaves photos unchanged. An explicit empty list removes all.
    groups: list[PhotoGroup] = Field(max_length=40)

    @model_validator(mode='after')
    def check_assignments(self):
        photos = [p for group in self.groups for p in group.photos]
        if len(photos) > 40:
            raise ValueError('Use up to 40 sample photographs.')
        slots = [p.slot_id or p.replaced_slot_id for p in photos if p.slot_id or p.replaced_slot_id]
        if len(set(slots)) != len(slots):
            raise ValueError('Choose each existing sample photograph only once.')
        return self
