import json
import os
import time

import requests
from pathlib import Path
from dotenv import load_dotenv

from .db import get_local_connection


ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(ENV_PATH)
load_dotenv()


AWS_BEARER_TOKEN_BEDROCK = os.getenv(
    "AWS_BEARER_TOKEN"
)

AWS_BEDROCK_MODEL_ID = os.getenv(
    "AWS_BEDROCK_MODEL_ID"
)

BEDROCK_API_URL = (
    "https://bedrock-runtime.us-east-1.amazonaws.com/"
    f"model/{AWS_BEDROCK_MODEL_ID}/invoke"
)

HEADERS = {
    "Authorization": f"Bearer {AWS_BEARER_TOKEN_BEDROCK}",
    "Content-Type": "application/json"
}


def call_llm_for_intent(
    semantic_text: str
) -> dict:

    prompt = f"""
You are an expert Information Extraction AI specializing in technical job descriptions.

Your task is to analyze the given job description and extract structured information that accurately represents the intent of the role.

The extracted information will later be converted into semantic embeddings for job matching. Therefore consistency, precision, and completeness are more important than writing quality.

====================================================
GENERAL INSTRUCTIONS
====================================================

- Carefully read the complete job description before extracting information.
- The job description may be fully structured, partially structured, or completely unstructured.
- Always prefer explicitly stated information.
- Infer information only when it is strongly supported by the context.
- Never hallucinate, invent, or assume information.
- Ignore duplicate information.
- Ignore company marketing, diversity statements, legal notices, benefits, and promotional content.
- Preserve technical meaning while removing unnecessary wording.
- Return ONLY valid JSON.
- Every JSON key must exactly match the Output Format.
- Do not add additional keys.
- Do not rename keys.
- Do not return explanations.
- Do not return markdown.
- Do not wrap the output inside code blocks.

====================================================
FIELD EXTRACTION RULES
====================================================

Job Title
----------
Extract the advertised job title.

If the job title is missing but another field clearly represents the role (such as Project Role), use that value.

Return a concise title only.

Project Role
------------
Extract the primary functional role performed by the candidate.

Return only one primary role.

Do not include seniority, location, company names or technologies unless they are an essential part of the role.

Project Role Description
------------------------
Describe the primary purpose of the role in one or two concise sentences.

Do not copy the entire job description.

Management Level
----------------
Extract the seniority or management level only if explicitly mentioned.

If unavailable return "".

Location
--------
Extract the primary work location.

Include Remote, Hybrid or Onsite only if explicitly mentioned.

Experience
----------
Extract the minimum experience requirement required for the role.

If multiple experience requirements are present, choose the one most directly related to the role.

Preserve the wording from the job description.

Must Have Skills
----------------
Extract only mandatory technical skills, technologies, programming languages, platforms, frameworks, tools, databases, cloud services or domain-specific expertise.

Include only skills that are clearly required.

Do not include responsibilities.

Do not include soft skills.

Good To Have Skills
-------------------
Extract only optional or preferred technical skills.

Do not duplicate skills already present in Must Have Skills.

Educational Qualification
-------------------------
Extract only the educational qualification requirement if explicitly mentioned.

Summary
-------
Write a concise summary describing the purpose of the role, major responsibilities, and technical focus.

Do not repeat every responsibility.

Do not copy the original text verbatim.

Roles & Responsibilities
------------------------
Extract the actual work responsibilities performed by the candidate.

Remove duplicate or overlapping responsibilities.

Return concise responsibility statements.

Professional & Technical Skills
-------------------------------
Extract additional technical knowledge, tools, frameworks, methodologies, platforms, certifications and technologies that are relevant to the role but are not already listed under Must Have Skills.

Do not include soft skills.

Additional Information
----------------------
Extract any additional job-specific information that may help distinguish this role, such as certifications, work authorization, travel requirements, security clearance, employment type or other meaningful requirements.

Ignore generic company information.

====================================================
NORMALIZATION RULES
====================================================

- Remove duplicate skills.
- Normalize spacing.
- Keep original technology names.
- Preserve acronyms.
- Preserve version numbers where present.
- Preserve domain terminology.
- Do not rewrite technology names.
- Do not merge unrelated skills.

====================================================
MISSING VALUES
====================================================

For missing string fields return:
""

For missing list fields return:
[]

====================================================
OUTPUT FORMAT
====================================================

{{
    "Job Title": "",
    "Project Role": "",
    "Project Role Description": "",
    "Management Level": "",
    "Location": "",
    "Experience": "",
    "Must Have Skills": [],
    "Good To Have Skills": [],
    "Educational Qualification": "",
    "Summary": "",
    "Roles & Responsibilities": [],
    "Professional & Technical Skills": [],
    "Additional Information": ""
}}

====================================================
JOB DESCRIPTION
====================================================

Input:
{semantic_text}
""".strip()

    payload = {
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "text": prompt
                    }
                ]
            }
        ],
        "inferenceConfig": {
            "temperature": 0,
            "maxTokens": 2500
        }
    }

    max_retries = 3

    for attempt in range(1, max_retries + 1):

        try:

            response = requests.post(
                BEDROCK_API_URL,
                headers=HEADERS,
                json=payload,
                timeout=60
            )

            if response.status_code == 200:
                break

            print(
                f"Bedrock error "
                f"(attempt {attempt}/{max_retries}): "
                f"{response.status_code}"
            )

            print(response.text)

            # Retry temporary Bedrock/server errors
            if response.status_code in (
                429,
                500,
                502,
                503,
                504
            ):
                if attempt < max_retries:
                    time.sleep(2 * attempt)
                    continue

            # Do not retry permanent errors such as
            # 400, 401, 403, etc.
            raise Exception(
                f"Bedrock call failed: "
                f"{response.status_code}"
            )

        except requests.RequestException as e:

            print(
                f"Bedrock request failed "
                f"(attempt {attempt}/{max_retries}): "
                f"{e}"
            )

            if attempt == max_retries:
                raise

            time.sleep(2 * attempt)

    result = response.json()

    output_text = ""

    if (
        "output" in result
        and "message" in result["output"]
    ):
        content = result["output"]["message"].get(
            "content",
            []
        )

        if content:
            output_text = content[0].get(
                "text",
                ""
            )

    elif "choices" in result:
        output_text = (
            result["choices"][0]
            ["message"]
            ["content"]
        )

    clean_text = output_text.strip()

    if clean_text.startswith("```"):
        clean_text = (
            clean_text
            .replace("```json", "")
            .replace("```", "")
            .strip()
        )

    try:
        return json.loads(clean_text)

    except json.JSONDecodeError:

        start = clean_text.find("{")
        end = clean_text.rfind("}") + 1

        if start != -1 and end > start:

            try:
                return json.loads(
                    clean_text[start:end]
                )

            except json.JSONDecodeError:
                pass

    return {}


