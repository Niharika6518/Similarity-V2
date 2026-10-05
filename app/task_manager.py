import json
import uuid

from .db import get_local_connection


# ============================================================
# CREATE TASK
# ============================================================

def create_task(job_ids: list):
    """
    Create a new background processing task.

    The task will later be picked up by the worker.

    Expected pipeline:
        joborder
            -> joborder_processed
            -> job_intents
            -> Qdrant
    """

    if not job_ids:
        raise ValueError(
            "job_ids cannot be empty"
        )

    conn = None
    cursor = None

    try:

        conn = get_local_connection()
        cursor = conn.cursor()

        task_id = str(uuid.uuid4())

        insert_query = """
        INSERT INTO job_tasks (
            task_id,
            status,
            job_ids,
            total_jobs,
            processed_jobs
        )
        VALUES (%s, %s, %s, %s, %s)
        """

        cursor.execute(
            insert_query,
            (
                task_id,
                "pending",
                json.dumps(job_ids),
                len(job_ids),
                0
            )
        )

        conn.commit()

        return task_id

    except Exception:

        if conn:
            conn.rollback()

        raise

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()


# ============================================================
# GET TASK
# ============================================================

def get_task(task_id: str):
    """
    Get task information using task_id.
    """

    conn = None
    cursor = None

    try:

        conn = get_local_connection()

        cursor = conn.cursor(
            dictionary=True
        )

        cursor.execute(
            """
            SELECT *
            FROM job_tasks
            WHERE task_id = %s
            """,
            (task_id,)
        )

        task = cursor.fetchone()

        return task

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()


# ============================================================
# UPDATE TASK STATUS
# ============================================================

def update_task_status(
    task_id: str,
    status: str
):
    """
    Update the overall status of a task.

    Allowed states:

        pending
        processing
        completed
        failed
    """

    allowed_statuses = {
        "pending",
        "processing",
        "completed",
        "failed"
    }

    if status not in allowed_statuses:

        raise ValueError(
            f"Invalid task status: {status}"
        )

    conn = None
    cursor = None

    try:

        conn = get_local_connection()
        cursor = conn.cursor()

        cursor.execute(
            """
            UPDATE job_tasks
            SET status = %s
            WHERE task_id = %s
            """,
            (
                status,
                task_id
            )
        )

        conn.commit()

    except Exception:

        if conn:
            conn.rollback()

        raise

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()


# ============================================================
# UPDATE TASK PROGRESS
# ============================================================

def update_progress(
    task_id: str,
    processed_jobs: int
):
    """
    Update how many jobs the worker has attempted.

    This represents task progress, not the number of jobs
    successfully stored in Qdrant.

    Individual job/stage success and failure are recorded
    separately in job_task_logs.
    """

    if processed_jobs < 0:
        raise ValueError(
            "processed_jobs cannot be negative"
        )

    conn = None
    cursor = None

    try:

        conn = get_local_connection()
        cursor = conn.cursor()

        cursor.execute(
            """
            UPDATE job_tasks
            SET processed_jobs = %s
            WHERE task_id = %s
            """,
            (
                processed_jobs,
                task_id
            )
        )

        conn.commit()

    except Exception:

        if conn:
            conn.rollback()

        raise

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()
# ============================================================
# LOG JOB STAGE
# ============================================================

def log_task_event(
    task_id: str,
    joborder_id: int,
    stage: str,
    status: str,
    message: str = ""
):
    """
    Log the result of an individual processing stage
    for a particular job.

    Example stages:

        processing
        intent
        embedding

    Logging failure must NOT stop the actual job pipeline.
    """

    conn = None
    cursor = None

    try:

        conn = get_local_connection() 
        cursor = conn.cursor()

        cursor.execute(
            """
            INSERT INTO job_task_logs (
                task_id,
                joborder_id,
                stage,
                status,
                message
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                task_id,
                joborder_id,
                stage,
                status,
                message
            )
        )

        conn.commit()

    except Exception as e:

        if conn:

            try:
                conn.rollback()

            except Exception:
                pass

        print(
            f"[LOGGING ERROR] "
            f"Task {task_id}, "
            f"job {joborder_id}, "
            f"stage {stage}: {e}"
        )

    finally:

        if cursor:

            try:
                cursor.close()

            except Exception:
                pass

        if conn:

            try:
                conn.close()

            except Exception:
                pass


# ============================================================
# GET TASK LOGS
# ============================================================

def get_task_logs(
    task_id: str
):
    """
    Return all logs belonging to a task.
    """

    conn = None
    cursor = None

    try:

        conn = get_local_connection()

        cursor = conn.cursor(
            dictionary=True
        )

        cursor.execute(
            """
            SELECT *
            FROM job_task_logs
            WHERE task_id = %s
            ORDER BY created_at DESC
            """,
            (task_id,)
        )

        logs = cursor.fetchall()

        return logs

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()