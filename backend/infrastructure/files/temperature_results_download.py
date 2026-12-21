"""Publish a complete temperature results folder in the operating system Downloads folder."""
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.infrastructure.files.downloaded_internal_report_source import user_downloads_directory
from backend.infrastructure.files.public_folder_workflow_gateway import _rename_directory_no_replace


def save_to_downloads(folder_name: str, files: dict[str, bytes]) -> Path:
    root = user_downloads_directory().resolve(strict=True)
    # Stage on the same filesystem. Only the fully written folder is published.
    with TemporaryDirectory(prefix='.connlab-t-rise-', dir=root) as temporary:
        staged = Path(temporary) / 'results'
        staged.mkdir()
        for name, contents in files.items():
            with (staged / name).open('xb') as output:
                output.write(contents)
        for copy in range(1000):
            target = root / (folder_name if copy == 0 else f'{folder_name} ({copy + 1})')
            try:
                _rename_directory_no_replace(staged, target)
            except FileExistsError:
                continue
            return target
    raise OSError('No unused temperature results folder name is available.')
