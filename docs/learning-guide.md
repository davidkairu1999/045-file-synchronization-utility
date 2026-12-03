# Learning guide

Documentation review, personal walkthrough and independently implemented change
remain pending. A published implementation does not establish personal mastery.

## Source-reading order

1. `models.py`: identify which facts are captured by an immutable plan.
2. `paths.py`: trace descriptor ownership and why path components are validated
   before following the directory hierarchy.
3. `planner.py`: follow the bounded inventory and four classifications.
4. `apply.py`: trace source revalidation, partial writes, independent temporary
   verification, exclusive publication and cleanup.
5. `cli.py`, then the unit, failure-injection and executable tests.

## New concepts

A filename identifies a namespace entry; an open descriptor identifies an opened
object. Those can diverge if another process renames or replaces an entry.
Directory-relative operations and inode checks make that distinction explicit.

A hash compares file contents using bounded memory. Equal sizes do not imply
equal contents. Metadata snapshots detect many changes, while digest checks
verify the actual bytes selected for copying. Neither mechanism authorizes
overwriting an existing destination.

An exclusive temporary file separates writing and validation from publication.
The final hard link fails if the destination already exists, preserving that
file. Removing the owned temporary link afterward leaves the published file.

Partial success is part of the API. If one copy fails after another succeeds,
the report must describe both outcomes. Rolling back by deleting earlier files
would introduce a different and riskier contract.

## Prediction exercises

- Predict classifications for missing, equal-sized different, identical and
  unsupported files before running a plan.
- Predict apply results when a source changes after planning or a destination
  appears immediately before publication.
- Explain why scanning all names into an unbounded list would defeat an entry
  limit checked only after sorting.
- Compare source `Report.txt` and destination `report.txt` on both case-sensitive
  and case-insensitive filesystems.
- Explain what remains on disk after a successful publication followed by a
  temporary cleanup failure.

## Debugging exercises

- Run the short-write test and follow the remaining memoryview after each write.
- Trace the test that corrupts temporary bytes without changing their length.
- Inject a transient fstat failure after temporary creation and verify cleanup
  recovers identity before removing anything.
- Explain why an always-failing identity check must retain, not blindly unlink,
  the temporary name.
- Trace a source that becomes a FIFO and identify the checks that prevent a
  blocking read of that special file.

## Interview questions

1. What does `O_NOFOLLOW` protect, and why must every parent component be checked?
2. Why can `resolve()` conceal a symlink that should have been rejected?
3. What does fsync of a file establish, and what does it not establish?
4. Why does exclusive linking preserve an existing destination?
5. Why is atime excluded from a source stability snapshot?
6. Why must both descriptors be closed even if the first close reports failure?
7. What assumptions remain despite descriptor-relative operations?

## Reserved independent challenge — unimplemented

Add an explicitly opted-in three-way baseline manifest. Permit updates only
when the destination still matches the previously synchronized baseline; keep
conflicting user changes intact. Design a validated versioned manifest, safe
publication, and failure tests. The current implementation intentionally has no
baseline file, update mode or overwrite path.