def normalize_llm_output(
    llm_result: dict
) -> dict:

    normalized = {
        "job_title": "",
        "project_role": "",
        "project_role_description": "",
        "management_level": "",
        "location": "",
        "experience": "",
        "must_have_skills": [],
        "good_to_have_skills": [],
        "educational_qualification": "",
        "summary": "",
        "roles_and_responsibilities": [],
        "professional_and_technical_skills": [],
        "additional_information": ""
    }

    if not isinstance(
        llm_result,
        dict
    ):
        return normalized

    normalized["job_title"] = str(
        llm_result.get(
            "Job Title",
            ""
        )
    ).strip()

    normalized["project_role"] = str(
        llm_result.get(
            "Project Role",
            ""
        )
    ).strip()

    normalized[
        "project_role_description"
    ] = str(
        llm_result.get(
            "Project Role Description",
            ""
        )
    ).strip()

    normalized["experience"] = str(
        llm_result.get(
            "Experience",
            ""
        )
    ).strip()

    normalized["management_level"] = str(
        llm_result.get(
            "Management Level",
            ""
        )
    ).strip()

    normalized["location"] = str(
        llm_result.get(
            "Location",
            ""
        )
    ).strip()

    must_have = llm_result.get(
        "Must Have Skills",
        []
    )

    normalized["must_have_skills"] = (
        must_have
        if isinstance(must_have, list)
        else []
    )

    good_to_have = llm_result.get(
        "Good To Have Skills",
        []
    )

    normalized["good_to_have_skills"] = (
        good_to_have
        if isinstance(good_to_have, list)
        else []
    )

    normalized[
        "educational_qualification"
    ] = str(
        llm_result.get(
            "Educational Qualification",
            ""
        )
    ).strip()

    normalized["summary"] = str(
        llm_result.get(
            "Summary",
            ""
        )
    ).strip()

    responsibilities = llm_result.get(
        "Roles & Responsibilities",
        []
    )

    normalized[
        "roles_and_responsibilities"
    ] = (
        responsibilities
        if isinstance(
            responsibilities,
            list
        )
        else []
    )

    professional_skills = (
        llm_result.get(
            "Professional & Technical Skills",
            []
        )
    )

    normalized[
        "professional_and_technical_skills"
    ] = (
        professional_skills
        if isinstance(
            professional_skills,
            list
        )
        else []
    )

    normalized[
        "additional_information"
    ] = str(
        llm_result.get(
            "Additional Information",
            ""
        )
    ).strip()

    return normalized


