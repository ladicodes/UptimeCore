"""Minimal demo service. Two copies run behind Nginx; INSTANCE_NAME tells them apart."""

import os
import socket
import time

from flask import Flask, jsonify

app = Flask(__name__)

INSTANCE_NAME = os.environ.get("INSTANCE_NAME", "local")
STARTED_AT = time.time()


@app.get("/")
def index():
    return jsonify(
        message=f"Hello from {INSTANCE_NAME}",
        instance=INSTANCE_NAME,
        hostname=socket.gethostname(),
    )


@app.get("/health")
def health():
    # Kept deliberately cheap: a health check must not become a source of load.
    return jsonify(
        status="ok",
        instance=INSTANCE_NAME,
        uptime_seconds=round(time.time() - STARTED_AT, 1),
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
