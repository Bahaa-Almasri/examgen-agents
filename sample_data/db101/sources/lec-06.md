# Lecture 6 — Transactions and Concurrency Control

DB101 Introduction to Database Systems

## Transactions

A transaction is a sequence of reads and writes that the DBMS treats as one logical unit of work.
Transferring a renewal fee from a member's prepaid balance to the library's account reads two balances
and writes two balances. Either both writes must happen or neither, and no other program may see the
money halfway.

In SQL a transaction starts implicitly with the first statement (or explicitly with START TRANSACTION)
and ends with COMMIT, which makes its changes permanent, or ROLLBACK, which undoes them all.

```
START TRANSACTION;
UPDATE account SET balance = balance - 5 WHERE owner = 'member:1042';
UPDATE account SET balance = balance + 5 WHERE owner = 'library';
COMMIT;
```

## The ACID properties

A DBMS guarantees four properties for every transaction:

- Atomicity: all of the transaction's changes happen, or none do. A failure in the middle leaves no
  partial effects.
- Consistency: a transaction that starts in a state satisfying all integrity constraints ends in such a
  state. The DBMS enforces declared constraints; the application is responsible for the transaction's
  logic being correct.
- Isolation: concurrent transactions do not see each other's intermediate states. The result is as if
  they had run one after another.
- Durability: once COMMIT returns, the changes survive crashes, including power failures.

The recovery manager provides atomicity and durability. The concurrency-control manager provides
isolation.

## Schedules

A schedule is an interleaving of the operations of several transactions that keeps the order of
operations within each transaction. We write R1(A) for "transaction T1 reads item A", W1(A) for a write,
and C1 for commit.

A serial schedule runs the transactions one after another with no interleaving. Serial schedules are
always correct, assuming each transaction is correct on its own, but they waste the time a transaction
spends waiting for disk or network. A schedule is serializable if its effect equals the effect of some
serial schedule of the same transactions. The aim of concurrency control is to allow only serializable
schedules while still running transactions in parallel.

## Concurrency anomalies

Without control, interleaving causes well-known anomalies:

- Lost update: T1 and T2 both read a balance of 100, T1 writes 95, then T2 writes 110. T1's change is
  lost.
- Dirty read: T2 reads a value written by T1 before T1 commits; T1 then aborts, so T2 has used a value
  that never officially existed.
- Unrepeatable read: T1 reads a value twice and gets different results because T2 changed and committed
  it in between.
- Phantom: T1 runs the same query twice and the second run returns extra rows that T2 inserted and
  committed in between.

## Conflict serializability

Two operations conflict when they belong to different transactions, access the same item, and at least
one of them is a write. The three kinds of conflict are read-write, write-read and write-write. Two reads
never conflict.

Swapping two adjacent non-conflicting operations does not change a schedule's effect. Two schedules are
conflict equivalent if one can be turned into the other by such swaps; equivalently, they order every
pair of conflicting operations the same way. A schedule is conflict serializable if it is conflict
equivalent to a serial schedule.

The precedence graph tests this property:

1. Draw one node per committed transaction.
2. For every pair of conflicting operations where an operation of Ti comes before an operation of Tj,
   draw an edge Ti -> Tj.
3. The schedule is conflict serializable if and only if the graph has no cycle. A topological order of
   the graph gives an equivalent serial order.

Example. S = R1(A), W2(A), R2(B), W1(B). R1(A) before W2(A) gives T1 -> T2; R2(B) before W1(B) gives
T2 -> T1. The graph has a cycle, so S is not conflict serializable.

Example. S = R1(A), W1(A), R2(A), R1(B), W2(A), W1(B). All conflicts on A order T1 before T2, and only T1
touches B, so the only edge is T1 -> T2. S is conflict serializable and equivalent to T1 followed by T2.

## Recoverable and cascadeless schedules

Serializability alone is not enough when transactions can abort.

- A schedule is recoverable if a transaction commits only after every transaction whose writes it read
  has committed. Otherwise a committed transaction might depend on a value that is later rolled back,
  and durability would force us to keep a wrong result.
- A schedule avoids cascading aborts (is cascadeless) if transactions read only values written by
  committed transactions. Otherwise one abort can force a chain of others.
