"""Inspect original Excel bytes without launching Excel or changing the source."""
from io import BytesIO

from backend.infrastructure.files.report_authoring_assets import inspect_upload
from backend.infrastructure.office.report_authoring.electrical_workbook import workbook_tables
from backend.modules.ltr import excel_password_for_dl_number


def measurement_tables(name, content, dl):
    if not content or len(content) > 25 * 1024 * 1024:
        raise ValueError('Choose a non-empty measurement source up to 25 MB.')
    if name.lower().endswith('.pdf'):
        from backend.infrastructure.files.mechanical_summary_folder import _pdf_section
        inspect_upload(name, content, 'evidence', dl)
        try:
            section = _pdf_section(name, content, trace=True)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError('Cannot read the instrument PDF. Check the original export.') from exc
        if not section:
            raise ValueError('No supported mechanical instrument readings found in this PDF.')
        return section
    if content.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
        import msoffcrypto
        try:
            source = msoffcrypto.OfficeFile(BytesIO(content))
            source.load_key(password=excel_password_for_dl_number(dl))
            with BytesIO() as readable:
                source.decrypt(readable)
                content = readable.getvalue()
        except Exception as exc:
            raise ValueError('Cannot open this protected workbook for the current project.') from exc
    inspect_upload(name, content, 'evidence', dl)
    try:
        return workbook_tables(content, name)
    except (KeyError, AttributeError, TypeError, IndexError, OverflowError, OSError) as exc:
        raise ValueError('The workbook structure is unreadable. Check the original file.') from exc
