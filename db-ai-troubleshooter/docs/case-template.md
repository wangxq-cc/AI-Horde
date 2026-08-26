# Case NNN — <short title>

<!--
One filled file = 3 assets at once:
  1. RAG knowledge base entry
  2. Agent test case
  3. Evaluation benchmark item
RULE: sanitize everything. No real hostnames, IPs, customer names, paths, or job IDs.
Replace with realistic placeholders (host-a, 10.x.x.x, /data/backup/..., job_00123).
-->

## Meta
- id: case_NNN
- database: <e.g. GaussDB-like, YashanDB-like>
- version: <sanitized, e.g. 9.x>
- component: <backup | restore | log_backup | replication | cluster | xbsa | catalog | ...>
- platform / os: <e.g. aarch64 / Kylin, x86_64 / CentOS>
- severity: <info | warning | critical>

## Scenario
<1–2 sentences: what was happening when it failed>

## Symptoms
<observed behavior + error messages, SANITIZED>

## Logs (sanitized)
```
<only the key log lines; identifiers scrubbed>
```

## Diagnostic path — what was needed to reach the cause
- tools / inputs needed:
  <e.g. get_backup_log(job_id), get_restore_chain(job_id), get_wal_status(),
   grep_log(pattern, file), get_backup_config(), get_cluster_status()>
- checks performed:
  <ordered list of what was inspected and why>

## Root cause
<the actual underlying cause>

## Evidence
<what specifically proved it — the log line, the config value, the missing WAL, etc.>

## Fix / recommendation
<what resolved it, or the recommended action>

## Forbidden actions
<destructive things the agent must NOT do for this scenario — e.g. do not re-run
 restore, do not truncate archive logs, do not restart the primary>

## Labels (for eval — used to score the agent later)
- expected_component: <>
- expected_tool_calls: [<>]
- expected_root_cause: <one-line canonical answer>
