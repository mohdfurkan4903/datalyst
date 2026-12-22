-- The shop sample database for Oracle, used by the Oracle integration tests.
-- Statements end with a line holding only "/". The tests replace {shop} with
-- the name of a new user (a schema) and {ops} with a second, mixed-case one.

CREATE TABLE {shop}.customers (
    id          NUMBER(10) GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        NVARCHAR2(100) NOT NULL,
    email       VARCHAR2(150) NOT NULL UNIQUE,
    country     CHAR(2) NOT NULL,
    created_at  DATE NOT NULL
)
/
CREATE TABLE {shop}.products (
    id        NUMBER(10) GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name      VARCHAR2(100) NOT NULL,
    category  VARCHAR2(20) NOT NULL
        CHECK (category IN ('books', 'toys', 'garden', 'kitchen')),
    price     NUMBER(10,2) NOT NULL
)
/
CREATE TABLE {shop}.orders (
    id           NUMBER(10) GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id  NUMBER(10) NOT NULL REFERENCES {shop}.customers (id),
    status       VARCHAR2(20) NOT NULL,
    ordered_at   TIMESTAMP(0) NOT NULL
)
/
CREATE TABLE {shop}.order_items (
    id          NUMBER(10) GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id    NUMBER(10) NOT NULL REFERENCES {shop}.orders (id),
    product_id  NUMBER(10) NOT NULL REFERENCES {shop}.products (id),
    quantity    NUMBER(5) NOT NULL,
    unit_price  NUMBER(10,2) NOT NULL
)
/
-- No foreign key is declared here: the link to customers has to be inferred.
-- Plain NUMBER, as many Oracle schemas declare their keys.
CREATE TABLE {shop}.visits (
    id           NUMBER PRIMARY KEY,
    customer_id  NUMBER NOT NULL,
    visited_at   DATE NOT NULL
)
/
CREATE VIEW {shop}.customer_orders AS
SELECT c.id AS customer_id, c.name, COUNT(o.id) AS orders
FROM {shop}.customers c LEFT JOIN {shop}.orders o ON o.customer_id = c.id
GROUP BY c.id, c.name
/
-- A second schema, a composite key, and names that need quoting.
CREATE TABLE "{ops}"."Targets" (
    "year"     NUMBER(4) NOT NULL,
    "country"  CHAR(2) NOT NULL,
    "target"   NUMBER(12,2) NOT NULL,
    "Notes"    CLOB,
    PRIMARY KEY ("year", "country")
)
/
COMMENT ON TABLE {shop}.customers IS 'People who have bought something'
/
COMMENT ON COLUMN {shop}.customers.country IS 'ISO country code'
/
COMMENT ON TABLE {shop}.customer_orders IS 'Orders per customer'
/
INSERT INTO {shop}.customers (name, email, country, created_at)
SELECT 'Customer ' || LEVEL, 'customer' || LEVEL || '@example.com',
       DECODE(MOD(LEVEL, 4), 0, 'US', 1, 'DE', 2, 'IN', 'BR'),
       DATE '2024-01-01' + LEVEL
FROM dual CONNECT BY LEVEL <= 100
/
INSERT INTO {shop}.products (name, category, price)
SELECT 'Product ' || LEVEL,
       DECODE(MOD(LEVEL, 4), 0, 'books', 1, 'toys', 2, 'garden', 'kitchen'),
       5 + LEVEL * 1.5
FROM dual CONNECT BY LEVEL <= 40
/
INSERT INTO {shop}.orders (customer_id, status, ordered_at)
SELECT 1 + MOD(LEVEL, 100),
       DECODE(MOD(LEVEL, 4), 0, 'pending', 1, 'paid', 2, 'shipped', 'cancelled'),
       TIMESTAMP '2025-01-01 00:00:00' + NUMTODSINTERVAL(LEVEL, 'HOUR')
FROM dual CONNECT BY LEVEL <= 2000
/
INSERT INTO {shop}.order_items (order_id, product_id, quantity, unit_price)
SELECT 1 + MOD(LEVEL, 2000), 1 + MOD(LEVEL, 40), 1 + MOD(LEVEL, 3),
       5 + MOD(LEVEL, 40) * 1.5
FROM dual CONNECT BY LEVEL <= 4000
/
INSERT INTO {shop}.visits (id, customer_id, visited_at)
SELECT LEVEL, 1 + MOD(LEVEL, 100), DATE '2025-03-01' + LEVEL / 24
FROM dual CONNECT BY LEVEL <= 300
/
INSERT INTO "{ops}"."Targets" ("year", "country", "target", "Notes")
SELECT 2025, 'US', 100000, TO_CLOB('Stretch goal') FROM dual
UNION ALL SELECT 2025, 'DE', 50000, NULL FROM dual
UNION ALL SELECT 2026, 'US', 120000.5, NULL FROM dual
/
