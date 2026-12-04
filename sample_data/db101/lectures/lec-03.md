# Lecture 3 — SQL Basics

DB101 Introduction to Database Systems

## What SQL is

SQL is the standard language of relational databases. It is declarative: a query states which rows are
wanted, and the DBMS decides how to find them. SQL has several sublanguages:

- Data definition (DDL): CREATE, ALTER and DROP for tables, views and indexes.
- Data manipulation (DML): INSERT, UPDATE, DELETE and SELECT.
- Data control: GRANT and REVOKE for permissions.
- Transaction control: COMMIT and ROLLBACK (Lecture 6).

SQL differs from the relational model in two important ways. A table may contain duplicate rows unless a
key forbids them, and a column may hold NULL to mark a missing value. Both differences appear throughout
this lecture.

The running example is the Riverside Community Library from Lectures 1 and 2.

## Creating tables

```
CREATE TABLE member (
    member_id   INTEGER      PRIMARY KEY,
    name        VARCHAR(80)  NOT NULL,
    email       VARCHAR(120) UNIQUE,
    city        VARCHAR(40),
    joined_on   DATE         NOT NULL DEFAULT CURRENT_DATE
);

CREATE TABLE book (
    isbn        CHAR(17)     PRIMARY KEY,
    title       VARCHAR(200) NOT NULL,
    author      VARCHAR(120) NOT NULL,
    pub_year    INTEGER      CHECK (pub_year BETWEEN 1450 AND 2100)
);

CREATE TABLE loan (
    member_id   INTEGER  NOT NULL REFERENCES member(member_id),
    isbn        CHAR(17) NOT NULL REFERENCES book(isbn),
    loaned_on   DATE     NOT NULL,
    due_on      DATE     NOT NULL,
    returned_on DATE,
    PRIMARY KEY (member_id, isbn, loaned_on),
    CHECK (due_on > loaned_on)
);
```

Each column has a data type: INTEGER and NUMERIC(p, s) for numbers, CHAR(n) for fixed-length text,
VARCHAR(n) for variable-length text, and DATE, TIME and TIMESTAMP for points in time. Column constraints
(NOT NULL, UNIQUE, PRIMARY KEY, REFERENCES, CHECK, DEFAULT) apply to one column; table constraints, written
after the columns, may involve several columns, like the composite primary key of loan.

ALTER TABLE changes a schema that already holds data, for example ALTER TABLE member ADD COLUMN phone
VARCHAR(20). DROP TABLE removes a table and its data; it fails if another table's foreign key still refers
to it, unless CASCADE is specified.

## Changing data

INSERT adds rows. Naming the columns makes the statement independent of column order:

```
INSERT INTO member (member_id, name, email, city)
VALUES (1042, 'Dana Reyes', 'dana@example.org', 'Riverside');
```

Columns that are not listed receive their default value, or NULL if there is no default. An INSERT that
violates a constraint, such as a duplicate key or a missing parent row, is rejected as a whole.

UPDATE changes the rows that satisfy a WHERE condition:

```
UPDATE loan SET returned_on = DATE '2025-03-14'
WHERE member_id = 1042 AND isbn = '978-0-00-000001-1' AND returned_on IS NULL;
```

DELETE removes the rows that satisfy a WHERE condition. Without a WHERE clause, UPDATE and DELETE affect
every row of the table, which is a classic and costly mistake.

## The basic SELECT

The general shape of a query is:

```
SELECT   columns or expressions
FROM     tables
WHERE    condition on rows
ORDER BY sort keys;
```

The clauses are evaluated logically in the order FROM, WHERE, SELECT, ORDER BY, not in the order they are
written. FROM chooses the input rows, WHERE filters them, SELECT computes the output columns, and ORDER BY
sorts the result.

```
SELECT name, email
FROM member
WHERE city = 'Riverside'
ORDER BY name;
```

SELECT * returns every column. Expressions and aliases are allowed in the select list, for example
SELECT title, 2025 - pub_year AS age_in_years FROM book.

Unlike relational algebra projection, SELECT keeps duplicate rows. SELECT city FROM member returns one row
per member, so a city appears as many times as it has members. SELECT DISTINCT city removes the
duplicates.

ORDER BY sorts ascending by default; DESC sorts descending. Several sort keys are applied left to right:
ORDER BY city, name sorts by city and then by name within each city. Without ORDER BY, the order of the
result is not guaranteed, even if it looks stable in practice.

## Conditions in WHERE

The WHERE clause combines comparisons (=, <>, <, <=, >, >=) with AND, OR and NOT. Parentheses make the
intended grouping explicit, since AND binds more tightly than OR. Several shorthand predicates are common.

