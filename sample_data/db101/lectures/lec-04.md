# Lecture 4 — SQL Joins and Aggregation

DB101 Introduction to Database Systems

## Combining tables

Most useful questions need data from more than one table: which members borrowed which titles, how many
copies each title has, which members have never borrowed anything. This lecture covers the SQL tools for
such questions: joins, aggregate functions, grouping and subqueries.

We use the library tables from Lecture 3, plus a copy table:

- member(member_id, name, email, city, joined_on)
- book(isbn, title, author, pub_year)
- copy(isbn, copy_no, shelf), primary key (isbn, copy_no)
- loan(member_id, isbn, loaned_on, due_on, returned_on)

## Inner joins

An inner join returns the pairs of rows that satisfy the join condition. The explicit syntax is:

```
SELECT m.name, b.title, l.loaned_on
FROM loan l
JOIN member m ON m.member_id = l.member_id
JOIN book   b ON b.isbn      = l.isbn;
```

The letters l, m and b are table aliases. They shorten the query and are required when the same table
appears twice. JOIN means INNER JOIN.

The older style lists the tables in FROM and puts the join condition in WHERE:

```
SELECT m.name, b.title
FROM loan l, member m, book b
WHERE m.member_id = l.member_id AND b.isbn = l.isbn;
```

Both forms give the same result. Forgetting a join condition in the older style produces a Cartesian
product: with 1,000 members and 5,000 loans, a missing condition yields 5,000,000 rows. The explicit JOIN
syntax makes such mistakes easier to see.

NATURAL JOIN joins on every pair of columns with the same name. It is fragile: adding a column with a
shared name to either table silently changes the join. JOIN ... USING (isbn) names the shared columns
explicitly and is safer.

## Self joins

A self join uses the same table twice under different aliases. Pairs of books by the same author:

```
SELECT b1.title, b2.title, b1.author
FROM book b1
JOIN book b2 ON b1.author = b2.author AND b1.isbn < b2.isbn;
```

The condition b1.isbn < b2.isbn removes pairs of a book with itself and keeps each unordered pair once
instead of twice.

## Outer joins

An inner join drops rows that have no partner. A LEFT OUTER JOIN keeps every row of the left table; when
a row has no partner, the columns of the right table are filled with NULL.

```
SELECT m.name, l.isbn
FROM member m
LEFT JOIN loan l ON l.member_id = m.member_id;
```

A member without loans appears once, with isbn NULL. RIGHT OUTER JOIN keeps every row of the right table,
and FULL OUTER JOIN keeps unmatched rows from both sides.

A classic use of the left join is finding rows without partners, called an anti-join:

```
SELECT m.name
FROM member m
LEFT JOIN loan l ON l.member_id = m.member_id
WHERE l.member_id IS NULL;
```

A common mistake is to filter the right table in WHERE instead of in ON. Compare:

- LEFT JOIN loan l ON l.member_id = m.member_id AND l.loaned_on >= DATE '2025-01-01' keeps every member
  and attaches only their 2025 loans.
- LEFT JOIN loan l ON l.member_id = m.member_id WHERE l.loaned_on >= DATE '2025-01-01' discards members
  without 2025 loans, because their loaned_on is NULL and the WHERE condition is UNKNOWN. The outer join
  has silently become an inner join.

## Aggregate functions

Aggregate functions summarize many rows into one value: COUNT, SUM, AVG, MIN and MAX.

```
SELECT COUNT(*) AS loans, MIN(loaned_on) AS first_loan, MAX(loaned_on) AS last_loan
FROM loan;
```

Their treatment of NULL is precise and often tested:

- COUNT(*) counts rows, whatever they contain.
- COUNT(column) counts rows where that column is not NULL.
- COUNT(DISTINCT column) counts distinct non-NULL values.
- SUM, AVG, MIN and MAX ignore NULLs. AVG(x) is the sum of the non-NULL values divided by their number,
  so it is not the same as SUM(x) divided by COUNT(*) when NULLs are present.
- Over an empty input, COUNT returns 0 while SUM, AVG, MIN and MAX return NULL.

