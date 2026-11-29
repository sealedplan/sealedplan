# sealedplan (Python)

**Approve the change, not the tool call.** Reference runtime for the
[sealedplan contract](https://github.com/sealedplan/sealedplan/blob/main/spec/SPEC.md). An agent proposes a plan, a person approves that
plan's hash, and the runtime checks that nothing has drifted before it applies the
change. Plans can carry their own undo.

Status: pre-alpha. Expect breaking changes. Needs Python 3.11 or later.

```sh
pip install sealedplan
```

```python
import sqlite3
from sealedplan.models import Principal
from sealedplan.providers.sql import Table, UpdateRow
from sealedplan.runtime import Runtime
from sealedplan.store import SqliteStore

AGENT = Principal(id="crm-agent", issuer="https://idp.example.com", kind="agent")
RUNTIME = Principal(id="crm-runtime", issuer="https://idp.example.com", kind="service")

rt = Runtime(SqliteStore("plans.db"), RUNTIME)
rt.register(
    UpdateRow(
        lambda: sqlite3.connect("crm.db"),  # an existing database with a customers table
        "crm",
        {"customers": Table(key="id", version="version", columns=("tier",))},
    )
)

proposal = rt.propose(
    "sql.update_row",
    {"table": "customers", "key": 1, "values": {"tier": "gold"}},
    agent=AGENT,
    idempotency_key="request-1",
)
```

If policy asks for a person, they review and approve the plan in a terminal:

```sh
sealedplan --db plans.db list
sealedplan --db plans.db approve <hash prefix> --as bob --issuer https://idp.example.com
```

Then `rt.execute(proposal.plan.plan_hash)` applies it, or returns `DRIFTED` and writes
nothing. `rt.compensate(proposal.plan.plan_hash)` undoes it.

The package also has actions for Kubernetes, HTTP JSON APIs and Terraform. See the
[project README](https://github.com/sealedplan/sealedplan/blob/main/README.md) for those, the outcomes and the default policy, and
[examples](https://github.com/sealedplan/sealedplan/tree/main/examples) for code you can run. There are adapters for
[MCP](https://github.com/sealedplan/sealedplan/tree/main/adapters/mcp), [LangGraph](https://github.com/sealedplan/sealedplan/tree/main/adapters/langgraph) and the
[OpenAI Agents SDK](https://github.com/sealedplan/sealedplan/tree/main/adapters/openai-agents).

## Signed approvals

An approval that reaches the runtime through a party it does not trust (an MCP or A2A
client) must be signed by the approver (SPEC §5.3 rule 8). Install the extra:

```sh
pip install 'sealedplan[signing]'
```

```python
from sealedplan.signing import ApprovalVerifier, sign_approval

# The approver's side: sign with their private key.
signed = sign_approval(approval, private_key, kid="bob-2026")  # EdDSA by default, or ES256

# The runtime's side: public keys only, each bound to one approver.
rt = Runtime(store, identity, verify_signature=ApprovalVerifier({"bob-2026": (bob_public, BOB)}))
rt.submit_approval(signed, trusted_channel=False)
```

The signature is a detached JWS with an unencoded payload (RFC 7797) over the canonical
approval. Changing any field breaks it, and a valid signature by Bob's key on an approval
that names someone else is refused.
