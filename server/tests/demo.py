"""A local instance filled with invented data, for the browser checks and for looking at the pages.

    python tests/demo.py [port]      # prints the address and the two test tokens

Nothing leaves this machine: compute nodes, Caddy, site containers and AWS are the fakes of the
other test files, and the data lives in a temporary folder.
"""
import json
import socket
import sys
import tempfile
import threading
import time
from datetime import timedelta
from pathlib import Path

import httpx
import uvicorn

from dockerserver.api import create_app
from dockerserver.auth import issue_token
from dockerserver.backends import RemoteNodeBackend
from dockerserver.billing import add_entry, bill_job
from dockerserver.config import Settings
from dockerserver.models import Job, User, utcnow
from dockerserver.scheduler import NodePool
from test_caddy import ORIGINAL, OTHER, FakeCaddy
from test_lambda_admin import NODE, FakeAWS, FakeErr
from test_nodes import TOKEN, FakeNode
from test_sites import FakeRuntime

COMMANDS = ["python train.py --epochs 5", "pytest -q", "python resize_images.py in/ out/", "sh build.sh",
            "python -c \"print(sum(range(10**7)))\"", "python simulate.py --runs 2000 --seed 7 --output /workspace/result.csv"]


def _node(name, up=True, **kw):
    n = FakeNode(name, **kw)
    n.up, n.features = up, ["env", "network"]
    return RemoteNodeBackend(name, f"http://{name}.test:8900", TOKEN, retries=1,
                             transport=httpx.MockTransport(n.handler))


def _fake_aws(lam):
    """Saved Lambda nodes talk to FakeAWS; a test job "runs" at once and prints one line."""
    fake, real = FakeAWS(), lam._backend

    def get_object(Bucket, Key):
        import io
        if Key not in fake.objects:
            raise FakeErr("NoSuchKey")
        return {"Body": io.BytesIO(fake.objects[Key]), "ETag": "1"}

    def invoker(event):
        base = f"fast-compute/jobs/{event['job']}/"
        fake.objects[base + "status.json"] = json.dumps({"status": "succeeded", "exit_code": 0}).encode()
        fake.objects[base + "output.log"] = b"hello from lambda\n"

    def backend(node, **extra):
        b = real(node, lambda_client=fake, s3_client=fake, invoker=invoker, **extra)
        b.client = lambda service: fake
        return b
    fake.get_object, fake.generate_presigned_url = get_object, lambda *a, **k: "https://s3.example/x"
    lam._backend = backend


def build(data: Path, base: str):
    cf, other, root = data / "Caddyfile", data / "other.Caddyfile", data / "root.Caddyfile"
    cf.write_text(ORIGINAL)
    other.write_text(OTHER)
    root.write_text(f"import {cf}\nimport {other}\n")
    s = Settings(data_dir=data / "data", public_url=base, allowed_hosts=["127.0.0.1:*"], caddyfile=cf,
                 caddy_root=root, local_execution=False, node_heartbeat=0, sales_contact="hello@example.com",
                 sales_api_key="", sales_model="")
    s.logs_dir.mkdir(parents=True)
    pool = NodePool(s, nodes=[_node("mini"), _node("windows", up=False)], local=None)
    app = create_app(s, recover=False, pool=pool, site_runtime=FakeRuntime(),
                     caddy_transport=httpx.MockTransport(FakeCaddy(ORIGINAL + OTHER).handler))
    _fake_aws(app.state.lambda_admin)
    now = utcnow()
    with app.state.Session() as db:
        users = [User(name="root", role="admin", max_cpus=8, max_mem_mb=8192),
                 User(name="alice", max_cpus=4, max_mem_mb=4096, max_run_seconds=3600, allow_network=True),
                 User(name="bob"), User(name="carol", active=False)]
        db.add_all(users)
        db.commit()
        for u in users:
            add_entry(db, u.id, 50_000_000, "topup", admin_id=users[0].id, note="starting credits")
        app.state.tokens = {u.name: issue_token(db, u)[1] for u in users}
        states = ["running", "succeeded", "failed", "succeeded", "timeout", "succeeded", "stopped",
                  "out_of_credits", "succeeded", "lost", "succeeded", "killed_by_admin"]
        jobs = []
        for i, st in enumerate(states):
            start = now - timedelta(minutes=2) if st == "running" else now - timedelta(hours=1 + 5 * i)
            jobs.append(Job(user_id=users[1 + i % 2 if i else 1].id, image="python:3.12-slim", command=COMMANDS[i % 6],
                            cpus=[4, 1, 2][i % 3], mem_mb=[2048, 256, 1024][i % 3], timeout_seconds=600,
                            status=st, node="mini", started_at=start, created_at=start,
                            finished_at=None if st == "running" else start + timedelta(seconds=41 + 37 * i),
                            exit_code={"succeeded": 0, "failed": 1}.get(st),
                            cpu_avg_pct=None if st == "running" else 61 + i, cpu_peak_pct=97 + i, mem_peak_mb=180 + 9 * i))
        db.add_all(jobs)
        db.commit()
        for j in jobs:
            (s.logs_dir / f"job-{j.id}.log").write_text("epoch 1/5  loss 0.412\nepoch 5/5  loss 0.142\naccuracy 0.948\n")
            if j.status != "running":
                bill_job(db, j.id)
    return app


def fill(base: str, tokens: dict):
    """What is easier to create through the API: variables, web sites and a Lambda node."""
    def h(name):
        return {"Authorization": f"Bearer {tokens[name]}"}
    with httpx.Client(base_url=base, trust_env=False) as c:
        rs = [c.put("/me/env/API_KEY", headers=h("alice"), json={"value": "not-a-real-key"}),
              c.put("/me/env/MODE", headers=h("alice"), json={"value": "demo"}),
              c.put("/me/sites/portfolio/files/index.html", headers=h("alice"), json={"content": "<h1>Portfolio</h1>"}),
              c.put("/me/sites/drafts/files/index.html", headers=h("alice"), json={"content": "<h1>Draft</h1>"}),
              c.post("/me/sites/portfolio/publish", headers=h("alice")),
              c.get("/sites/alice/portfolio/"),
              c.put("/admin/lambda/credentials", headers=h("root"),
                    json={"access_key_id": "AKIAEXAMPLEEXAMPLE00", "secret_access_key": "example-only-not-a-real-secret"}),
              c.put("/admin/lambda/nodes/aws-lambda", headers=h("root"), json=NODE)]
        for r in rs:
            assert r.status_code < 300, (r.request.url, r.text)


class Demo:
    def __init__(self, data: Path, port: int = 0):
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        self.base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        self.app = build(data, self.base)
        self.tokens = self.app.state.tokens
        self.server = uvicorn.Server(uvicorn.Config(self.app, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [sock]}, daemon=True)
        self.thread.start()
        while not self.server.started:
            if not self.thread.is_alive():
                raise RuntimeError("the demo server did not start")
            time.sleep(0.05)
        fill(self.base, self.tokens)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        d = Demo(Path(tmp), int(sys.argv[1]) if len(sys.argv) > 1 else 8800)
        print(f"{d.base}\nadmin token (/admin-ui): {d.tokens['root']}\nuser token (/ui): {d.tokens['alice']}", flush=True)
        try:
            d.thread.join()
        except KeyboardInterrupt:
            d.stop()
