import json

from sentence_transformers import SentenceTransformer
from .db import get_local_connection
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct


QDRANT_HOST = "localhost"
QDRANT_PORT = 6333
QDRANT_COLLECTION = "jobs"

EMBEDDING_MODEL = "BAAI/bge-base-en-v1.5"
EMBEDDING_DIMENSION = 768


qdrant = QdrantClient(
    host=QDRANT_HOST,
    port=QDRANT_PORT
)

model = SentenceTransformer(
    EMBEDDING_MODEL
)


def parse_json(value):
    if not value:
        return []

    if isinstance(value, list):
        return value

    try:
        parsed = json.loads(value)

        if isinstance(parsed, list):
            return parsed

        return []

    except (json.JSONDecodeError, TypeError):
        return []


def build_embedding_text(row: dict) -> str:
 
    job_title = (
        row.get("job_title") or ""
    ).strip()

    core_role = (
        row.get("core_role") or ""
    ).strip()

    role_description = (
        row.get("project_role_description") or ""
    ).strip()

    management_level = (
        row.get("management_level") or ""
    ).strip()

    experience = (
        row.get("experience") or ""
    ).strip()

    location_1 = (
        row.get("location_1") or ""
    ).strip()

    location_2 = (
        row.get("location_2") or ""
    ).strip()

    summary = (
        row.get("summary") or ""
    ).strip()

    must_have = parse_json(
        row.get("must_have_skills")
    )

    secondary = parse_json(
        row.get("secondary_skills")
    )

    professional = parse_json(
        row.get(
            "professional_and_technical_skills"
        )
    )

    responsibilities = parse_json(
        row.get("responsibilities")
    )

    sections = []

    if job_title:
        sections.append(
            f"Job Title: {job_title}"
        )

    if core_role:
        sections.append(
            f"Core Role: {core_role}"
        )

    if role_description:
        sections.append(
            f"Role Description: {role_description}"
        )

    if management_level:
        sections.append(
            f"Management Level: {management_level}"
        )

    if experience:
        sections.append(
            f"Experience: {experience}"
        )

    if location_1:
        sections.append(
            f"Primary Location: {location_1}"
        )

    if (
        location_2
        and location_2.lower() != location_1.lower()
    ):
        sections.append(
            f"Additional Location: {location_2}"
        )

    if must_have:
        sections.append(
            "Must Have Skills: "
            + ", ".join(
                map(str, must_have)
            )
        )

    if secondary:
        sections.append(
            "Secondary Skills: "
            + ", ".join(
                map(str, secondary)
            )
        )

    if professional:
        sections.append(
            "Professional Technical Skills: "
            + ", ".join(
                map(str, professional)
            )
        )

    if responsibilities:
        sections.append(
            "Responsibilities: "
            + "; ".join(
                map(str, responsibilities)
            )
        )

    if summary:
        sections.append(
            f"Summary: {summary}"
        )

    embedding_text = "\n\n".join(
        sections
    ).strip()

    if not embedding_text:

        semantic_text = (
            row.get("semantic_text") or ""
        ).strip()

        embedding_text = semantic_text[:3000]

    return embedding_text


def build_embeddings(job_ids: list):

    if not job_ids:
        return {
            "status": "no_jobs_provided",
            "processed_jobs": 0,
            "successful_job_ids": [],
            "failed_jobs": []
        }

    conn = None
    read_cursor = None

    failed_jobs = []
    successful_job_ids = []

    try:

        conn = get_local_connection()

        read_cursor = conn.cursor(
            dictionary=True
        )

        format_strings = ",".join(
            ["%s"] * len(job_ids)
        )

        select_query = f"""
        SELECT

            ji.joborder_id,
            ji.company_id,
            ji.client_job_id,

            ji.job_title,
            ji.core_role,
            ji.project_role_description,

            ji.management_level,
            ji.experience,

            ji.location_1,
            ji.location_2,

            ji.must_have_skills,
            ji.secondary_skills,
            ji.professional_and_technical_skills,

            ji.responsibilities,

            ji.summary,
            ji.educational_qualification,
            ji.additional_information,

            jp.semantic_text,
            jp.clean_title,
            jp.clean_skills,
            jp.job_level,
            jp.source_job_created_at

        FROM job_intents ji

        INNER JOIN joborder_processed jp
            ON ji.joborder_id = jp.joborder_id

        WHERE ji.joborder_id IN ({format_strings})
        """

        read_cursor.execute(
            select_query,
            tuple(job_ids)
        )

        rows = read_cursor.fetchall()

        found_job_ids = {
            row["joborder_id"]
            for row in rows
        }

        # Explicitly mark requested jobs that were not found.
        for job_id in job_ids:

            if job_id not in found_job_ids:

                failed_jobs.append({
                    "joborder_id": job_id,
                    "error": (
                        "Job not found in "
                        "job_intents/joborder_processed"
                    )
                })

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

                embedding_text = build_embedding_text(
                    row
                )

                if not embedding_text:

                    failed_jobs.append({
                        "joborder_id": joborder_id,
                        "error": "Empty embedding text"
                    })

                    continue

                source_job_created_at = row.get(
                    "source_job_created_at"
                )

                if source_job_created_at is None:

                    failed_jobs.append({
                        "joborder_id": joborder_id,
                        "error": (
                            "source_job_created_at "
                            "is missing"
                        )
                    })

                    continue

                source_job_created_timestamp = int(
                    source_job_created_at.timestamp()
                )

                vector = model.encode(
                    embedding_text,
                    normalize_embeddings=True
                ).tolist()

                if len(vector) != EMBEDDING_DIMENSION:

                    failed_jobs.append({
                        "joborder_id": joborder_id,
                        "error": (
                            f"Invalid embedding dimension: "
                            f"{len(vector)}"
                        )
                    })

                    continue

                qdrant.upsert(
                    collection_name=QDRANT_COLLECTION,
                    points=[
                        PointStruct(
                            id=joborder_id,
                            vector=vector,
                            payload={
                                "content": embedding_text,

                                "metadata": {

                                    "joborder_id":
                                        joborder_id,

                                    "company_id":
                                        company_id,

                                    "client_job_id":
                                        client_job_id,

                                    "title":
                                        row.get(
                                            "clean_title"
                                        ) or "",

                                    "skills":
                                        row.get(
                                            "clean_skills"
                                        ) or "",

                                    "job_level":
                                        row.get(
                                            "job_level"
                                        ) or "",

                                    "location":
                                        row.get(
                                            "location_1"
                                        ) or "",


                                    "source_job_created_at":
                                        source_job_created_timestamp,

                                    "embedding_model":
                                        EMBEDDING_MODEL
                                }
                            }
                        )
                    ]
                )

                successful_job_ids.append(
                    joborder_id
                )

            except Exception as e:

                print(
                    f"Embedding failed for "
                    f"joborder_id {joborder_id}: {e}"
                )

                failed_jobs.append({
                    "joborder_id": joborder_id,
                    "error": str(e)
                })

                continue

        return {
            "status": "embedding_done",
            "processed_jobs": len(
                successful_job_ids
            ),
            "successful_job_ids":
                successful_job_ids,
            "failed_jobs": failed_jobs
        }

    except Exception as e:

        print(
            f"Embedding process failed: {e}"
        )

        return {
            "status": "embedding_failed",
            "processed_jobs": len(
                successful_job_ids
            ),
            "successful_job_ids":
                successful_job_ids,
            "failed_jobs": failed_jobs,
            "error": str(e)
        }

    finally:

        if read_cursor:
            read_cursor.close()

        if conn:
            conn.close()