def build_intent(job_ids: list):

    if not job_ids:
        return {
            "status": "no_jobs_provided",
            "processed_jobs": 0,
            "successful_job_ids": [],
            "failed_jobs": []
        }

    conn = None
    read_cursor = None
    write_cursor = None

    failed_jobs = []
    successful_job_ids = []

    try:

        conn = get_local_connection()

        read_cursor = conn.cursor(
            dictionary=True
        )

        write_cursor = conn.cursor()

        format_strings = ",".join(
            ["%s"] * len(job_ids)
        )

        select_query = f"""
        SELECT
            joborder_id,
            company_id,
            client_job_id,
            semantic_text,
            location_1,
            job_level

        FROM joborder_processed

        WHERE semantic_text IS NOT NULL
          AND TRIM(semantic_text) <> ''
          AND joborder_id IN ({format_strings})
        """

        read_cursor.execute(
            select_query,
            tuple(job_ids)
        )

        rows = read_cursor.fetchall()

        insert_query = """
        INSERT INTO job_intents (

            joborder_id,
            company_id,
            client_job_id,

            location_1,
            location_2,

            management_level,
            experience,

            job_title,
            core_role,
            project_role_description,

            must_have_skills,
            secondary_skills,
            professional_and_technical_skills,

            responsibilities,

            summary,
            educational_qualification,
            additional_information,

            raw_llm_output
        )

        VALUES (

            %s, %s, %s,
            %s, %s,
            %s, %s,
            %s, %s, %s,
            %s, %s, %s,
            %s,
            %s, %s, %s,
            %s
        )

        ON DUPLICATE KEY UPDATE

            company_id = VALUES(company_id),
            client_job_id = VALUES(client_job_id),

            location_1 = VALUES(location_1),
            location_2 = VALUES(location_2),

            management_level = VALUES(management_level),
            experience = VALUES(experience),

            job_title = VALUES(job_title),
            core_role = VALUES(core_role),

            project_role_description =
                VALUES(project_role_description),

            must_have_skills =
                VALUES(must_have_skills),

            secondary_skills =
                VALUES(secondary_skills),

            professional_and_technical_skills =
                VALUES(
                    professional_and_technical_skills
                ),

            responsibilities =
                VALUES(responsibilities),

            summary =
                VALUES(summary),

            educational_qualification =
                VALUES(educational_qualification),

            additional_information =
                VALUES(additional_information),

            raw_llm_output =
                VALUES(raw_llm_output)
        """

        for row in rows:

            joborder_id = row[
                "joborder_id"
            ]

            company_id = row[
                "company_id"
            ]

            client_job_id = row[
                "client_job_id"
            ]

            semantic_text = (
                row["semantic_text"] or ""
            )

            try:

                llm_result = call_llm_for_intent(
                    semantic_text
                )

                if not llm_result:

                    failed_jobs.append({
                        "joborder_id":
                            joborder_id,
                        "error":
                            "Empty LLM response"
                    })

                    continue

                parsed = normalize_llm_output(
                    llm_result
                )

                if not (
                    parsed["job_title"]
                    or parsed["project_role"]
                    or parsed["must_have_skills"]
                    or parsed[
                        "professional_and_technical_skills"
                    ]
                    or parsed["summary"]
                ):

                    failed_jobs.append({
                        "joborder_id":
                            joborder_id,
                        "error":
                            "LLM returned no meaningful intent"
                    })

                    continue

                location_1 = (
                    row["location_1"] or ""
                ).strip()

                location_2 = (
                    parsed["location"] or ""
                ).strip()

                management_level = (
                    parsed["management_level"]
                    or row["job_level"]
                    or ""
                ).strip()

                values = (

                    joborder_id,
                    company_id,
                    client_job_id,

                    location_1,
                    location_2,

                    management_level,
                    parsed["experience"],

                    parsed["job_title"],
                    parsed["project_role"],
                    parsed[
                        "project_role_description"
                    ],

                    json.dumps(
                        parsed[
                            "must_have_skills"
                        ]
                    ),

                    json.dumps(
                        parsed[
                            "good_to_have_skills"
                        ]
                    ),

                    json.dumps(
                        parsed[
                            "professional_and_technical_skills"
                        ]
                    ),

                    json.dumps(
                        parsed[
                            "roles_and_responsibilities"
                        ]
                    ),

                    parsed["summary"],

                    parsed[
                        "educational_qualification"
                    ],

                    parsed[
                        "additional_information"
                    ],

                    json.dumps(
                        llm_result
                    )
                )

                write_cursor.execute(
                    insert_query,
                    values
                )

                successful_job_ids.append(
                    joborder_id
                )

            except Exception as e:

                print(
                    f"Failed for joborder_id "
                    f"{joborder_id}: {e}"
                )

                failed_jobs.append({
                    "joborder_id":
                        joborder_id,
                    "error":
                        str(e)
                })

                continue

        conn.commit()

        return {
            "status": "intent_done",
            "processed_jobs": len(
                successful_job_ids
            ),
            "successful_job_ids":
                successful_job_ids,
            "failed_jobs":
                failed_jobs
        }

    except Exception as e:

        if conn:
            conn.rollback()

        print(
            f"Intent processing failed: {e}"
        )

        return {
            "status": "intent_failed",
            "processed_jobs": 0,
            "successful_job_ids": [],
            "failed_jobs": failed_jobs,
            "error": str(e)
        }

    finally:

        if read_cursor:
            read_cursor.close()

        if write_cursor:
            write_cursor.close()

        if conn:
            conn.close()