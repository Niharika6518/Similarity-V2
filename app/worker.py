import time
import json
import threading

from .db import get_local_connection

from .job_processed import process_jobs
from .job_intent import build_intent
from .job_embeddings import build_embeddings

from .task_manager import (
    update_task_status,
    update_progress,
    log_task_event
)

BATCH_SIZE = 50

def fetch_pending_task():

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
            WHERE status = 'pending'
            ORDER BY created_at ASC
            LIMIT 1
            """
        )

        return cursor.fetchone()

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()


# ============================================================
# LOG RESULT OF ONE PIPELINE STAGE
# ============================================================

def log_stage_result(
    task_id,
    input_job_ids,
    result,
    stage
):

    failed_jobs = result.get(
        "failed_jobs",
        []
    )

    successful_job_ids = result.get(
        "successful_job_ids",
        []
    )

    failed_lookup = {
        item["joborder_id"]: item.get(
            "error",
            "Unknown error"
        )
        for item in failed_jobs
    }

    successful_set = set(
        successful_job_ids
    )

    for job_id in input_job_ids:

        if job_id in failed_lookup:

            log_task_event(
                task_id,
                job_id,
                stage,
                "failed",
                failed_lookup[job_id]
            )

        elif job_id in successful_set:

            log_task_event(
                task_id,
                job_id,
                stage,
                "success"
            )

        else:

            # The job entered this stage but the stage
            # returned neither success nor failure.
            #
            # Do not silently mark the job successful.

            log_task_event(
                task_id,
                job_id,
                stage,
                "failed",
                (
                    "Job was not returned as "
                    "successful or failed by "
                    "this stage"
                )
            )


# ============================================================
# WORKER
# ============================================================

def run_worker():

    print(
        f"Worker thread id: "
        f"{threading.get_ident()}"
    )

    print("Worker started...")

    while True:

        # ====================================================
        # 1. FETCH TASK
        # ====================================================

        try:

            task = fetch_pending_task()

        except Exception as e:

            print(
                f"[Worker] Error fetching task: "
                f"{e}"
            )

            time.sleep(10)

            continue

        if not task:

            time.sleep(5)

            continue

        task_id = task["task_id"]

        # ====================================================
        # 2. PARSE JOB IDS
        # ====================================================

        try:

            job_ids = json.loads(
                task["job_ids"]
            )

        except Exception as e:

            print(
                f"Invalid job_ids for task "
                f"{task_id}: {e}"
            )

            update_task_status(
                task_id,
                "failed"
            )

            continue

        if not isinstance(job_ids, list):

            print(
                f"Invalid job_ids format "
                f"for task {task_id}"
            )

            update_task_status(
                task_id,
                "failed"
            )

            continue

        if not job_ids:

            print(
                f"No jobs found in task "
                f"{task_id}"
            )

            update_progress(
                task_id,
                0
            )

            update_task_status(
                task_id,
                "completed"
            )

            continue

        print(
            f"Processing task {task_id} "
            f"with {len(job_ids)} jobs"
        )

        # ====================================================
        # 3. START TASK
        # ====================================================

        try:

            update_task_status(
                task_id,
                "processing"
            )

            attempted_jobs = 0

            qdrant_ready_jobs = 0

            # =================================================
            # 4. PROCESS JOBS IN BATCHES
            # =================================================

            for i in range(
                0,
                len(job_ids),
                BATCH_SIZE
            ):

                batch = job_ids[
                    i:i + BATCH_SIZE
                ]

                batch_number = (
                    i // BATCH_SIZE
                ) + 1

                print(
                    f"Starting batch "
                    f"{batch_number} "
                    f"with {len(batch)} jobs"
                )

                # =============================================
                # STAGE 1
                #
                # joborder
                #     ↓
                # joborder_processed
                # =============================================

                process_result = process_jobs(
                    batch
                )

                log_stage_result(
                    task_id,
                    batch,
                    process_result,
                    "processing"
                )

                processed_ids = (
                    process_result.get(
                        "successful_job_ids",
                        []
                    )
                )

                print(
                    f"Processing stage: "
                    f"{len(processed_ids)}/"
                    f"{len(batch)} succeeded"
                )

                # =============================================
                # STAGE 2
                #
                # joborder_processed
                #     ↓
                # Bedrock
                #     ↓
                # job_intents
                # =============================================

                intent_ids = []

                if processed_ids:

                    intent_result = build_intent(
                        processed_ids
                    )

                    log_stage_result(
                        task_id,
                        processed_ids,
                        intent_result,
                        "intent"
                    )

                    intent_ids = (
                        intent_result.get(
                            "successful_job_ids",
                            []
                        )
                    )

                print(
                    f"Intent stage: "
                    f"{len(intent_ids)}/"
                    f"{len(processed_ids)} "
                    f"succeeded"
                )

                # =============================================
                # STAGE 3
                #
                # job_intents
                #     ↓
                # SentenceTransformer
                #     ↓
                # Qdrant
                # =============================================

                embedded_ids = []

                if intent_ids:

                    embedding_result = (
                        build_embeddings(
                            intent_ids
                        )
                    )

                    log_stage_result(
                        task_id,
                        intent_ids,
                        embedding_result,
                        "embedding"
                    )

                    embedded_ids = (
                        embedding_result.get(
                            "successful_job_ids",
                            []
                        )
                    )

                print(
                    f"Embedding stage: "
                    f"{len(embedded_ids)}/"
                    f"{len(intent_ids)} "
                    f"succeeded"
                )

                # =============================================
                # IMPORTANT
                #
                # PIPELINE STOPS HERE.
                #
                # NO SIMILARITY CALCULATION.
                # NO SIMILARITY TABLE INSERT.
                #
                # Jobs in embedded_ids are now ready
                # inside Qdrant.
                # =============================================

                qdrant_ready_jobs += len(
                    embedded_ids
                )

                # =============================================
                # UPDATE TASK PROGRESS
                #
                # Progress represents jobs ATTEMPTED,
                # not only jobs that successfully reached
                # Qdrant.
                # =============================================

                attempted_jobs += len(
                    batch
                )

                update_progress(
                    task_id,
                    attempted_jobs
                )

                print(
                    f"Task progress: "
                    f"{attempted_jobs}/"
                    f"{task['total_jobs']} "
                    f"attempted"
                )

            # =================================================
            # 5. TASK FINISHED
            # =================================================

            update_progress(
                task_id,
                task["total_jobs"]
            )

            update_task_status(
                task_id,
                "completed"
            )

            print(
                f"Task {task_id} completed"
            )

            print(
                f"Attempted jobs: "
                f"{attempted_jobs}"
            )

            print(
                f"Qdrant ready jobs: "
                f"{qdrant_ready_jobs}"
            )

            print(
                f"Failed before Qdrant: "
                f"{attempted_jobs - qdrant_ready_jobs}"
            )

        # ====================================================
        # 6. UNEXPECTED TASK-LEVEL FAILURE
        # ====================================================

        except Exception as e:

            print(
                f"Task {task_id} failed: "
                f"{e}"
            )

            try:

                update_task_status(
                    task_id,
                    "failed"
                )

            except Exception as status_error:

                print(
                    f"Could not update task "
                    f"{task_id} status: "
                    f"{status_error}"
                )


# ============================================================
# RUN WORKER DIRECTLY
# ============================================================

if __name__ == "__main__":

    run_worker()