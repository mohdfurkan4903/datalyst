-- The shop sample database for ClickHouse, used by its integration tests.
-- Statements end with a line holding only "/". The tests replace {shop} and
-- {ops} with the names of two new databases.

-- Customers come and go through updates, so old versions of a row stay behind.
CREATE TABLE {shop}.customers (
    id          UInt32,
    name        String,
    email       String,
    country     LowCardinality(String) COMMENT 'ISO country code',
    created_at  Date,
    version     UInt32
) ENGINE = ReplacingMergeTree(version) ORDER BY id
COMMENT 'People who have bought something'
/
CREATE TABLE {shop}.products (
    id        UInt32,
    name      String,
    category  Enum8('books' = 1, 'toys' = 2, 'garden' = 3, 'kitchen' = 4),
    price     Decimal(10, 2)
) ENGINE = MergeTree ORDER BY id
/
CREATE TABLE {shop}.orders (
    id           UInt64,
    customer_id  UInt32,
    status       LowCardinality(String),
    ordered_at   DateTime('UTC'),
    coupon       Nullable(String),
    tags         Array(String)
) ENGINE = MergeTree ORDER BY (status, ordered_at)
/
CREATE TABLE {shop}.order_items (
    order_id    UInt64,
    product_id  UInt32,
    quantity    UInt8,
    unit_price  Decimal(10, 2),
    total       Decimal(12, 2) MATERIALIZED quantity * unit_price
) ENGINE = MergeTree ORDER BY (order_id, product_id)
/
-- customer_id is 0 for visitors who aren't signed in.
CREATE TABLE {shop}.visits (
    id           UUID,
    customer_id  UInt32,
    visited_at   DateTime64(3, 'UTC')
) ENGINE = MergeTree ORDER BY visited_at
/
CREATE VIEW {shop}.customer_orders AS
SELECT customer_id, count() AS orders FROM {shop}.orders GROUP BY customer_id
/
CREATE MATERIALIZED VIEW {shop}.daily_orders
ENGINE = AggregatingMergeTree ORDER BY day AS
SELECT toDate(ordered_at) AS day, countState() AS orders
FROM {shop}.orders GROUP BY day
/
CREATE TABLE {ops}.`Sales Targets` (
    `year`     UInt16,
    `country`  FixedString(2),
    `target`   Decimal(12, 2),
    `Notes`    Nullable(String)
) ENGINE = SummingMergeTree ORDER BY (year, country)
/
INSERT INTO {shop}.customers
SELECT number, concat('Customer ', toString(number)),
       concat('customer', toString(number), '@example.com'),
       ['US', 'DE', 'IN', 'BR'][number % 4 + 1], toDate('2024-01-01') + number, 1
FROM numbers(1, 100)
/
INSERT INTO {shop}.customers
SELECT number, concat('Customer ', toString(number)),
       concat('customer', toString(number), '@example.com'),
       ['US', 'DE', 'IN', 'BR'][number % 4 + 1], toDate('2024-01-01') + number, 2
FROM numbers(1, 30)
/
INSERT INTO {shop}.products
SELECT number, concat('Product ', toString(number)), number % 4 + 1,
       5 + number * 1.5
FROM numbers(1, 40)
/
INSERT INTO {shop}.orders
SELECT number, number % 90 + 1,
       ['pending', 'paid', 'shipped', 'cancelled'][number % 4 + 1],
       toDateTime('2025-01-01 00:00:00', 'UTC') + number * 3600,
       if(number % 10 = 0, 'SAVE10', NULL), ['web', 'gift']
FROM numbers(1, 2000)
/
INSERT INTO {shop}.order_items
SELECT number % 2000 + 1, number % 40 + 1, number % 3 + 1, 5 + (number % 40) * 1.5
FROM numbers(1, 4000)
/
INSERT INTO {shop}.visits
SELECT generateUUIDv4(), number % 5 = 0 ? 0 : number % 100 + 1,
       toDateTime64('2025-03-01 00:00:00', 3, 'UTC') + number * 3600
FROM numbers(1, 300)
/
INSERT INTO {ops}.`Sales Targets` VALUES
    (2025, 'US', 100000, 'Stretch goal'), (2025, 'DE', 50000, NULL),
    (2026, 'US', 120000.5, NULL)
/
