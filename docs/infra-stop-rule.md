# Which infrastructure changes wait for a person

The CEO's rule, given on 2026-12-11:

> "Anything we can roll back, it shouldn't wait."

So an infrastructure deploy goes ahead on its own when every change in it can
be undone, and stops for the CEO when one cannot.

## The rule in plain English

- **Goes ahead unattended:** adding a resource, or changing one in place. That
  includes permissions — a new or changed role or policy goes ahead.
- **Stops for the CEO:** removing a resource, or replacing one. A replacement
  is a change the cloud cannot make in place, so it deletes the old resource
  and builds a new one — which is a removal too. A change the cloud says
  *might* need a replacement ("Conditional") stops as well.
- **Except a new task definition, which goes ahead.** Every release that
  changes the app gives each of its ECS services a new task definition, and
  the cloud reports that as a replacement. A task definition holds no data,
  and rolling back is deploying the old one again, so replacing one goes
  ahead on its own, and the deploy's proceed line names each one that went
  ahead. That is the CEO's decision
  of 2026-12-15. Removing a task definition still stops.
- **And CDK's own metadata record, which goes ahead too.** CDK keeps one
  record per stack (`AWS::CDK::Metadata`) of which kinds of resource the
  stack uses. It holds no data, nothing reads it at run time, and it changes
  whenever a stack gains a new kind of resource, so the cloud may report a
  replacement of it on an ordinary release. Replacing it goes ahead on its
  own, and the proceed line names it as routine, as it does a task
  definition. That is the CEO's decision of 2026-12-17 (DRE-11244), after
  a DeltaSolv release waited on it alone (DRE-11243). Removing CDK's
  metadata record still stops, and so does anything else removed or replaced
  beside it — the stop then names only that other resource.
- **Nothing that holds data can be on this list:** a rule that names a type
  both here and among the types that hold data is refused when it is read.
- **When it stops, the stop names every resource that stopped it** — which
  stack, which resource, what kind, and whether it would be removed or
  replaced.
- **It carries a recommendation.** "Hold" when anything that stopped it holds
  data — a database, a table, a storage bucket, a user directory, a queue, a
  file system, a log group, a secret, an encryption key, a stored parameter,
  a disk, a cache, a search domain or a data warehouse — and "deploy"
  otherwise.

## Nested stacks

A deploy can be built from a parent stack that contains smaller stacks inside
it. A removal inside one of those inner stacks does not show as a removal in
the parent: the parent only says that the inner stack changed. Read alone,
that looks safe, and it is not.

So every inner stack's own list of changes is read by the same rule:

- **A removal or replacement inside an inner stack stops the deploy**, naming
  the inner stack and the resource. The task definition and CDK's metadata
  record are the same exceptions there as anywhere: a replaced one inside an
  inner stack goes ahead, and a removed one still stops.
- **An inner stack whose list of changes was not read stops the deploy too**,
  with the reason `nested change set not read`. The deploy tooling owes every
  inner stack's list; when it does not hand one over, the deploy stops rather
  than goes ahead. A list handed over empty, or one the cloud has not finished
  working out, has not been read, so it counts as not handed over. So does an
  inner list that names a different parent list than the one pointing at it.

## It fails closed

Anything the rule cannot read is a stop, never a go-ahead, and the reason is
named. Each of these carries the recommendation "hold", because nobody has
seen what is inside it:

- no change lists at all, or a file that cannot be read;
- a list the cloud has not finished working out — it answers before it is
  done, with no changes in it yet — so a list whose `Status` is not
  `CREATE_COMPLETE`, or whose `ExecutionStatus` is not `AVAILABLE`, or that
  carries neither, stops as `change set not ready`, and nothing in it is
  counted;
- any one list that holds no change at all (`no changes read`), even beside
  lists that do — the cloud never makes a finished list with nothing in it,
  so an empty one is a read problem, not a safe no-op;
- a list with pages left unread (`NextToken`);
- two different lists under the same ChangeSetId — the same list handed in
  twice is read once (one with no ChangeSetId is matched by its contents),
  but two different ones cannot both be that list;
- a kind of change it does not know, or a replacement answer it does not
  know;
- an inner stack's list that is missing, including a change that points back
  at the list it sits in.

## Where the rule lives

`config/infra-stop-rule.json` in bureau-pipeline is the rule's only copy. Its
four lists say which kinds of change stop (`stop_actions`), which replacement
answers stop (`stop_replacements`), which resource types hold data
(`holds_data`), and which resource types are replaced routinely and go ahead
(`routine_replacements`, holding only `AWS::ECS::TaskDefinition` and
`AWS::CDK::Metadata`). `scripts/infra_stop_rule.py` is the one reader of it, and
writes no stop condition of its own. No product repository carries a copy: the
deploy workflow reads this file from the pipeline's own checkout. Changing the
rule is a one-line edit to that file, reviewed like any other change.

## For the tooling

    python3 scripts/infra_stop_rule.py classify <file-or-directory>...

It reads change sets in the shape `aws cloudformation describe-change-set`
prints — a directory is read for every `*.json` file in it — and prints one
line, exiting 0 to go ahead and 3 to stop:

    infra-change: proceed — 4 changes (2 added, 2 modified)
    infra-change: stop — 1 would delete: portico-app/SessionsTable (AWS::DynamoDB::Table, replaced)

From Python, `classify(change_sets)` returns the verdict with every change it
read and every stop, `fingerprint(stops)` a stable hash of the stopping
resources (the same in any order, across commits, and with a stop repeated),
and `recommend(stops)`
"hold" or "deploy".
