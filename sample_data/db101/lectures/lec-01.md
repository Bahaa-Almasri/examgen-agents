# Lecture 1 — Entity-Relationship Modeling

DB101 Introduction to Database Systems

## Why model before we build

A database outlives the programs that first use it. Before anyone writes a CREATE TABLE statement, the
designers need an agreed picture of what the organization wants to record: which things exist, what we
know about them, and how they are connected. This picture is the conceptual design. It is written for
people, not for a database engine, so it must be simple enough for a librarian, a nurse or an accountant
to check.

The Entity-Relationship (ER) model is the most widely used notation for conceptual design. It has only a
handful of building blocks, and every one of them later maps to tables in a systematic way (Lecture 2). A
good ER design prevents two expensive mistakes: forgetting information that the organization needs, and
storing the same fact in several places where the copies can drift apart.

Throughout this lecture we model the Riverside Community Library, a small public library that lends
books to its members.

## Entities and entity sets

An entity is a thing in the real world that we can tell apart from other things: a particular member, a
particular book title, a particular physical copy on a shelf. An entity set is a collection of entities of
the same kind, such as all members of the library. In diagrams an entity set is drawn as a rectangle with
its name inside; in these notes we write the name in capitals, for example MEMBER, BOOK and COPY.

The difference between BOOK and COPY matters. BOOK describes a title: "The Quiet Harbor" by a given
author, with an ISBN and a year of publication. COPY describes one physical object: the library may own
three copies of the same title, each with its own barcode and its own condition. Mixing the two would
force us to repeat the title, author and year for every copy, which is exactly the redundancy that good
design avoids.

## Attributes

Attributes describe entities. MEMBER might have member_id, name, email, phone and joined_on. Each
attribute has a domain, the set of values it may take: joined_on is a date, email is a string of bounded
length.

Attributes come in several flavours:

- A simple attribute cannot be divided further (member_id).
- A composite attribute has parts, such as address made of street, city and postal_code. We store the
  parts when someone needs to query them separately, for example to count members per city.
- A multivalued attribute may hold several values for one entity, such as several phone numbers for one
  member. It is drawn with a double oval.
- A derived attribute can be computed from other data, such as a member's age from a birth date. It is
  drawn with a dashed oval and is usually not stored.

An attribute value may also be missing. A member who has no phone simply has no value for phone; later we
will represent this with NULL.

## Keys

A key of an entity set is a set of attributes whose values identify each entity uniquely. For MEMBER the
library issues member_id, so member_id is a key. A key should be minimal: if we can drop an attribute and
still identify every entity, the larger set is not a key but merely a superkey. When an entity set has
several possible keys (MEMBER may also be identified by email), the designers choose one as the primary
key and underline it in the diagram.

Choosing keys is a business decision, not a technical one. Names are not keys because two members may
share a name. Email addresses can change. An issued identifier such as member_id is stable and is
therefore the usual choice.

## Relationships and relationship sets

A relationship associates entities. "Member 1042 borrowed copy C-77" is a relationship between one member
and one copy. A relationship set, drawn as a diamond, collects relationships of the same kind; here we
call it LOAN. The entity sets that a relationship set connects are its participants, and the number of
participants is its degree. LOAN is binary (degree 2). A ternary relationship set connects three entity
sets, for example SUPPLIES connecting SUPPLIER, BOOK and BRANCH to record which supplier provides which
title to which branch.

Relationship sets may have their own attributes. LOAN has loaned_on and due_on. These attributes belong to
the relationship, not to either participant: the due date is a fact about one particular loan, not about
the member in general or the copy in general.

The same entity set can participate twice in one relationship set, in different roles. If members can
recommend other members, RECOMMENDS connects MEMBER to MEMBER, with the roles recommender and
recommended. Such a relationship is called recursive.

## Cardinality ratios

The cardinality ratio of a binary relationship set says how many entities on one side can be related to
one entity on the other side.

- One-to-one (1:1): each member has at most one library card, and each card belongs to at most one member.
- One-to-many (1:N): one book title has many copies, but each copy is a copy of exactly one title.
- Many-to-many (M:N): a member may borrow many copies over time, and a copy is borrowed by many members
  over time.

Cardinality is a rule about every legal state of the database, not an observation about today's data.
If today every member happens to have borrowed one book, LOAN is still many-to-many because nothing in
the library's rules prevents a second loan.

