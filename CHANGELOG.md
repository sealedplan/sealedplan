# Changelog

Covers the four Python packages: `sealedplan`, `sealedplan-mcp`, `sealedplan-langgraph`
and `sealedplan-openai-agents`. Package versions are separate from the contract version
in [`spec/SPEC.md`](spec/SPEC.md). Before 1.0, a minor release may break compatibility.

## 0.1.0

First release. Pre-alpha, implementing the v0.1 draft of the contract.

- `sealedplan`: runtime, SQLite store, CLI approver and default policy. Actions for SQL
  rows, Kubernetes deployment scaling (bring your own client), JSON documents over HTTP,
  and Terraform. Signed approvals with the `signing` extra.
- `sealedplan-mcp`: serves actions as MCP tools, with an optional web approval page.
- `sealedplan-langgraph`: actions as LangGraph tools that pause for approval.
- `sealedplan-openai-agents`: actions as OpenAI Agents SDK tools that pause for approval.
