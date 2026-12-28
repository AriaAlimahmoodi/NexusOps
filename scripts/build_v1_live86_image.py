"""Build one local UI/MCP image with the reviewed live-acceptance fixes.

This does not deploy or push the image. The base is the currently deployed
V1 image. The label records the exact patch hash and checkout revision.
"""
import hashlib
from pathlib import Path
import subprocess
import tempfile

FILES = ("conversation.py", "conversation_gateway.py", "conversation_constraint_evidence.py", "conversation_semantics.py",
         "literal_market_intent.py", "literal_academic_intent.py", "metric_registry.py",
         "computational_engine/metric_scroll.py")
EXTRA_FILES = ("persian_ui/data_gateway.py", "persian_ui/static/app.js",
               "agent/conversation_service.py", "agent/conversation_session.py",
               "agent/evidence_presentation.py", "agent/phase5_metrics.py",
               "agent/semantic_execution.py", "computational_engine/service.py",
               "agent/v1_mcp_access.py", "agent/v1_controller_mcp.py", "retrieval_context.py")
BASE = "nexusops-app:v1-diverse-f0eb153bb8ad"


def main():
    files = {name: (Path("tools") / name).read_bytes() for name in (*FILES, *EXTRA_FILES)}
    digest = hashlib.sha256(b"".join(name.encode() + b"\0" + files[name]
                                    for name in sorted(files))).hexdigest()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    tag = "nexusops-app:v1-live86-" + digest[:12]
    with tempfile.TemporaryDirectory(prefix="nx-live86-") as temp:
        root = Path(temp)
        for name, content in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(content)
        (root / "Dockerfile").write_text("FROM " + BASE + "\n" + "".join(
            "COPY " + name + " /app/tools/" + name + "\n" for name in files), encoding="utf8")
        subprocess.run(["docker", "build", "--label", "org.opencontainers.image.revision=" + revision,
                        "--label", "io.nexusops.source-patch-sha256=" + digest,
                        "-t", tag, str(root)], check=True)
    print("IMAGE", tag, "PATCH", digest, "HEAD", revision, flush=True)


if __name__ == "__main__":
    main()