- A schedule is strict if no transaction reads or overwrites an item until the last transaction that
  wrote it has committed or aborted. Strict schedules make undo simple: restoring the old value is
  always correct.

Every strict schedule is cascadeless, and every cascadeless schedule is recoverable.

## Locking

Most systems enforce isolation with locks. A transaction must hold a shared lock (S) on an item to read it
and an exclusive lock (X) to write it. Many transactions may hold S locks on the same item, but an X lock
excludes all other locks. A transaction that requests an incompatible lock waits.

Locks alone do not guarantee serializability; the order in which they are taken and released matters.
Two-phase locking (2PL) adds one rule: a transaction may not acquire any lock after it has released one.
Each transaction therefore has a growing phase, in which it only acquires locks, followed by a shrinking
phase, in which it only releases them. Every schedule allowed by 2PL is conflict serializable.

Basic 2PL still allows cascading aborts, because a transaction may release an X lock before it commits.
Strict 2PL holds all exclusive locks until commit or abort, and produces strict schedules. Rigorous 2PL
holds every lock, shared and exclusive, until the end. Most commercial systems use strict or rigorous 2PL.

## Deadlocks

Locking can cause a deadlock: T1 holds a lock on A and waits for B, while T2 holds B and waits for A. Neither
can proceed. Systems handle deadlocks in two ways.

Detection: the DBMS maintains a waits-for graph with an edge Ti -> Tj when Ti waits for a lock held by Tj.
A cycle means a deadlock, and the system aborts one transaction in the cycle, the victim, usually the one
that has done the least work.

Prevention with timestamps: each transaction receives a timestamp when it starts, and an older
transaction has a smaller timestamp. When Ti requests a lock held by Tj:

- Wait-die: if Ti is older, Ti waits; if Ti is younger, Ti dies (aborts) and restarts later with its
  original timestamp.
- Wound-wait: if Ti is older, Ti wounds Tj (Tj aborts); if Ti is younger, Ti waits.

In both schemes the older transaction always has priority, so a restarted transaction eventually becomes
the oldest and cannot starve. A simpler alternative is a timeout: a transaction that waits too long is
aborted, which is easy to implement but can abort transactions that were not deadlocked.

## Isolation levels in SQL

Full serializability can be expensive, so SQL lets each transaction choose a weaker isolation level:

| Level | Dirty read | Unrepeatable read | Phantom |
|---|---|---|---|
| READ UNCOMMITTED | possible | possible | possible |
| READ COMMITTED | prevented | possible | possible |
| REPEATABLE READ | prevented | prevented | possible |
| SERIALIZABLE | prevented | prevented | prevented |

A transaction sets its level with SET TRANSACTION ISOLATION LEVEL. READ COMMITTED is the default in many
systems. Lost updates can still occur at the weaker levels when an application reads a value, computes a
new one, and writes it back; writing balance = balance - 5 in a single UPDATE avoids that pattern.

Many systems implement isolation with multiversion concurrency control (MVCC): readers see a snapshot of
committed data and never block writers. Snapshot isolation prevents dirty reads, unrepeatable reads and
phantoms, but it is not fully serializable: it allows an anomaly called write skew, where two transactions
read overlapping data and update different items.

## Recovery and the write-ahead log

To guarantee atomicity and durability, the DBMS records every change in a log before changing the data
on disk. Each log record holds the transaction, the item, the old value (for undo) and the new value (for
redo). The write-ahead logging (WAL) rule has two parts:

1. A log record must reach stable storage before the data page it describes is written to disk.
2. All log records of a transaction must reach stable storage before its COMMIT is reported.

After a crash, recovery redoes the changes of committed transactions that may not have reached the data
pages and undoes the changes of transactions that had not committed. Checkpoints, written periodically,
limit how much of the log must be read during recovery.

## Summary

- A transaction is a unit of work with the ACID properties.
- A schedule is conflict serializable exactly when its precedence graph is acyclic.
- Recoverable, cascadeless and strict schedules handle aborts safely; strict implies cascadeless implies
  recoverable.
- 2PL guarantees conflict serializability; strict 2PL also prevents cascading aborts.
- Deadlocks are detected with waits-for graphs or prevented with wait-die and wound-wait.
- SQL isolation levels trade anomalies for concurrency, and write-ahead logging makes commits durable.
