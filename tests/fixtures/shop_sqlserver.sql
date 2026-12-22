-- The shop sample database for SQL Server, used by the SQL Server integration
-- tests. Batches are separated by GO lines (CREATE VIEW must start a batch).

CREATE TABLE dbo.customers (
    id          INT IDENTITY PRIMARY KEY,
    name        NVARCHAR(100) NOT NULL,
    email       NVARCHAR(150) NOT NULL UNIQUE,
    country     CHAR(2)       NOT NULL,
    created_at  DATETIME2(0)  NOT NULL
);

CREATE TABLE dbo.products (
    id        INT IDENTITY PRIMARY KEY,
    name      NVARCHAR(100) NOT NULL,
    category  VARCHAR(20)   NOT NULL
        CHECK (category IN ('books', 'toys', 'garden', 'kitchen')),
    price     DECIMAL(10,2) NOT NULL
);

CREATE TABLE dbo.orders (
    id           INT IDENTITY PRIMARY KEY,
    customer_id  INT NOT NULL REFERENCES dbo.customers (id),
    status       VARCHAR(20) NOT NULL,
    ordered_at   DATETIME2(0) NOT NULL
);

CREATE TABLE dbo.order_items (
    id          INT IDENTITY PRIMARY KEY,
    order_id    INT NOT NULL REFERENCES dbo.orders (id),
    product_id  INT NOT NULL REFERENCES dbo.products (id),
    quantity    INT NOT NULL,
    unit_price  DECIMAL(10,2) NOT NULL
);

-- No foreign key is declared here: the link to customers has to be inferred.
CREATE TABLE dbo.visits (
    id           INT IDENTITY PRIMARY KEY,
    customer_id  INT NOT NULL,
    visited_at   DATETIME2(0) NOT NULL
);

-- A second schema, a composite key, and names that need quoting.
GO
CREATE SCHEMA [sales ops];
GO
CREATE TABLE [sales ops].[targets] (
    [year]      INT NOT NULL,
    [country]   CHAR(2) NOT NULL,
    [target]    MONEY NOT NULL,
    [notes]     NVARCHAR(MAX) NULL,
    PRIMARY KEY ([year], [country])
);

EXEC sp_addextendedproperty 'MS_Description', 'People who have bought something',
    'SCHEMA', 'dbo', 'TABLE', 'customers';
EXEC sp_addextendedproperty 'MS_Description', 'ISO country code',
    'SCHEMA', 'dbo', 'TABLE', 'customers', 'COLUMN', 'country';

WITH n AS (
    SELECT TOP (4000) ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS i
    FROM sys.all_objects AS a CROSS JOIN sys.all_objects AS b
)
SELECT i INTO #n FROM n;

INSERT INTO dbo.customers (name, email, country, created_at)
SELECT CONCAT('Customer ', i), CONCAT('customer', i, '@example.com'),
       CHOOSE(1 + i % 4, 'US', 'DE', 'IN', 'BR'),
       DATEADD(DAY, i, '2024-01-01')
FROM #n WHERE i <= 100 ORDER BY i;

INSERT INTO dbo.products (name, category, price)
SELECT CONCAT('Product ', i), CHOOSE(1 + i % 4, 'books', 'toys', 'garden', 'kitchen'),
       5 + i * 1.5
FROM #n WHERE i <= 40 ORDER BY i;

INSERT INTO dbo.orders (customer_id, status, ordered_at)
SELECT 1 + i % 100, CHOOSE(1 + i % 4, 'pending', 'paid', 'shipped', 'cancelled'),
       DATEADD(HOUR, i, '2025-01-01')
FROM #n WHERE i <= 2000 ORDER BY i;

INSERT INTO dbo.order_items (order_id, product_id, quantity, unit_price)
SELECT 1 + i % 2000, 1 + i % 40, 1 + i % 3, 5 + (i % 40) * 1.5
FROM #n WHERE i <= 4000 ORDER BY i;

INSERT INTO dbo.visits (customer_id, visited_at)
SELECT 1 + i % 100, DATEADD(HOUR, i, '2025-03-01')
FROM #n WHERE i <= 300 ORDER BY i;

INSERT INTO [sales ops].[targets] ([year], [country], [target])
VALUES (2025, 'US', 100000), (2025, 'DE', 50000), (2026, 'US', 120000);

DROP TABLE #n;
GO
CREATE VIEW dbo.customer_orders AS
SELECT c.id AS customer_id, c.name, COUNT(o.id) AS orders
FROM dbo.customers AS c LEFT JOIN dbo.orders AS o ON o.customer_id = c.id
GROUP BY c.id, c.name;
GO
EXEC sp_addextendedproperty 'MS_Description', 'Orders per customer',
    'SCHEMA', 'dbo', 'VIEW', 'customer_orders';
UPDATE STATISTICS dbo.customers;
UPDATE STATISTICS dbo.orders;
