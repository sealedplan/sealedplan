# Security

sealedplan is pre-alpha. Only the latest release of each package gets security fixes.

## Reporting a vulnerability

Please don't open a public issue. Use
[private vulnerability reporting](https://github.com/sealedplan/sealedplan/security/advisories/new)
on GitHub. Include the package and version, what an attacker could do, and steps to
reproduce it.

Examples of what to report: applying a plan without the approval its policy requires,
an approval that counts for a different plan or approver, a change written after its
precondition failed, or an action reaching outside its allowlist.

The contract's security considerations and known limits are in
[`spec/SPEC.md` §11](spec/SPEC.md#11-security-considerations).
