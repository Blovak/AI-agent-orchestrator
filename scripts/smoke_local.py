"""Manual integration check against a running local app and real Ollama."""
import json
import re
import time

import httpx

with httpx.Client(base_url="http://127.0.0.1:8765", timeout=120, trust_env=False) as client:
    page = client.get("/")
    client.headers["X-Orchestrator-Token"] = re.search(r'name="orchestrator-token" content="([^"]+)"', page.text)[1]
    health = client.get("/api/health").json()
    print("Health:", health)
    assert health["ollama"]
    demo = client.post("/api/servers/demo/test")
    demo.raise_for_status()
    print("Tools:", [t["name"] for t in demo.json()["tools"]])
    cid = client.post("/api/conversations").json()["id"]
    run = client.post(f"/api/conversations/{cid}/messages", json={"content": "Sečti 28 a 47 pomocí nástroje add. Odpověz česky jednou větou."})
    run.raise_for_status()
    deadline = time.monotonic() + 180
    approved = set()
    while time.monotonic() < deadline:
        state = client.get(f"/api/conversations/{cid}").json()
        current = state["run"]
        for call in current["pending"]:
            if call["id"] in approved:
                continue
            # Only the harmless, bundled arithmetic demo is approved by this smoke test.
            allowed = call["server"] == "demo" and call["tool"] == "add" and call["arguments"] == {"a": 28, "b": 47}
            client.post(f'/api/runs/{current["id"]}/approvals/{call["id"]}', json={"allowed": allowed}).raise_for_status()
            approved.add(call["id"])
            print("Decision:", call["tool"], allowed)
        if current["status"] not in ("running", "approval"):
            print("Run:", current["status"])
            print("Messages:", json.dumps(state["messages"], ensure_ascii=False))
            print("Conversation:", cid)
            exported = client.get(f"/api/conversations/{cid}/export")
            assert exported.status_code == 200
            print("Audit events:", len(exported.text.splitlines()))
            if current["status"] != "completed":
                print(exported.text[-5000:])
                raise SystemExit(1)
            break
        time.sleep(.5)
    else:
        client.post(f'/api/runs/{current["id"]}/cancel')
        raise SystemExit("Model response timed out; run cancelled")
