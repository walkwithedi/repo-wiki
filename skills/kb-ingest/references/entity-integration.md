# Automatic entity intake and consolidation

Read entity-model.md. This protocol applies to fast intake, full intake and consolidation.

## Scope: identities from mail sources only

Identity extraction (new people, candidates, identity decisions) runs only on mail sources: an .eml or .msg original in the metadata, or a
sender row (发件人 / From) near the top (kbwork.is_email_source). Their names come with
addresses that can be checked in the source text. Minutes, lists, plans, reports and other
files are filed and searched as usual but get no person extraction and no source task:
intake does not register one, kbentity pending does not select one (it reports
non_email_groups), and integrate refuses candidates and identity decisions for them. The one
exception is "Person fill-in" below: user-confirmed facts and relations for people whose
identity is already confirmed.
`kbentity.py retire-non-email ROOT --work WORK` prepares a plan that drops what earlier versions left
open for them: source-review tasks, and the bare name mentions a historical migration noted, also those
of files that are gone (`--kind tasks` or `--kind mentions` drops one kind only). Other candidates,
entities, facts and relations stay. It prints the numbers; apply it like any plan, after the user agreed
to them, and commit it on its own.

Within mail sources every clearly distinguishable natural person warrants a lightweight identity; the older
"worth its own page" condition does not apply to people. Bare names remain candidates.
Do not join homonyms or register passing ambiguous names as confirmed identities.

package.py preview --in-place automatically records each new/changed topic version and, for
mail sources, its front-matter person mentions and a semantic-integration task. Original Markdown is preserved.
An extraction failure must leave the original output and retry task intact; never drop source
material to make entity processing pass. Existing raw-file intake works without a new index.

During full intake or consolidation, read each source and identify all distinguishable people,
context/identifiers, temporal attributes and typed relations. Include all source-recorded
personal attributes under the original access boundary; classify sensitive fields. Do not
copy unrelated meeting/mail bodies into profiles. Use source offsets or exact headings.

