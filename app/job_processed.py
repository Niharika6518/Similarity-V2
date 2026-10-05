import re
import html

from .db import (
    get_local_connection,
    get_source_connection
)


def clean_html_text(text: str) -> str:

    if not text:
        return ""

    text = html.unescape(str(text))

    text = re.sub(
        r"<!--.*?-->",
        " ",
        text,
        flags=re.DOTALL
    )

    text = re.sub(
        r"<(script|style).*?>.*?</\1>",
        " ",
        text,
        flags=re.DOTALL | re.IGNORECASE
    )

    text = re.sub(
        r"<[^>]+>",
        " ",
        text
    )

    text = re.sub(
        r"\s+",
        " ",
        text
    ).strip()

    return text


def build_semantic_text(
    title: str,
    location: str,
    level: str,
    description: str,
    skills: str
) -> str:

    clean_title = clean_html_text(title)
    clean_level = clean_html_text(level)
    clean_location = clean_html_text(location)
    clean_description = clean_html_text(description)
    clean_skills = clean_html_text(skills)

    semantic_parts = []

    if clean_title:
        semantic_parts.append(
            f"Job Title: {clean_title}"
        )

    if clean_skills:
        semantic_parts.append(
            f"Skills: {clean_skills}"
        )

    if clean_level:
        semantic_parts.append(
            f"Job Level: {clean_level}"
        )

    if clean_location:
        semantic_parts.append(
            f"Location: {clean_location}"
        )

    if clean_description:
        semantic_parts.append(
            f"Description: {clean_description}"
        )

    semantic_text = "\n".join(
        semantic_parts
    )

    semantic_text = re.sub(
        r"\s+",
        " ",
        semantic_text
    ).strip()

    return semantic_text


