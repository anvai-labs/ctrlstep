"""Browser acceptance test. Requires Python Playwright and its Chromium binary."""

import os
import secrets
from playwright.sync_api import sync_playwright, expect
from smoke import database, http, port, service, workflow

op, wk = secrets.token_hex(20), secrets.token_hex(20)
with database() as db, service(
    db, f"127.0.0.1:{port()}", op, wk
) as base, sync_playwright() as pw:
    graph = workflow(
        "shipment-review",
        [
            {"id": "report", "activity": "receipt", "needs": ["manifest", "quantity"]},
            {"id": "manifest", "activity": "check"},
            {"id": "quantity", "activity": "check"},
        ],
    )
    http(base, "/v1/runs", op, graph)
    for activity in ["check", "check", "receipt"]:
        lease = http(base, "/v1/claim", wk, {"activity": activity})
        http(
            base,
            "/v1/resolve",
            wk,
            {
                **{k: lease[k] for k in ("run_id", "task", "token")},
                "outcome": {"status": "success", "output": {"verified": True}},
            },
        )
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
    page = browser.new_page(viewport={"width": 1230, "height": 840})
    assert page.goto(base + "/ui").status == 200
    page.get_by_label("Operator token").fill(op)
    page.get_by_role("button", name="Connect").click()
    page.get_by_role("button", name="shipment-review").click()
    dag = page.locator("ctrlstep-graph")
    expect(dag.locator("path[data-edge]")).to_have_count(2)
    expect(dag.get_by_role("button")).to_have_count(3)
    dag.get_by_role("button", name="report, succeeded, attempt 1").click()
    expect(dag.get_by_text("verified", exact=False).first).to_be_visible()
    if os.getenv("SCREENSHOT"):
        page.screenshot(path=os.environ["SCREENSHOT"])
    page.get_by_role("button", name="Disconnect").click()
    expect(page.get_by_label("Operator token")).to_be_visible()
    assert not page.locator("ctrlstep-graph svg").count()
    browser.close()
    print("standalone inspector: two edges, three tasks, selected output, disconnected")
