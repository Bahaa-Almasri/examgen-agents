# Lecture 7 — Crash Recovery and the Write-Ahead Log

DB101 Introduction to Database Systems

## Why recovery is needed

A transaction is durable once it commits: its changes must survive a crash of the database server, even if
the changed pages were still in the buffer pool and had not been written to disk. A transaction that had not
committed when the crash happened must leave no trace. Recovery is the part of the system that restores this
promise after a restart, using a log of every change.

## The write-ahead log

The log is an append-only file of records. Each update record names the transaction, the page, the old value
(the before image) and the new value (the after image). Two rules make the log useful:

- Write-ahead rule: the log record of a change reaches disk before the changed page does. If a page is on
  disk, the information needed to undo it is on disk too.
- Commit rule: all log records of a transaction, including its COMMIT record, reach disk before the commit is
  reported to the application. A committed transaction can always be redone from the log.

Forcing the log at commit is cheap because the log is written sequentially; forcing every changed page would
mean many random writes.

## Steal and no-force

A buffer manager with a steal policy may write a page changed by an uncommitted transaction to disk, to free
a frame. With a no-force policy, pages changed by a committed transaction need not be written at commit.
Steal requires undo during recovery; no-force requires redo. Most systems use steal and no-force because they
give the buffer manager the most freedom, and pay for it with a recovery algorithm that does both.

## Checkpoints

Without checkpoints, recovery would have to read the log from the very beginning. A checkpoint record notes
which transactions are active and which pages are dirty at that moment. After a crash, recovery starts from
the last checkpoint instead of the start of the log.

## Recovery after a crash

Recovery runs in three passes:

1. Analysis: scan forward from the last checkpoint to find the transactions that were active at the crash
   (the losers) and the pages that may be dirty.
2. Redo: scan forward and reapply every logged change whose page on disk is older than the log record,
   including changes of losers. This repeats history and brings the database to its state at the crash.
3. Undo: scan backward and roll back every change of the loser transactions, writing compensation records
   so that an undo is never undone twice if the system crashes again during recovery.

## Example

The log holds: T1 update A, T2 update B, checkpoint (active T1, T2), T1 commit, T2 update C, crash. T1
committed, so its update of A is redone. T2 never committed, so its updates of B and C are redone during the
redo pass and then undone during the undo pass. After recovery, A holds T1's value and B and C hold their
values from before T2.