A finer notation writes minimum and maximum numbers, such as (0,N) or (1,1), next to each participant.
(1,1) beside COPY in the IS_COPY_OF relationship says each copy belongs to at least one and at most one
title.

## Participation constraints

Participation says whether every entity must take part in a relationship. Participation of COPY in
IS_COPY_OF is total: a copy cannot exist without the title it is a copy of. Participation of MEMBER in
LOAN is partial: a new member may not have borrowed anything yet. Total participation is drawn with a
double line between the entity set and the diamond.

Together, cardinality and participation capture rules the database must enforce. They become NOT NULL
constraints, foreign keys and sometimes checks or triggers when we build the tables.

## Weak entity sets

Some entities cannot be identified by their own attributes alone. Suppose the library numbers copies per
title: copy 1, copy 2 and copy 3 of "The Quiet Harbor", and again copy 1 and copy 2 of another title.
The copy number alone does not identify a copy; we need the title as well. COPY is then a weak entity set.
Its identifying owner is BOOK, the relationship IS_COPY_OF is its identifying relationship, and copy_no is
its partial key (also called a discriminator). The full key of a copy is (isbn, copy_no).

A weak entity set always has total participation in its identifying relationship, and that relationship
is one-to-many from the owner to the weak entities. Weak entity sets are drawn with double rectangles,
identifying relationships with double diamonds, and the partial key is underlined with a dashed line.

If the library instead gives every copy a globally unique barcode, COPY becomes a regular (strong) entity
set. Whether an entity set is weak depends on how its entities are identified, not on how important they
are.

## Specialization and generalization

Sometimes an entity set has subgroups with extra attributes. Library staff are members too, but staff
also have an employee number and a salary grade. We can model STAFF as a specialization of MEMBER, drawn
with an ISA triangle. Every STAFF entity is a MEMBER entity and inherits all of MEMBER's attributes and
relationships, including its key.

Two constraints describe an ISA hierarchy:

- Overlap or disjointness: can an entity belong to two subclasses at once? STAFF and VOLUNTEER might
  overlap; ADULT_MEMBER and CHILD_MEMBER are disjoint.
- Covering (total or partial specialization): must every superclass entity belong to some subclass? If
  every member is either an adult or a child member, the specialization is total.

Generalization is the same structure discovered bottom-up: we notice that two entity sets share many
attributes and introduce a common superclass.

## Design choices

Many modeling questions have more than one reasonable answer. Three recurring choices:

1. Entity or attribute? Store a member's city as an attribute unless cities have their own data or
   relationships. If the library records opening hours for each branch city, CITY deserves to be an
   entity set.
2. Entity or relationship? A loan could be an entity set LOAN_RECORD connected to MEMBER and COPY. Making it
   an entity set is natural when loans have their own identity, for example a loan number printed on a
   receipt, or when they take part in other relationships such as FINE.
3. Binary or ternary? A ternary relationship records facts that involve all three participants at once.
   Replacing SUPPLIES(SUPPLIER, BOOK, BRANCH) with three binary relationships loses information: knowing
   which suppliers serve a branch and which titles a supplier sells does not tell us who supplies which
   title to which branch.

Good designs avoid redundancy, record every fact the organization needs, and use names that the
organization itself uses.

## From requirements to a diagram

A practical procedure for turning written requirements into an ER design:

1. Underline the nouns: they are candidate entity sets and attributes.
2. Underline the verbs that connect nouns: they are candidate relationship sets.
3. For each entity set, decide its key. If no attribute set identifies it, look for an owner.
4. For each relationship set, decide its cardinality ratio and participation from the stated rules.
5. Look for subgroups with extra attributes, and decide whether an ISA hierarchy helps.
6. Read the diagram back to the client in plain sentences: "every copy is a copy of exactly one book".

For the Riverside library the result has the entity sets MEMBER, BOOK and COPY (weak, owned by BOOK), the
relationship sets IS_COPY_OF (identifying, 1:N) and LOAN (M:N between MEMBER and COPY, with loaned_on
and due_on), and STAFF as a specialization of MEMBER.

## Summary

- An entity set is a collection of similar things; attributes describe them and keys identify them.
- Relationship sets connect entity sets; they have a degree, a cardinality ratio and participation
  constraints, and may carry attributes.
- Weak entity sets are identified through an owner and a partial key.
- ISA hierarchies express specialization, with overlap and covering constraints.
- Every construct maps to tables in a systematic way, which is the subject of the next lecture.
