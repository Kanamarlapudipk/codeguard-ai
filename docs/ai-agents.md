# AI Agents

CodeGuard uses structured Pydantic finding models and a supervisor workflow.

## Agents

- Security: secrets, SQL injection, command execution and unsafe deserialization patterns
- Bug: bare exception handlers and null-comparison patterns
- Quality: line-level maintainability findings
- Performance: loop-call heuristics
- Test: changed-source test recommendation
- Documentation: complex signature documentation recommendations

Repository content is assembled as untrusted evidence and is never executed on the application host.

## Supervisor

The supervisor:

- runs agents with concurrency limits
- filters confidence
- deduplicates findings
- preserves stronger duplicates
- calculates a transparent quality score
- records partial agent failures

Mock and deterministic evaluations are clearly separate from live provider evaluations.
