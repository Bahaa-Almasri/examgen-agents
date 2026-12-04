# Lecture 2 — The Relational Model and Keys

DB101 Introduction to Database Systems

## Relations, tuples and attributes

The relational model stores all data in relations. A relation is a set of tuples that share the same
attributes. In everyday language we call a relation a table, a tuple a row and an attribute a column, and
these notes use both vocabularies.

A relation schema names the relation and lists its attributes with their domains, for example
MEMBER(member_id: integer, name: string, email: string, joined_on: date). A relation instance is the set
of tuples stored at one moment. The schema changes rarely; the instance changes with every insert, update
and delete.

Because a relation is a set, it has three properties that tables in a spreadsheet do not have:

- No two tuples are identical.
- The order of the tuples carries no meaning.
- The order of the attributes carries no meaning, because attributes are referred to by name.

Each value in a tuple must be atomic: a single value from the attribute's domain, not a list or a nested
table. A member with two phone numbers therefore needs either two attributes or, better, a separate
relation MEMBER_PHONE(member_id, phone).

The number of attributes is the relation's degree (or arity); the number of tuples is its cardinality.

## Superkeys, candidate keys and primary keys

A superkey is a set of attributes whose values are different in every tuple of every legal instance. The
set of all attributes is always a superkey, because tuples are distinct. A candidate key is a minimal
superkey: removing any attribute from it destroys uniqueness. A relation may have several candidate keys.
For MEMBER both {member_id} and {email} are candidate keys if the library requires unique email
addresses.

The designer chooses one candidate key as the primary key. The others are called alternate keys and are
usually declared UNIQUE. A primary key should be stable, short and never missing.

Whether a set of attributes is a key is decided by the meaning of the data, not by the current instance.
Ten tuples that happen to have different names do not make name a key.

A key with more than one attribute is a composite key. In LOAN(member_id, isbn, copy_no, loaned_on,
due_on), no single attribute is unique: a member borrows many copies, and a copy is borrowed many times.
If a copy can be lent only once per day, the candidate key is {isbn, copy_no, loaned_on}.

## Foreign keys and referential integrity

A foreign key is a set of attributes in one relation whose values must appear as a key in another
relation (or in the same one). In LOAN, member_id is a foreign key referencing MEMBER(member_id): every
loan must belong to an existing member. The relation that holds the foreign key is the referencing
(child) relation; the one it points to is the referenced (parent) relation.

Referential integrity is the rule that a foreign key value is either NULL (if allowed) or equal to a key
value that really exists in the parent. Operations that could break it are inserting or updating a child
row with an unknown parent value, and deleting or updating a parent row that still has children.

For the second case SQL offers referential actions, declared on the foreign key:

- NO ACTION or RESTRICT: reject the parent delete or update while children exist (the default).
- CASCADE: delete or update the matching child rows as well.
- SET NULL: set the child's foreign key to NULL.
- SET DEFAULT: set the child's foreign key to its default value.

CASCADE suits rows that cannot exist without their parent, such as the copies of a withdrawn title.
RESTRICT suits records that must be kept, such as loans that are needed for accounting.

## Integrity constraints

An integrity constraint is a condition that every legal instance must satisfy. The DBMS checks it on
every change and rejects a change that would violate it. The main kinds are:

1. Domain constraints: every value belongs to its attribute's domain, for example a date is a valid date.
2. Key constraints: no two tuples agree on a candidate key.
3. Entity integrity: no attribute of the primary key may be NULL, because the key is how a tuple is
   identified.
4. Referential integrity: foreign keys refer to existing tuples.
5. General constraints: CHECK conditions such as due_on > loaned_on, or rules that involve several
   relations, which may need assertions or triggers.

Constraints move rules out of application code and into the database, where every program that touches
the data must obey them.

## Mapping an ER design to relations

Lecture 1 produced an ER design for the Riverside Community Library. The mapping to relations follows
fixed rules.

1. Strong entity set: one relation with all simple attributes; the entity's key becomes the primary key.
   Composite attributes are flattened into their parts, and derived attributes are usually dropped.
2. Weak entity set: one relation containing its own attributes plus the owner's key. The primary key is
   the owner's key plus the partial key, and the owner's key is also a foreign key with ON DELETE CASCADE.
   COPY becomes COPY(isbn, copy_no, condition), primary key (isbn, copy_no).
3. One-to-many relationship: put the key of the "one" side as a foreign key in the relation of the "many"
   side, together with any relationship attributes. No new relation is needed.
4. One-to-one relationship: put a foreign key on either side, preferably the side with total
   participation, and declare it UNIQUE.
5. Many-to-many relationship: create a new relation whose attributes are the keys of both participants
   (each a foreign key) plus the relationship's own attributes. Its primary key is usually the
   combination of the participants' keys. LOAN is mapped this way.
6. Multivalued attribute: a new relation holding the owner's key and the value, for example
   MEMBER_PHONE(member_id, phone) with primary key (member_id, phone).
7. Relationship of degree three or more: a new relation with the keys of all participants.

ISA hierarchies have three common mappings. One relation per class, where each subclass relation holds
the superclass key and its own attributes, works for any combination of constraints. One relation per
subclass only, each repeating the inherited attributes, works well only when the specialization is total
and disjoint. A single relation with all attributes and a type column is simple but leaves many NULLs.

## Relational algebra: the core operators

Relational algebra is a small set of operators that take relations as input and produce a relation as
output. Because the output is again a relation, operators can be combined into expressions. SQL queries
are translated into algebra inside the DBMS before they are optimized.

- Selection (sigma) keeps the tuples that satisfy a condition: sigma city = 'Riverside' (MEMBER).
- Projection (pi) keeps chosen attributes and removes duplicate tuples: pi name, email (MEMBER).
- Union, intersection and difference combine two relations with the same attributes
  (union-compatible relations).
- Cartesian product pairs every tuple of one relation with every tuple of another.
- Rename (rho) gives a relation or attribute a new name, needed when a relation is used twice.

## Joins in the algebra

A join combines a product with a selection. The theta join R join_c S keeps the pairs that satisfy
condition c. An equijoin is a theta join whose condition uses only equality. The natural join matches all
attributes with the same name, keeps one copy of each, and drops the others.

MEMBER natural join LOAN pairs each member with each of their loans. A member with no loans does not
appear in the result, which is a frequent surprise; Lecture 4 shows how outer joins keep such tuples.

A useful query pattern: "names of members who borrowed a copy of the book with ISBN 978-0-00-000001-1".

1. Select the loans of that book: sigma isbn = '978-0-00-000001-1' (LOAN).
2. Join with MEMBER on member_id.
3. Project the name attribute.

Division answers "for all" questions such as "members who have borrowed every book by a given author". It
is rarely written directly, but it shows that the algebra can express universal conditions.

## Why the model matters

The relational model separates what data means from how it is stored. Programs ask for data by values,
never by position or pointer, so the storage layout can change without breaking them. This property,
called physical data independence, is the main reason the relational model replaced earlier designs.
Keys and constraints give the data its meaning, and the algebra gives queries a precise meaning.

## Summary

- A relation is a set of atomic-valued tuples over named attributes.
- Superkeys guarantee uniqueness; candidate keys are minimal superkeys; one is chosen as the primary key.
- Foreign keys link relations and are protected by referential integrity and referential actions.
- ER designs map to relations with fixed rules: many-to-many relationships and multivalued attributes
  become relations of their own.
- Relational algebra (selection, projection, set operators, product, rename and joins) defines what a
  query means.
