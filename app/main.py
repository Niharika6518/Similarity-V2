from threading import Thread

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .db import get_local_connection

from .task_manager import (
    create_task,
    get_task,
    get_task_logs
)

from .worker import run_worker

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams
)


# ============================================================
# CONFIGURATION
# ============================================================

QDRANT_HOST = "localhost"
QDRANT_PORT = 6333
QDRANT_COLLECTION = "jobs"
VECTOR_SIZE = 768


# ============================================================
# QDRANT CLIENT
# ============================================================

qdrant = QdrantClient(
    host=QDRANT_HOST,
    port=QDRANT_PORT
)


# ============================================================
# FASTAPI
# ============================================================

app = FastAPI(
    title="Job Processing API",
    description=(
        "Processes job orders through intent extraction "
        "and embedding generation, then stores them in Qdrant."
    ),
    version="1.0.0"
)


# ============================================================
# REQUEST MODEL
# ============================================================

class JobProcessingRequest(BaseModel):
    job_ids: list[int]


# ============================================================
# WORKER THREAD
# ============================================================

worker_thread = None


# ============================================================
# STARTUP
# ============================================================

@app.on_event("startup")
def startup_event():

    global worker_thread

    # --------------------------------------------------------
    # 1. RESET INTERRUPTED TASKS
    # --------------------------------------------------------

    conn = None
    cursor = None

    try:

        conn = get_local_connection()
        cursor = conn.cursor()

        cursor.execute(
            """
            UPDATE job_tasks
            SET status = 'pending'
            WHERE status = 'processing'
            """
        )

        conn.commit()

    except Exception as e:

        if conn:
            conn.rollback()

        print(
            f"Task reset error: {e}"
        )

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()

    # --------------------------------------------------------
    # 2. ENSURE QDRANT COLLECTION EXISTS
    # --------------------------------------------------------

    try:

        collections = qdrant.get_collections()

        existing_collections = {
            collection.name
            for collection in collections.collections
        }

        if QDRANT_COLLECTION not in existing_collections:

            qdrant.create_collection(
                collection_name=QDRANT_COLLECTION,
                vectors_config=VectorParams(
                    size=VECTOR_SIZE,
                    distance=Distance.COSINE
                )
            )

            print(
                f"Qdrant collection "
                f"'{QDRANT_COLLECTION}' created"
            )

        else:

            print(
                f"Qdrant collection "
                f"'{QDRANT_COLLECTION}' already exists"
            )

    except Exception as e:

        print(
            f"Qdrant startup error: {e}"
        )

    # --------------------------------------------------------
    # 3. START BACKGROUND WORKER
    # --------------------------------------------------------

    if (
        worker_thread is None
        or not worker_thread.is_alive()
    ):

        worker_thread = Thread(
            target=run_worker,
            daemon=True
        )

        worker_thread.start()

        print(
            "Worker thread launched"
        )


# ============================================================
# HEALTH CHECK
# ============================================================

@app.get("/")
def root():

    return {
        "status": "running",
        "service": "job-processing-api",
        "pipeline": (
            "joborder -> joborder_processed -> "
            "job_intents -> Qdrant"
        )
    }


# ============================================================
# PROCESS JOB ORDERS
# ============================================================

@app.post("/process-jobs")
def process_job_orders(
    request: JobProcessingRequest
):

    job_ids = request.job_ids

    # --------------------------------------------------------
    # VALIDATE INPUT
    # --------------------------------------------------------

    if not job_ids:

        raise HTTPException(
            status_code=400,
            detail="job_ids cannot be empty"
        )

    # Remove duplicates while preserving order.

    job_ids = list(
        dict.fromkeys(job_ids)
    )

    # --------------------------------------------------------
    # CREATE BACKGROUND TASK
    # --------------------------------------------------------

    try:

        task_id = create_task(
            job_ids
        )

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=f"Could not create task: {e}"
        )

    return {
        "status": "queued",
        "task_id": task_id,
        "total_jobs": len(job_ids),
        "pipeline": (
            "joborder -> joborder_processed -> "
            "job_intents -> Qdrant"
        )
    }


# ============================================================
# GET TASK STATUS
# ============================================================

@app.get("/task/{task_id}")
def task_status(
    task_id: str
):

    try:

        task = get_task(
            task_id
        )

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=f"Could not fetch task: {e}"
        )

    if not task:

        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    total_jobs = (
        task.get("total_jobs")
        or 0
    )

    processed_jobs = (
        task.get("processed_jobs")
        or 0
    )

    if total_jobs > 0:

        progress_percentage = round(
            (
                processed_jobs
                / total_jobs
            ) * 100,
            2
        )

    else:

        progress_percentage = 0

    return {
        "task_id": task["task_id"],
        "status": task["status"],
        "total_jobs": total_jobs,
        "processed_jobs": processed_jobs,
        "progress_percentage": progress_percentage
    }


# ============================================================
# GET TASK LOGS
# ============================================================

@app.get("/task/{task_id}/logs")
def task_logs(
    task_id: str
):

    try:

        task = get_task(
            task_id
        )

        if not task:

            raise HTTPException(
                status_code=404,
                detail="Task not found"
            )

        logs = get_task_logs(
            task_id
        )

    except HTTPException:
        raise

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=f"Could not fetch task logs: {e}"
        )

    return {
        "task_id": task_id,
        "logs": logs
    }