## GROUP BY

GROUP BY splits the rows into groups with equal values in the grouping columns, and the aggregates are
computed once per group:

```
SELECT city, COUNT(*) AS members
FROM member
GROUP BY city;
```

Rows whose city is NULL form one group of their own. The select list of a grouped query may contain only
grouping columns, aggregates and expressions built from them. SELECT city, name, COUNT(*) ... GROUP BY city
is an error, because a group has many names and the DBMS cannot choose one.

## HAVING

WHERE filters rows before grouping; HAVING filters groups after the aggregates are computed. Titles that
have been borrowed more than ten times:

```
SELECT b.title, COUNT(*) AS times_borrowed
FROM loan l
JOIN book b ON b.isbn = l.isbn
GROUP BY b.isbn, b.title
HAVING COUNT(*) > 10
ORDER BY times_borrowed DESC;
```

A condition on single rows, such as loaned_on in 2025, belongs in WHERE: filtering early is clearer and
lets the DBMS work on fewer rows. A condition on an aggregate, such as COUNT(*) > 10, can only go in
HAVING, because aggregates are not available in WHERE.

The full logical order of a query is now FROM (with joins), WHERE, GROUP BY, HAVING, SELECT, ORDER BY.

## Counting with outer joins

How many loans does each member have, including members with none? The left join keeps every member, but
the choice of COUNT argument decides the answer:

```
SELECT m.member_id, m.name, COUNT(l.isbn) AS loans
FROM member m
LEFT JOIN loan l ON l.member_id = m.member_id
GROUP BY m.member_id, m.name;
```

For a member without loans, the joined row has l.isbn NULL, so COUNT(l.isbn) gives 0. Writing COUNT(*)
would count that single padded row and report 1 loan for a member who has never borrowed anything.

## Subqueries

A subquery is a query nested inside another. A scalar subquery returns one value:

```
SELECT title, pub_year
FROM book
WHERE pub_year = (SELECT MIN(pub_year) FROM book);
```

IN tests whether a value occurs in the subquery's result. Members who have borrowed something:

```
SELECT name FROM member
WHERE member_id IN (SELECT member_id FROM loan);
```

EXISTS tests whether a correlated subquery returns any row. A correlated subquery refers to the outer
row, so it is evaluated, at least logically, once per outer row:

```
SELECT m.name FROM member m
WHERE NOT EXISTS (
    SELECT 1 FROM loan l
    WHERE l.member_id = m.member_id AND l.returned_on IS NULL
);
```

This lists members with no open loan. NOT EXISTS is the safest way to write an anti-join: NOT IN returns no
rows at all if the subquery produces a NULL, as explained in Lecture 3.

Comparisons with ANY and ALL compare a value with every value of a subquery: pub_year > ALL (SELECT
pub_year FROM book WHERE author = 'L. Okafor') finds books newer than every book by that author.

## Set operations

UNION, INTERSECT and EXCEPT combine the results of two queries with matching columns. They remove
duplicates; UNION ALL keeps them and is faster when duplicates are impossible or wanted. Assuming a table
branch(branch_id, city), the cities that have members but no branch are:

```
SELECT city FROM member
EXCEPT
SELECT city FROM branch;
```

## Choosing a formulation

The same question can often be written as a join, an IN subquery or an EXISTS subquery. They are not
always equivalent: a join can multiply rows when a member has several loans, while IN and EXISTS return
each member once. Ask whether duplicates matter and whether NULLs can occur, then pick the form that
states the intent most directly.

## Summary

- Inner joins keep matching pairs; outer joins also keep unmatched rows padded with NULL.
- Filters on the optional side of an outer join belong in ON, not WHERE.
- COUNT(*) counts rows; COUNT(column) skips NULLs; the other aggregates ignore NULLs.
- GROUP BY forms groups, HAVING filters them, and the select list may only use grouping columns and
  aggregates.
- Subqueries with IN, EXISTS, ANY and ALL express membership and "for all" conditions; prefer NOT EXISTS to
  NOT IN.
