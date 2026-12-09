# Shared query policy for local and connector execution

Select the lowest sufficient level; explicit deep research selects L3 and cannot be downgraded for cost. History requests select L4. This policy takes precedence over the older search/file caps: those are initial soft budgets, never grounds for declaring absence or omitting needed verification.

| Level | Entry and evidence | Initial character output budget / source files |
| --- | --- | --- |
| L1 exact | ID, owner, date, version, term: relevant status/index item first. Verify its source when ambiguous, conditional, pending or conflicting. Stop only with complete sufficient evidence. | 4000 / 1 |
| L2 standard | Relations, impact, current state: summary plus relevant source sections; cross-check key conclusions. | 12000 / 5 |
| L3 deep | Multiple topics/files, architecture or conflicts: trace each conclusion to original evidence; distinguish confirmed facts, explicitly requested analysis/inferences and unknowns. | 24000 / 10 |
| L4 history | Change log + current status, then Git versions if needed. Label effective/commit dates and whether superseded. | 16000 / 5 |

Budgets are configurable per call (kbquery.py --max-chars, --max-files locally; explicit session budget with a connector). They measure characters, not tokens. These are soft retrieval windows: any cut block, missing exception, omitted relevant hit or conflict requires targeted expansion, a larger window, or escalation. Do not mistake 'not shown' for 'not found'. Do not summarize away exact figures, dates, units, conditions or exceptions. There is no fixed maximum evidence size. If access or context limits prevent verification, state uncertainty instead of inventing completeness.

Local: kbquery.py --mode L1|L2|L3|L4 (--max-files and --max-chars widen the window, --all narrows to blocks holding every keyword) runs the search engine after its freshness check; default L2. Do not call kbfind.py ask directly: it skips the freshness check and the usage log. L1 returns summary matches first, not a judgement that evidence is sufficient. Escalate to L2 when necessary, then L3 for broader unresolved evidence. L4 ask locates current/log evidence; invoke history separately when needed. Use kbfind.py read ROOT PATH --start N --end N for complete lines or toc for headings; repeat/extend the range until the entire relevant section is checked. Long blocks in ask are locators only.

Connector: execute the same evidence requirements via backend-connector.md operations, no script execution. A model selects level and escalation; a script does not certify factual sufficiency. Cross-backend consistency means the same facts, qualifications, conflict handling and effective dates at the same revision, not identical search rankings.

Keep a lightweight in-conversation trace: selected level/backend, actual tool calls, distinct files read, escalations and reasons, missing/degraded capabilities. Count actual calls including config/history/failures, not keywords; script --diagnostic describes only that script invocation. Show trace only on request or diagnosis; normal on_request answers stay plain. Elapsed time only from a reliable clock; token use only from real host telemetry, otherwise unavailable. Do not write query logs into knowledge repositories. Cache config and evidence only while the repository/ref and relevant content are unchanged. On_request hides citations, never evidence verification or uncertainty.

Entity attribute questions and follow-ups must apply entity-retrieval.md at every level. L1's one-source window cannot justify a negative answer; missing attributes trigger family navigation and targeted expansion. L2 requires independent source checks for key relations; repeated copies are corroboration, not independent authority. L3 retains conflicts and inventories coverage gaps. L4 checks original dated versions and current evidence; unavailable history must remain explicit.
