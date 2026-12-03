"""Preserve early Purpose drafts that predate portable source metadata."""
from sqlalchemy import inspect, text


def migrate_purpose_provenance(engine):
    with engine.begin() as connection:
        columns = {c["name"] for c in inspect(connection).get_columns("report_purpose_revisions")}
        for name, length in (("template_name", 200), ("source_name", 255), ("source_sha256", 64)):
            if name not in columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE report_purpose_revisions ADD COLUMN {name} VARCHAR({length}) NOT NULL DEFAULT ''"
                )
        if not inspect(connection).has_table("report_chapter_templates"):
            return
        connection.exec_driver_sql("""
            UPDATE report_purpose_revisions
               SET (template_name, source_name, source_sha256) =
                   (SELECT name, source_name, source_sha256 FROM report_chapter_templates
                     WHERE id = report_purpose_revisions.template_id)
             WHERE template_name = '' AND template_id IN
                   (SELECT id FROM report_chapter_templates WHERE section = 'purpose')
        """)


def historical_template_rows(session):
    if not inspect(session.get_bind()).has_table("report_chapter_templates"):
        return ()
    return session.execute(text("""
        SELECT id, name, text, source_name, source_sha256 FROM report_chapter_templates WHERE section = 'purpose'
    """)).mappings().all()
