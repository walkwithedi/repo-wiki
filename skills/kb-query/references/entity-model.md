# Unified identity, time and evidence contract

The library's names.entities_dir holds readable entity-ID pages and names.entity_records_dir
(default records) holds authoritative state.json. catalog.json and by-id/<ID>.json are
rebuildable views, not separate authorities. catalog entries bind each shard to SHA-256.
An authorized connector reads catalog and selected shards, never the full state by default.
Read source refs from the shard and verify original text/version for important conclusions.
A missing, stale, unknown-schema or partial index always falls back to original-file search.
Do not guess entity paths from names. Follow catalog paths or actual tree entries.

IDs are library-namespaced immutable UUIDs. Source-local candidate keys preserve retries.
Names, organizations, job titles and confidence percentages never merge identities.
A stable identifier must be verified against its source and conflicts checked before passing
verified_identifiers. Contextual identity definitions can explicitly authorize creation via
decision=create and identity_evidence. Uncertain names remain pending, including their
candidate facts/relations. A known alias requires verified_aliases, not spelling similarity.
Type and predicate vocabularies are extensible; no library name determines their semantics.

Facts/relations have stable content-derived IDs, validity intervals, exact source locators
and version-bound supports. Same fact aggregates independent supports. Different valid
intervals remain distinct. Source version changes withdraw only that version's support;
other active sources preserve confirmation. Unknown dates stay null. Document, ingestion,
observation and verification timestamps never substitute for effective dates. Historical
queries use half-open [valid_from, valid_to) intervals and label unknown-time evidence.
New observations never implicitly close old intervals. Explicitly extract a supported end
date when a role changes; retain both observations and source versions.

Raw material is evidence. Normalized facts are entity storage. Current status cards retain
business authority. Before integration compare relevant current card items; include any
card_assertions (candidate/entity_id, predicate, value, source_ref) in the extraction batch.
Contradictions create issues and CONFLICTED facts, never a silent card overwrite. Identity
anchors migrated from existing entity views are UNCONFIRMED as facts until original sources
are checked. Generated profiles are derived; do not edit their fact/relationship text.

kbentity.py commands:
- integrate ROOT --batch WORK/extractions.json --work WORK: validate source hashes and prepare.
- apply WORK/entity-plan.json: preflight all targets and sources, then checkpoint each atomic write.
- rollback WORK/entity-plan.json: restore only unchanged batch outputs; reject concurrent edits.
- reconcile ROOT --work WORK: withdraw changed/deleted source supports and queue reintegration.
- merge ROOT --old ID --target ID --evidence WORK/evidence.json --work WORK: explicit evidenced redirect.
- check ROOT: validate references, source versions and deterministic view equality; anonymous counts only.
- query ROOT --term ID_OR_NAME [--at YYYY-MM-DD]: authorized evidence output, not diagnostic logging.

Apply writes only after prior authorization/preview. Do not run direct entity apply concurrently
with package delivery. Interrupted apply resumes from the same private plan; immutable source
and target hashes are rechecked. Never use reset or force push to resolve a failed batch.
Work plans include private backups and stay outside Git with private permissions. Commit the
result as a separate generic migration/integration commit, never raw values in its message.

Queries are read-only. A host must mask high-sensitivity output per library policy and access
rules; full private storage does not authorize unrestricted output. Raw diagnostic logs must
not contain names, contact values or source excerpts. Repository ACLs cannot enforce field ACLs.
No cross-library identity mapping is inferred, even when names or contact values match.
