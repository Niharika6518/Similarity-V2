import os
import mysql.connector
from pathlib import Path
from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(ENV_PATH)
load_dotenv()


def get_source_connection():

    return mysql.connector.connect(
        host=os.getenv("SOURCE_DB_HOST"),
        user=os.getenv("SOURCE_DB_USER"),
        port=int(os.getenv("SOURCE_DB_PORT", "33060")),
        password=os.getenv("SOURCE_DB_PASSWORD"),
        database=os.getenv("SOURCE_DB_NAME")
    )


def get_local_connection():
    return mysql.connector.connect(
        host=os.getenv("LOCAL_DB_HOST"),
        user=os.getenv("LOCAL_DB_USER"),
        password=os.getenv("LOCAL_DB_PASSWORD"),
        database=os.getenv("LOCAL_DB_NAME")
    )