def process_jobs(job_ids: list):

    if not job_ids:

        return {
            "status": "no_jobs_provided",
            "processed_jobs": 0,
            "successful_job_ids": [],
            "failed_jobs": []
        }

    source_conn = None
    source_cursor = None

    local_conn = None
    local_cursor = None

    failed_jobs = []
    successful_job_ids = []

    try:

        # ====================================================
        # SOURCE DATABASE
        #
        # Read:
        #   joborder
        #   acc_joborders
        # ====================================================

        source_conn = get_source_connection()

        source_cursor = source_conn.cursor(
            dictionary=True
        )

        format_strings = ",".join(
            ["%s"] * len(job_ids)
        )

        select_query = f"""
        SELECT
            j.joborder_id,
            j.company_id,
            j.city AS location_1,
            j.level AS salt_level,
            j.title,
            j.description AS salt_description,
            j.skills AS salt_skill,
            j.client_job_id,
            j.date_created AS source_job_created_at,

            aj.primary_skill AS acc_skill,
            aj.primary_location AS acc_location_1,
            aj.level AS acc_level

        FROM joborder j

        LEFT JOIN acc_joborders aj
            ON aj.job_req_id = j.client_job_id

        WHERE j.deleted_at IS NULL
          AND j.joborder_id IN ({format_strings})
        """

        source_cursor.execute(
            select_query,
            tuple(job_ids)
        )

        rows = source_cursor.fetchall()

        found_ids = {row.get("joborder_id") for row in rows}
        for job_id in job_ids:
            if job_id not in found_ids:
                failed_jobs.append({
                    "joborder_id": job_id,
                    "error": "Job not found in source database or marked deleted"
                })

        # ====================================================
        # LOCAL DATABASE
        #
        # Write:
        #   joborder_processed
        # ====================================================

        local_conn = get_local_connection()

        local_cursor = local_conn.cursor()

        insert_query = """
        INSERT INTO joborder_processed (
            joborder_id,
            company_id,
            client_job_id,
            raw_title,
            location_1,
            job_level,
            raw_description,
            raw_skills,
            clean_title,
            clean_description,
            clean_skills,
            semantic_text,
            source_job_created_at
        )
        VALUES (
            %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s,
            %s,
            %s
        )

        ON DUPLICATE KEY UPDATE

            company_id = VALUES(company_id),
            client_job_id = VALUES(client_job_id),

            raw_title = VALUES(raw_title),
            location_1 = VALUES(location_1),
            job_level = VALUES(job_level),
            raw_description = VALUES(raw_description),
            raw_skills = VALUES(raw_skills),

            clean_title = VALUES(clean_title),
            clean_description = VALUES(clean_description),
            clean_skills = VALUES(clean_skills),

            semantic_text = VALUES(semantic_text),

            source_job_created_at =
                VALUES(source_job_created_at)
        """

        # ====================================================
        # PROCESS EACH SOURCE JOB
        # ====================================================

        for row in rows:

            joborder_id = row.get(
                "joborder_id"
            )

            try:

                company_id = row.get(
                    "company_id"
                )

                client_job_id = row.get(
                    "client_job_id"
                )

                source_job_created_at = row.get(
                    "source_job_created_at"
                )

                raw_title = (
                    row.get("title")
                    or ""
                )

                location_1 = (
                    str(
                        row.get("location_1")
                        or ""
                    ).strip()
                    or
                    str(
                        row.get("acc_location_1")
                        or ""
                    ).strip()
                )

                job_level = (
                    str(
                        row.get("salt_level")
                        or ""
                    ).strip()
                    or
                    str(
                        row.get("acc_level")
                        or ""
                    ).strip()
                )

                raw_description = (
                    row.get("salt_description")
                    or ""
                )

                raw_skills = (
                    str(
                        row.get("salt_skill")
                        or ""
                    ).strip()
                    or
                    str(
                        row.get("acc_skill")
                        or ""
                    ).strip()
                )

                clean_title = clean_html_text(
                    raw_title
                )

                clean_description = clean_html_text(
                    raw_description
                )

                clean_skills = clean_html_text(
                    raw_skills
                )

                semantic_text = build_semantic_text(
                    raw_title,
                    location_1,
                    job_level,
                    raw_description,
                    raw_skills
                )

                if not semantic_text:

                    failed_jobs.append({
                        "joborder_id": joborder_id,
                        "error": "Empty semantic_text"
                    })

                    continue

                values = (
                    joborder_id,
                    company_id,
                    client_job_id,

                    raw_title,
                    location_1,
                    job_level,
                    raw_description,
                    raw_skills,

                    clean_title,
                    clean_description,
                    clean_skills,

                    semantic_text,

                    source_job_created_at
                )

                local_cursor.execute(
                    insert_query,
                    values
                )

                # Job successfully reached
                # joborder_processed.

                successful_job_ids.append(
                    joborder_id
                )

            except Exception as e:

                print(
                    f"Processing failed for "
                    f"{joborder_id}: {e}"
                )

                failed_jobs.append({
                    "joborder_id": joborder_id,
                    "error": str(e)
                })

        # ====================================================
        # COMMIT LOCAL WRITES
        # ====================================================

        local_conn.commit()

        return {
            "status": "processing_done",
            "processed_jobs": len(successful_job_ids),
            "successful_job_ids": successful_job_ids,
            "failed_jobs": failed_jobs
        }

    except Exception as e:

        if local_conn:
            try:
                local_conn.rollback()
            except Exception:
                pass

        print(
            f"Job processing failed: {e}"
        )

        return {
            "status": "processing_failed",
            "processed_jobs": 0,
            "successful_job_ids": [],
            "failed_jobs": [
                {
                    "joborder_id": job_id,
                    "error": str(e)
                }
                for job_id in job_ids
            ],
            "error": str(e)
        }

    finally:

        if source_cursor:
            try:
                source_cursor.close()
            except Exception:
                pass

        if source_conn:
            try:
                source_conn.close()
            except Exception:
                pass

        if local_cursor:
            try:
                local_cursor.close()
            except Exception:
                pass

        if local_conn:
            try:
                local_conn.close()
            except Exception:
                pass