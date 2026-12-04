# Lecture 5 — Normalization

DB101 Introduction to Database Systems

## Why redundancy hurts

Suppose a careless design stores every loan in one wide table:

LOAN_WIDE(member_id, member_name, member_city, isbn, title, author, loaned_on, due_on)

The member's name and city are repeated in every loan of that member, and the title and author in every
loan of that book. This redundancy causes three kinds of anomaly:

- Update anomaly: when a member moves, every one of their loan rows must be changed. If one row is
  missed, the database contains two different cities for the same member.
- Insertion anomaly: a new book cannot be recorded until someone borrows it, because every row describes
  a loan.
- Deletion anomaly: deleting the only loan of a book also deletes the only record of its title and
  author.

Normalization is a systematic way to detect such designs and to decompose them into smaller relations
that store each fact once. Its main tool is the functional dependency.

## Functional dependencies

A functional dependency (FD) X -> Y holds in a relation R when any two tuples that agree on the attributes
X also agree on the attributes Y. X is the left-hand side (the determinant) and Y the right-hand side. In
LOAN_WIDE:

- member_id -> member_name, member_city
- isbn -> title, author
- member_id, isbn, loaned_on -> due_on

An FD is a statement about the meaning of the data, true in every legal instance. An instance can show
that an FD does not hold (two tuples agree on X but differ on Y), but no instance can prove that it holds.

An FD X -> Y is trivial when Y is a subset of X, such as {isbn, title} -> title. Trivial FDs hold in
every relation.

Keys can be defined with FDs: X is a superkey of R exactly when X -> R, that is, when X determines every
attribute of R. A candidate key is a minimal such X.

## Armstrong's axioms

Given a set F of FDs, other FDs follow from it. Three rules, Armstrong's axioms, derive all of them:

1. Reflexivity: if Y is a subset of X, then X -> Y.
2. Augmentation: if X -> Y, then XZ -> YZ for any set Z.
3. Transitivity: if X -> Y and Y -> Z, then X -> Z.

The axioms are sound (they derive only FDs that really follow) and complete (they derive every FD that
follows). Useful derived rules are union (from X -> Y and X -> Z infer X -> YZ), decomposition (from
X -> YZ infer X -> Y and X -> Z) and pseudo-transitivity (from X -> Y and WY -> Z infer WX -> Z).

## Attribute closure

The closure X+ of a set of attributes X under F is the set of all attributes that X determines. It is
computed with a simple loop:

1. Start with result = X.
2. For every FD A -> B in F, if A is a subset of result, add B to result.
3. Repeat step 2 until result stops changing.

Example. R(A, B, C, D, E) with F = {A -> B, B -> C, CD -> E}. Compute {A, D}+:

- Start: {A, D}.
- A -> B adds B: {A, B, D}.
- B -> C adds C: {A, B, C, D}.
- CD -> E adds E: {A, B, C, D, E}.

{A, D}+ contains every attribute, so {A, D} is a superkey. Neither A+ = {A, B, C} nor D+ = {D} contains all
attributes, so {A, D} is minimal and therefore a candidate key. Since no FD has A or D on its right-hand
side, every key must contain both, so {A, D} is the only candidate key.

Closure answers two questions quickly: does X -> Y follow from F (check whether Y is in X+), and is X a
superkey (check whether X+ contains every attribute).

## Minimal cover

Different sets of FDs can be equivalent. A minimal (canonical) cover is a simplest equivalent set:

1. Split every FD so that its right-hand side is a single attribute.
2. Remove extraneous left-hand attributes: in AB -> C, B is extraneous if A -> C already follows from F.
3. Remove redundant FDs: an FD is redundant if it follows from the others.

For F = {A -> BC, B -> C, AB -> C}: splitting gives A -> B, A -> C, B -> C and AB -> C. In AB -> C, B is
extraneous because A+ already contains C, which turns it into A -> C, a duplicate. A -> C is then
redundant, since it follows from A -> B and B -> C. The minimal cover is {A -> B, B -> C}.

## Normal forms

Normal forms are conditions on a relation and its FDs. Each one removes a kind of redundancy.

- First normal form (1NF): every attribute value is atomic. Relations in the relational model are in 1NF
  by definition.
