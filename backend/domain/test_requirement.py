"""An ordered pair of Basic Information testing requirements and applicable specifications."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TestRequirementRow:
    """One user-authored row of the Application Form tests and specifications table."""

    tests_to_be_performed: str
    applicable_specifications: str

    @property
    def has_content(self) -> bool:
        return bool(self.tests_to_be_performed.strip() or self.applicable_specifications.strip())