- BETWEEN a AND b is inclusive on both ends: pub_year BETWEEN 2000 AND 2009 includes 2000 and 2009.
- IN tests membership in a list: city IN ('Riverside', 'Millbrook').
- LIKE matches text patterns: the percent sign matches any sequence of characters, including none, and the
  underscore matches exactly one character. title LIKE 'The %' matches titles that begin with "The ".
  Whether LIKE is case-sensitive depends on the DBMS and its collation settings.
- IS NULL and IS NOT NULL test for missing values.

## NULL and three-valued logic

NULL means that a value is missing or unknown. It is not zero and not an empty string. Any arithmetic
with NULL yields NULL, and any comparison with NULL yields the truth value UNKNOWN, not TRUE or FALSE. SQL
therefore uses three-valued logic:

- NOT UNKNOWN is UNKNOWN.
- TRUE AND UNKNOWN is UNKNOWN; FALSE AND UNKNOWN is FALSE.
- TRUE OR UNKNOWN is TRUE; FALSE OR UNKNOWN is UNKNOWN.

A WHERE clause keeps a row only when its condition is TRUE. Rows for which the condition is FALSE or
UNKNOWN are discarded. Consequences that regularly surprise people:

1. WHERE city = NULL never keeps any row, because the comparison is UNKNOWN for every row. Write
   WHERE city IS NULL instead.
2. WHERE city <> 'Riverside' does not return members whose city is NULL. To include them, add
   OR city IS NULL.
3. NOT IN with a list that contains NULL returns no rows: x NOT IN (1, NULL) means x <> 1 AND x <> NULL,
   and the second comparison is never TRUE.

The function COALESCE(a, b, ...) returns its first argument that is not NULL, which is useful for display:
COALESCE(city, 'unknown').

## Simple queries step by step

Members who joined in 2024, newest first:

```
SELECT member_id, name, joined_on
FROM member
WHERE joined_on BETWEEN DATE '2024-01-01' AND DATE '2024-12-31'
ORDER BY joined_on DESC;
```

Loans that are still open and overdue on 1 March 2025:

```
SELECT member_id, isbn, due_on
FROM loan
WHERE returned_on IS NULL AND due_on < DATE '2025-03-01';
```

Books whose title contains the word "garden", in any case:

```
SELECT isbn, title
FROM book
WHERE LOWER(title) LIKE '%garden%';
```

## Computed columns, CASE and limiting results

The select list may compute new values from each row. A CASE expression chooses a value by condition, much
like an if-else chain in a programming language:

```
SELECT title,
       CASE WHEN pub_year < 1950 THEN 'classic'
            WHEN pub_year < 2000 THEN 'modern'
            ELSE 'recent'
       END AS era
FROM book;
```

The conditions are tested in order and the first TRUE one wins. If no condition is TRUE and there is no
ELSE branch, the result is NULL. A book whose pub_year is NULL makes every comparison UNKNOWN, so it falls
through to ELSE and is labelled 'recent' here, which may not be what the author of the query intended.

To return only the first rows of a sorted result, standard SQL writes FETCH FIRST n ROWS ONLY after ORDER
BY; many systems also accept LIMIT n. The five most recently joined members:

```
SELECT name, joined_on
FROM member
ORDER BY joined_on DESC
FETCH FIRST 5 ROWS ONLY;
```

Limiting without ORDER BY returns an arbitrary set of rows, because the result has no defined order.

## Views

A view is a stored query that can be used like a table:

```
CREATE VIEW open_loan AS
SELECT member_id, isbn, loaned_on, due_on
FROM loan
WHERE returned_on IS NULL;
```

A view stores no data of its own; each query on it runs the underlying query. Views simplify recurring
queries and can hide columns from users who should not see them. Simple views over a single table can
often be updated, but views with joins or aggregates generally cannot.

## Good habits

- Always name the columns in INSERT, and never rely on SELECT * in application code.
- Run the WHERE clause of an UPDATE or DELETE as a SELECT first to see which rows it touches.
- Use IS NULL, never = NULL.
- Put rules in constraints rather than in application code, so every program obeys them.

## Summary

- DDL defines tables, types and constraints; DML inserts, updates, deletes and queries rows.
- A query is evaluated logically as FROM, WHERE, SELECT, ORDER BY.
- SELECT keeps duplicates unless DISTINCT is used, and result order is defined only by ORDER BY.
- NULL makes comparisons UNKNOWN, and WHERE keeps only rows whose condition is TRUE.