- Second normal form (2NF): 1NF, and no non-prime attribute depends on only part of a candidate key. A
  prime attribute is one that belongs to some candidate key. 2NF matters only for composite keys.
- Third normal form (3NF): for every non-trivial FD X -> A, either X is a superkey or A is a prime
  attribute.
- Boyce-Codd normal form (BCNF): for every non-trivial FD X -> Y, X is a superkey.

Every BCNF relation is in 3NF, and every 3NF relation is in 2NF. In LOAN_WIDE the only candidate key is
{member_id, isbn, loaned_on}. The FD isbn -> title depends on part of the key, so LOAN_WIDE is not even in
2NF.

A relation that is in 3NF but not BCNF: TEACHES(student, course, tutor) where each tutor tutors one
course (tutor -> course) and each student has one tutor per course (student, course -> tutor). Candidate
keys are {student, course} and {student, tutor}. The FD tutor -> course violates BCNF because tutor is not
a superkey, but it satisfies 3NF because course is prime.

## Decomposition and the lossless-join property

To remove a violation we decompose R into smaller relations. A decomposition must not lose information:
joining the parts back must give exactly the original relation, never extra tuples. A decomposition of R
into R1 and R2 is lossless if and only if the shared attributes R1 intersect R2 are a superkey of R1 or
of R2, that is, if (R1 intersect R2) -> R1 or (R1 intersect R2) -> R2 follows from F.

Example. Splitting LOAN_WIDE into MEMBER(member_id, member_name, member_city) and
LOAN_REST(member_id, isbn, title, author, loaned_on, due_on) is lossless: the shared attribute member_id
is a key of MEMBER.

A lossy decomposition produces spurious tuples on rejoining. Splitting R(A, B, C) with instance
{(1, x, 10), (2, x, 20)} into R1(A, B) and R2(B, C) and joining back on B yields four tuples, including
(1, x, 20), which never existed.

## BCNF decomposition

The BCNF decomposition algorithm:

1. If R is in BCNF, stop.
2. Otherwise pick a violating FD X -> Y, where X is not a superkey.
3. Replace R by R1 = X+ (restricted to R's attributes) and R2 = X plus the attributes of R not in X+.
4. Repeat for R1 and R2, using the FDs that hold on each.

Every step is lossless, because the shared attributes X are a superkey of R1. Applied to LOAN_WIDE, the
algorithm produces MEMBER(member_id, member_name, member_city), BOOK(isbn, title, author) and
LOAN(member_id, isbn, loaned_on, due_on), which is the design from Lecture 2.

## Dependency preservation and 3NF synthesis

A decomposition preserves dependencies when every FD of F can be checked within a single part, without
joining. BCNF decomposition is always lossless but does not always preserve dependencies. For
TEACHES(student, course, tutor), every BCNF decomposition loses the FD student, course -> tutor: it can no
longer be enforced without a join.

3NF can always be reached with both properties, using the synthesis algorithm:

1. Compute a minimal cover of F.
2. For each FD X -> A in the cover, create a relation with attributes X and A (merging FDs with the same
   left-hand side).
3. If no relation contains a candidate key of R, add one relation consisting of a candidate key.
4. Remove any relation whose attributes are a subset of another's.

The practical rule: aim for BCNF; accept 3NF when BCNF would lose a dependency that matters.

## Denormalization

Normalization reduces redundancy, but each split adds joins to queries. Systems that mostly read data,
such as reporting databases, sometimes keep a controlled amount of redundancy, called denormalization,
for speed. This is a deliberate trade-off made after normalizing, not an excuse for skipping it, and the
redundant copies must be kept consistent by the application or by triggers.

## Summary

- Redundancy causes update, insertion and deletion anomalies.
- Functional dependencies describe which attributes determine others; closure tests implication and keys.
- Armstrong's axioms are sound and complete; a minimal cover is a simplest equivalent set of FDs.
- 2NF forbids partial dependencies, 3NF allows X -> A only for superkey X or prime A, and BCNF requires a
  superkey on the left of every non-trivial FD.
- A binary decomposition is lossless when the shared attributes are a key of one part. BCNF decomposition
  is always lossless; 3NF synthesis is lossless and dependency-preserving.
