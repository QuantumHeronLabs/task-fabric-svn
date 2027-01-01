#!/usr/bin/env python3
"""Minimal buyer-facing synthetic proof for task-fabric-svn governance claims.

Uses only Python stdlib, a loopback fake upstream, and a temporary directory.
No external network calls, paid APIs, live state, or repository edits.

Run from the repository root:
    python3 -I -B scripts/repro_proxy_proof.py --repo .
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

TEST_HMAC_SECRET = "synthetic-buyer-proof-hmac-secret-not-real"
TEST_ROUTER_KEY = "synthetic-buyer-proof-router-key-not-real"


class FakeUpstreamHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        self.server.requests.append({
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": json.loads(raw.decode("utf-8")) if raw else {},
        })
        payload = json.dumps({"id": "synthetic-ok", "choices": []}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class FakeUpstream(http.server.HTTPServer):
    allow_reuse_address = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), FakeUpstreamHandler)
        self.requests: list[dict] = []
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        host, port = self.server_address
        return f"http://{host}:{port}/v1/chat/completions"


def unix_post(sock_path: str, path: str, body: dict, headers: dict[str, str] | None = None):
    raw = json.dumps(body).encode("utf-8")
    hdrs = {
        "Host": "localhost",
        "Content-Type": "application/json",
        "Content-Length": str(len(raw)),
    }
    if headers:
        hdrs.update(headers)
    req = f"POST {path} HTTP/1.0\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5.0)
        s.connect(sock_path)
        s.sendall(req.encode("utf-8") + raw)
        chunks = []
        while True:
            data = s.recv(65536)
            if not data:
                break
            chunks.append(data)
    head, payload = b"".join(chunks).split(b"\r\n\r\n", 1)
    status_line = head.split(b"\r\n", 1)[0].decode("utf-8", errors="replace")
    status_code = int(status_line.split()[1])
    return status_code, json.loads(payload.decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Synthetic task-fabric-svn proxy proof")
    parser.add_argument("--repo", required=True,
                        help="Path to task-fabric-svn checkout")
    args = parser.parse_args()

    t0 = time.monotonic()
    repo = Path(args.repo).resolve()
    scripts_dir = repo / "scripts"
    proxy_script = scripts_dir / "task_inference_proxy.py"
    if not proxy_script.is_file():
        print(f"ERROR: proxy script not found at {proxy_script}", file=sys.stderr)
        return 2

    git_rev = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()

    # Import repository modules without writing bytecode into the checkout.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(scripts_dir))
    import task_containment  # noqa: E402
    import task_inference_proxy as proxy_mod  # noqa: E402

    print(f"repo: {repo}")
    print(f"head: {git_rev}")
    print(f"python: {sys.version.split()[0]}")
    print()

    checks: list[tuple[str, bool, str]] = []
    def record(name: str, ok: bool, detail: str):
        checks.append((name, ok, detail))
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name}: {detail}")

    with tempfile.TemporaryDirectory(prefix="qhl-tf-proof-") as tmp:
        tmp_path = Path(tmp)
        sock_path = str(tmp_path / "proxy.socket")
        manifest_path = tmp_path / "manifest.json"
        contract = {
            "task_id": "task-synthetic-proof-1",
            "trace_id": "trace-synthetic-1",
            "model": "synthetic/model-a",
            "consumer": "synthetic-buyer-proof",
            "destination": "http://127.0.0.1:20128/v1/chat/completions",
            "max_request_bytes": 512,
            "max_requests": 3,
        }
        config = {
            "schema": 1,
            "harness_executable": "/bin/true",
            "proxy_socket": sock_path,
            "contract": contract,
        }
        manifest_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        os.chmod(manifest_path, 0o600)

        # 1. Fail-closed startup without HMAC secret
        # No inherited credentials or Python injection paths. An explicit
        # non-service loopback upstream prevents touching the configured
        # real router even if a future regression unexpectedly starts.
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(proxy_script), "--config", str(manifest_path),
             "--upstream", "http://127.0.0.1:1/v1/chat/completions"],
            env={}, capture_output=True, text=True, timeout=5,
        )
        ok1 = proc.returncode == 2 and "TASK_FABRIC_SVN_PROXY_HMAC_SECRET is not set" in proc.stderr
        record("fail_closed_no_secret", ok1, f"rc={proc.returncode} stderr={proc.stderr.strip()!r}")

        # Start real proxy against loopback FakeUpstream
        upstream = FakeUpstream()
        server = proxy_mod.build_server(config, upstream.url, TEST_HMAC_SECRET, TEST_ROUTER_KEY)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # 2. Contract handshake matches task_containment verifier
            try:
                task_containment.verify_proxy(config)
                record("contract_handshake", True, "GET /_task-fabric-svn/contract matched manifest")
            except Exception as e:
                record("contract_handshake", False, repr(e))

            # 3. Model pinning (request #1 of 3)
            code, body = unix_post(sock_path, "/v1/chat/completions", {
                "model": "synthetic/unapproved-model",
                "messages": [{"role": "user", "content": "hi"}],
            })
            err_code = body.get("error", {}).get("code")
            ok3 = code == 400 and err_code == "task_proxy_model_mismatch" and len(upstream.requests) == 0
            record("model_pinning", ok3, f"http={code} error={err_code} upstream_calls={len(upstream.requests)}")

            # 4. Valid request: header/metadata stripping + HMAC attestation + auth replacement (request #2 of 3)
            code, body = unix_post(
                sock_path,
                "/v1/chat/completions",
                {
                    "model": "synthetic/model-a",
                    "messages": [{"role": "user", "content": "ping"}],
                    "metadata": {"task_fabric_svn_consumer": "spoofed", "keep": "yes"},
                },
                headers={
                    "Authorization": "Bearer spoofed-client-key",
                    "X-Task-Fabric-Svn-Consumer": "spoofed-consumer",
                    "X-Task-Fabric-Svn-Trace-Id": "spoofed-trace",
                },
            )
            forwarded = upstream.requests[0] if upstream.requests else {}
            fh = forwarded.get("headers", {})
            fb = forwarded.get("body", {})
            att = fh.get("x-task-fabric-svn-consumer-attestation", "")
            att_ok = False
            if att.startswith("v1,"):
                ver, ts, mac = att.split(",", 2)
                msg = "\n".join([ver, contract["consumer"], contract["trace_id"], contract["task_id"], ts])
                expected_mac = hmac.new(TEST_HMAC_SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()
                att_ok = hmac.compare_digest(mac, expected_mac)
            ok4 = (
                code == 200
                and len(upstream.requests) == 1
                and fh.get("authorization") == f"Bearer {TEST_ROUTER_KEY}"
                and fh.get("x-task-fabric-svn-consumer") == contract["consumer"]
                and fh.get("x-task-fabric-svn-trace-id") == contract["trace_id"]
                and fh.get("x-task-fabric-svn-work-id") == contract["task_id"]
                and att_ok
                and fb.get("metadata") == {"keep": "yes"}
            )
            record(
                "identity_strip_and_attest",
                ok4,
                f"http={code} auth_replaced={fh.get('authorization') == f'Bearer {TEST_ROUTER_KEY}'} "
                f"consumer={fh.get('x-task-fabric-svn-consumer')} hmac_valid={att_ok} "
                f"metadata={fb.get('metadata')}",
            )

            # 5. Request-body byte limit (request #3 of 3)
            code, body = unix_post(sock_path, "/v1/chat/completions", {
                "model": "synthetic/model-a",
                "messages": [{"role": "user", "content": "x" * 700}],
            })
            err_code = body.get("error", {}).get("code")
            ok5 = code == 413 and err_code == "task_proxy_body_too_large" and len(upstream.requests) == 1
            record("max_request_bytes", ok5, f"http={code} error={err_code} upstream_calls={len(upstream.requests)}")

            # 6. Request-count limit (request #4 > max_requests=3; counts rejected attempts too)
            code, body = unix_post(sock_path, "/v1/chat/completions", {
                "model": "synthetic/model-a",
                "messages": [{"role": "user", "content": "over-limit"}],
            })
            err_code = body.get("error", {}).get("code")
            ok6 = code == 429 and err_code == "task_proxy_limit_exceeded" and len(upstream.requests) == 1
            record("max_requests", ok6, f"http={code} error={err_code} upstream_calls={len(upstream.requests)}")
        finally:
            server.shutdown()
            server.server_close()
            upstream.shutdown()
            upstream.server_close()

    elapsed = time.monotonic() - t0
    passed = sum(1 for _, ok, _ in checks if ok)
    print()
    print(f"summary: {passed}/{len(checks)} checks passed in {elapsed:.3f}s")
    print("scope_note: does NOT test USD dollar budgets (max_cost_usd), per-token accounting, "
          "or unknown-price rejection (separate Governor service).")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
