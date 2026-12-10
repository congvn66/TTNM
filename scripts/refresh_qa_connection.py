"""Resolve the actual localhost port of this workspace's retained QA container.
Docker may reassign a dynamic host port after restart. Only ignored QA env files
are updated; the project's real .env and all remote DSNs are left unchanged.
"""

from __future__ import annotations
import json
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
import psycopg

ROOT = Path(__file__).resolve().parents[1]


def main():
    path = ROOT / "runtime/test-db.env"
    values = dict(
        line.split("=", 1)
        for line in path.read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    identifier = values["TEST_CONTAINER_ID"]
    assert len(identifier) == 64 and all(c in "0123456789abcdef" for c in identifier)
    uri = urlsplit(values["SOURCELENS_TEST_DATABASE_URL"])
    assert uri.hostname == "127.0.0.1" and uri.path == "/sourcelens_test"
    metadata = json.loads(
        subprocess.check_output(["docker", "inspect", identifier], text=True)
    )[0]
    assert metadata["Id"] == identifier and metadata["Name"].startswith(
        "/sourcelens-it-"
    )
    assert metadata["Config"]["Labels"].get("sourcelens.scope") == "disposable-qa"
    if not metadata["State"]["Running"]:
        raise RuntimeError(
            "The verified QA container is stopped. Start it in Docker Desktop first."
        )
    ports = metadata["NetworkSettings"]["Ports"]["5432/tcp"]
    assert (
        len(ports) == 1
        and ports[0]["HostIp"] == "127.0.0.1"
        and ports[0]["HostPort"].isdigit()
    )
    port = ports[0]["HostPort"]
    credentials = uri.netloc.rsplit("@", 1)[0]
    test_url = uri._replace(netloc=f"{credentials}@127.0.0.1:{port}").geturl()
    qa_url = uri._replace(
        netloc=f"{credentials}@127.0.0.1:{port}", path="/sourcelens_qa"
    ).geturl()
    with psycopg.connect(qa_url, connect_timeout=3) as connection:
        actual = connection.execute("SELECT current_database()").fetchone()[0]
        assert actual == "sourcelens_qa"
    path.write_text(
        f"DATABASE_URL={test_url}\nSOURCELENS_TEST_DATABASE_URL={test_url}\nTEST_CONTAINER_ID={identifier}\n",
        encoding="utf-8",
    )
    (ROOT / "runtime/qa-db.env").write_text(
        f"DATABASE_URL={qa_url}\n", encoding="utf-8"
    )
    print(
        f"QA PostgreSQL verified at 127.0.0.1:{port}; live .env unchanged", flush=True
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
