"""Failure paths that real Excel cannot reliably reproduce on demand."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.infrastructure.office.mechanical_summary_excel_copy import copy_instrument_sheet


@pytest.mark.parametrize("previous", [False, True])
@pytest.mark.parametrize("failure", ["copy", "missing"])
def test_instrument_copy_restores_excel_option_and_refuses_incomplete_evidence(previous, failure):
    excel = SimpleNamespace(CopyObjectsWithCells=previous)
    target = Mock()
    target.Worksheets.Count = 1
    target.Worksheets.return_value.Shapes.Count = 0

    def copy(*, After):
        assert After is target.Worksheets(1)
        assert excel.CopyObjectsWithCells
        if failure == "copy":
            raise RuntimeError("Excel rejected copy")
        target.Worksheets.Count = 2

    source = SimpleNamespace(Name="Force", Shapes=SimpleNamespace(Count=1), Copy=copy)
    with pytest.raises(RuntimeError if failure == "copy" else ValueError,
                       match="rejected copy" if failure == "copy" else "omitted drawings"):
        copy_instrument_sheet(excel, source, target)
    assert excel.CopyObjectsWithCells is previous
