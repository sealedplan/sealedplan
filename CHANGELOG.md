# Changelog

Covers the four Python packages: `sealedplan`, `sealedplan-mcp`, `sealedplan-langgraph`
and `sealedplan-openai-agents`. Package versions are separate from the contract version
in [`spec/SPEC.md`](spec/SPEC.md). Before 1.0, a minor release may break compatibility.

## 0.1.3

Only `sealedplan` changes. The adapters stay at 0.1.1 and work with this version.

- `sealedplan`:
  - `Runtime(alert=...)` is called after an apply or reconcile that finds a difference
    from the plan or cannot check a resource. `sealedplan.notify` has senders for Slack
    and Microsoft Teams. Alerts contain only the plan hash, action name and counts.
  - Documented: a change that no precondition covers is not caught before apply.

## 0.1.2

Only `sealedplan` changes. The adapters stay at 0.1.1 and work with this version.

- `sealedplan`:
  - `LightkubeApi`, a Kubernetes client for `k8s.scale_deployment`, with the `k8s` extra.
  - Fixed: scaling a Deployment to zero made the change but left the plan `UNKNOWN`.
  - Documented: a `KubeApi` client must never resend a write. If it does, a change that
    was made can be reported as `DRIFTED`, or an undo that worked as a conflict. The
    official `kubernetes` client resends writes by default.

## 0.1.1

Makes the post-apply check (SPEC §8.5) harder to miss. The adapters now need
`sealedplan` 0.1.1 or later.

- `sealedplan`:
  - Fixed: if a changed resource could not be observed after a successful apply,
    `execute` raised and left the plan `APPLYING`, and `reconcile` left it `UNKNOWN`. The
    plan is now `APPLIED`. If the post-apply snapshot is incomplete, none is saved, so
    undo is refused unless the plan has its own compensation preconditions.
  - `Execution.unchecked` lists resources that could not be checked after apply.
  - `reconcile` now compares the result with the plan when a plan becomes `APPLIED`, and
    records what it finds.
  - `SqliteStore.post_apply_check` reads back the recorded `deviation` and `unchecked`,
    and `sealedplan show` prints them.
- `sealedplan-mcp`: results include `deviation` and `unchecked`, and the text warns about
  them. A repeated call for an applied plan reports them again.
- `sealedplan-langgraph` and `sealedplan-openai-agents`: results include `unchecked` as
  well as `deviation`. A repeated call for an applied plan reports both again.

## 0.1.0

First release. Pre-alpha, implementing the v0.1 draft of the contract.

- `sealedplan`: runtime, SQLite store, CLI approver and default policy. Actions for SQL
  rows, Kubernetes deployment scaling (bring your own client), JSON documents over HTTP,
  and Terraform. Signed approvals with the `signing` extra.
- `sealedplan-mcp`: serves actions as MCP tools, with an optional web approval page.
- `sealedplan-langgraph`: actions as LangGraph tools that pause for approval.
- `sealedplan-openai-agents`: actions as OpenAI Agents SDK tools that pause for approval.
