"""Open a verified public-sync document or take the operator to its folder."""
from pathlib import Path

from backend.infrastructure.files.local_folder_open_gateway import open_explorer_folder
from backend.infrastructure.project_library.material_paths import checked_material_path, display_path, shell_path
from backend.infrastructure.project_library.search_files import open_document


_VIEWABLE_DOCUMENTS = {
    ".pdf", ".pptx", ".docx", ".xlsx", ".txt", ".csv",
    ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff",
}


def open_sync_conflict_target(path: Path, location: str) -> str:
    """The caller resolves the project and side. Recheck the item before shell access."""
    target = checked_material_path(path)
    if location == "public_parent":
        if not target.is_dir():
            raise ValueError("公共目录的位置已变更，请重新检查。")
        folder = display_path(target)
        message = "已打开公共目录。"
    elif location in {"local_file", "public_file"}:
        if not target.is_file():
            raise ValueError("文件的位置已变更，请重新检查。")
        document = display_path(target)
        if document.suffix.casefold() in _VIEWABLE_DOCUMENTS:
            open_document(document)
            return "已打开本地文件。" if location == "local_file" else "已打开公共文件。"
        folder = display_path(target.parent)
        message = f"已打开所在目录，可在其中查看 {document.name}。"
    else:
        raise ValueError("请选择要查看的文件或目录。")
    try:
        open_explorer_folder(str(folder), launch_path=shell_path(folder))
    except RuntimeError as exc:
        raise ValueError("请在运行 ConnLab 的 Windows 电脑上打开目录。") from exc
    return message
