-- The shop sample as SQLite programs really write it: loose types, dates as
-- text or seconds, keys that name only the table, and mixed-case names.
CREATE TABLE Customers (
    id INTEGER PRIMARY KEY,
    full_name NVARCHAR(160) NOT NULL,
    country CHAR(2),
    joined DATE,
    seen_at DATETIME
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers,
    status TEXT CHECK (status IN ('new', 'paid', 'shipped')),
    placed_on TEXT,
    total DECIMAL(10, 2),
    note
);
CREATE TABLE "order items" (
    order_id INTEGER REFERENCES orders (ID),
    line INTEGER,
    qty INT,
    price REAL,
    amount REAL GENERATED ALWAYS AS (qty * price) VIRTUAL,
    PRIMARY KEY (order_id, line)
) WITHOUT ROWID;
CREATE TABLE lost (id INTEGER PRIMARY KEY, gone_id INTEGER REFERENCES nowhere (id));
CREATE VIEW paid_orders AS
    SELECT o.id, c.full_name, o.total * 1.0 AS total
    FROM orders o JOIN Customers c ON c.id = o.customer_id WHERE o.status = 'paid';
CREATE VIEW broken AS SELECT * FROM table_that_was_dropped;
CREATE VIRTUAL TABLE notes USING fts5 (body);

WITH RECURSIVE n (i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 50)
INSERT INTO Customers
SELECT i, 'Customer ' || i, CASE WHEN i % 2 THEN 'US' ELSE 'DE' END,
       printf('%02d/%02d/2023', 1 + i % 28, 1 + i % 12), 1700000000 + i
FROM n;
WITH RECURSIVE n (i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 300)
INSERT INTO orders
SELECT i, 1 + i % 50, CASE i % 3 WHEN 0 THEN 'new' WHEN 1 THEN 'paid' ELSE 'shipped' END,
       printf('2024-%02d-15', 1 + i % 12), i * 1.5, 'note ' || i
FROM n;
INSERT INTO "order items" (order_id, line, qty, price)
SELECT id, 1, 1 + id % 4, 2.5 FROM orders;
INSERT INTO notes VALUES ('deliver to the back door'), ('gift wrap');
