"""Run the standalone service using its own environment and dependencies."""
import os
from pathlib import Path

from dotenv import load_dotenv
from waitress import serve

from app.api import create_app


if __name__ == "__main__":
    load_dotenv(Path(__file__).with_name(".env"))
    serve(create_app(), host=os.environ.get("ROUTING_BIND_HOST", "127.0.0.1"),
          port=int(os.environ.get("ROUTING_PORT", "8001")), max_request_body_size=1024 * 1024)