Write WORK/entity-extractions.json beside OUT (OUT's parent). It is a list of source batches:
source_id (overridden to the stable library source ID), version (SHA-256 of the actual topic
bytes), path, document_at, ingested_at, observed_at, candidates, facts, relations, card_assertions.
Candidate: key (stable source-local position), name, type, verified_identifiers if proven,
verified_aliases if proven, optional decision=create or confirmed entity ID, identity_evidence.
Fact: candidate or entity_id, predicate, value, valid_from/to (null when unknown), locator,
single_valued when the schema specifies, verified_at, sensitivity if applicable.
Relation: candidate/subject_id, predicate, object_candidate/object_id, validity and locator.
Preserve supporting source text in the raw file; never invent a timestamp or identity match.

The preview hook integrates batches idempotently, refreshes normalized relations and profiles,
checks card conflicts and includes record JSON with the same delivery. A batch it cannot use (made for
another version of the file, malformed, people from a file that is no mail) is refused, its source and
task kept: the preview says how many, the log why. Make those batches again and rerun the preview before
delivering. Unresolved candidates
retain proposed facts for review. Integration tasks are removed only when their source batch
has been processed; issues and unresolved candidates remain. After successful push, run
kbentity.py check ROOT and record anonymous counts. kbfind updates the disposable index lazily
on the next query, using source versions and filesystem change metadata.

Scheduled retries use identical source versions and candidate keys; timestamps do not create
new supports. For correction/deletion, run reconcile, then re-extract affected versions. Do not
remove facts still supported elsewhere. A failed consistency check blocks declaring completion.

Historical migration: entity_migrate.py ROOT --work PRIVATE_WORK --inventory or --dry-run
scans eligible root material and existing entity pages. Reports distinguish identity anchors,
mentions, same-name groups and body-only semantic coverage. --offset N --limit N selects a
bounded anchor batch (retire-non-email then drops the mentions it notes for files that are no mail). It prepares but never applies by default. Review private candidates,
apply the plan, validate, commit/push a separate batch, and persist the private checkpoint.
Resume by next_offset; retry the same offset safely. Rollback uses hash guards. Do not present
structural counts as exhaustive people extraction; body-only identities remain a stated queue.

## Person fill-in (non-mail facts, user-confirmed)

When the user asks to fill in a person ("fill in person", 「补全人物信息」「完善人物卡」, optionally with
names; without names, the people kb-query answered only partly in this conversation), or accepts
the offer kb-query makes after a partial answer about a person:

1. Resolve each name with kbentity.py query ROOT --term NAME. Only an entity whose identity is
   confirmed qualifies; a missing, ambiguous or homonymous name is reported and skipped (its
   identity comes from mail intake, never from this mode).
2. Search the library for the name and its aliases (kbfind.py ask, every source kind). Read the
   blocks that state the person's role or post, team or department, reporting line, or
   responsibilities and the work they own. Skip passing mentions.
3. Draft facts (predicate, value, valid_from/valid_to when the source dates them, else null,
   locator) and relations to other confirmed entities. Reuse the predicates the entity records
   already use for the same kind of attribute (kbentity query shows them); add a new predicate
   only when none fits. One batch per source file, with its path and version (SHA-256 of the
   file bytes).
4. Show the list to the user, grouped by person: each item with its value, validity and source
   file and line. Write only the items the user confirms in this conversation; a library's
   standing "adopt all" authorization for consolidation does not cover this mode. Drop the rest.
5. Write the confirmed items to WORK/person-fill.json as batches with "user_confirmed": true and no
   candidates or pending_decisions; run kbentity.py integrate ROOT --batch WORK/person-fill.json
   --work WORK, then apply WORK/entity-plan.json, kbentity.py check ROOT, and commit and push the
   changed entity files as one delivery (kbgit.py commit, title "补全人物信息：N 人 M 条" in a
   Chinese library). integrate refuses a non-mail batch without user_confirmed, with candidates,
   or naming an entity that is not confirmed.
6. Record a task usage event with task_type person_fill (SKILL.md "Usage log").

Facts from a source that later changes or disappears are withdrawn by reconcile like any other
support. A fact that contradicts the status card becomes an issue as above, never a card change.

## Pending-only maintenance and completion

Mail extraction is scripted. For the mails of a delivery run it when their files are in OUT and before
package.py: `entity_email.py ROOT --delivery OUT --out WORK/entity-extractions.json`. It extracts each in
the version that is delivered; a batch made from the library's copy of a mail whose conclusions this round
added would be refused. For mails that wait in the library run
`kbentity.py pending ROOT --limit N --out PRIVATE_WORK/pending.json` first and pass
`--pending PRIVATE_WORK/pending.json`, alone or together with --delivery.
It pairs "name <address>" on one line (the address is the verified identifier), drops shared
mailboxes and pairs whose address does not match a known surname, turns labelled contacts and
signature lines into name-only candidates, and skips sources whose header pairs contradict the
rest of the library (shifted recipient lists); skipped sources keep their task. Deliver with
package.py preview/deliver (the extraction file sits beside OUT). Before delivery check the
preview counts: a burst of name-identifier-conflict or ambiguous means a bad source, so stop
and inspect it. same-name-new-identifier is a homonym and stays pending by design.

When the ordinary consolidation queue is empty, continue with pending entity work:
run kbentity.py pending ROOT --limit 10. It returns bounded source paths/versions and
counts, without dumping personal candidate values. Read only selected originals,
resolve identity and extract facts/relations as above, and prepare the same delivery.
Run reconcile before maintenance when files may have been changed or deleted.

Set semantic_complete=true in a source extraction batch only after the full source
has been semantically reviewed. Partial extraction keeps its source task; confirmed
facts may still be delivered idempotently. Clear a source task only for the matching
completed version. Uncertain identity candidates remain independently pending.
Historical body-review tasks can be registered with the reviewed migration helper;
structural scanning is never labelled semantic completion. A scheduled run keeps its
existing authorization, per-run bounds and reporting; no new scheduler is installed.

Use pending ROOT --limit 10 --out PRIVATE_WORK/pending.json when the host needs the
actual candidate keys and values: stdout stays anonymous; the private work file is
read as authorized intake material. Resolve supplied pending keys with pending_decisions
(status=resolved plus candidate/entity_id, or status=not-person), always with source
evidence. No name-only clearing or merging. Completed resolutions are retained and
not re-created by a migration retry. For a long source, persist review_progress in
its extraction batch and resume only at the same version; never treat it as complete
until all required sections have been reviewed.

Recovery plans are immutable backups; each has a small .checkpoint.json companion
bound to its content hash. Progress writes do not copy the entire private backup on
every file. Keep both files for resume/rollback.
