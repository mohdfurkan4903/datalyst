# Connecting databases

An admin adds a database under **Settings → Data → Add data**, as separate fields or as one address. **Test connection** checks it without saving.

Use a login that can only read. Datalyst blocks writes itself, but a read-only login is the strongest guarantee. It sees only the tables that login may read. The examples below use a database called `sales`.

## PostgreSQL

```sql
CREATE ROLE datalyst_ro LOGIN PASSWORD '<password>';
GRANT CONNECT ON DATABASE sales TO datalyst_ro;
GRANT USAGE ON SCHEMA public TO datalyst_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO datalyst_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO datalyst_ro;
ALTER ROLE datalyst_ro SET default_transaction_read_only = on;
```

Address: `postgresql://datalyst_ro:<password>@host:5432/sales`

Managed services such as Amazon RDS and Aurora, Cloud SQL, Azure, Supabase and Neon work the same way.

## MySQL and MariaDB

```sql
CREATE USER 'datalyst_ro'@'%' IDENTIFIED BY '<password>';
GRANT SELECT ON sales.* TO 'datalyst_ro'@'%';
```

Address: `mysql://datalyst_ro:<password>@host:3306/sales`, for MariaDB too. Leave out the database to read every one the login can see.

## SQL Server

```sql
USE master;
CREATE LOGIN datalyst_ro WITH PASSWORD = '<password>';
USE sales;
CREATE USER datalyst_ro FOR LOGIN datalyst_ro;
ALTER ROLE db_datareader ADD MEMBER datalyst_ro;
```

Address: `sqlserver://datalyst_ro:<password>@host:1433/sales`

- SQL Server has no read-only sessions, so Datalyst rolls back every query. The read-only login matters most here.
- For a named instance, add `?instance=SQLEXPRESS` and leave out the port. Through an SSH tunnel, give the port instead.
- Azure SQL Database and Managed Instance use the same connector but aren't part of the automatic tests.
- Windows (domain) logins aren't supported.

## Oracle

```sql
CREATE USER datalyst_ro IDENTIFIED BY "<password>";
GRANT CREATE SESSION TO datalyst_ro;
GRANT SELECT ANY TABLE ON SCHEMA sales TO datalyst_ro;  -- Oracle 23ai and later
```

Before 23ai, grant each table: `GRANT SELECT ON sales.orders TO datalyst_ro;`

Address: `oracle://datalyst_ro:<password>@host:1521/ORCLPDB1`, where the last part is the service name. For a SID, use `oracle://...@host:1521/?sid=ORCL`.

- Enter the owner of the tables under **Schemas**. Otherwise Datalyst reads every schema the login can see.
- Calls to PL/SQL functions and queries over database links are refused, because they could write.
- 12.1, 12.2 and 19c use the same connector but aren't part of the automatic tests. Autonomous Database hasn't been tested.
- Kerberos and Oracle's own network encryption aren't supported. Use TLS.

## ClickHouse

```sql
CREATE USER datalyst_ro IDENTIFIED BY '<password>';
GRANT SELECT ON sales.* TO datalyst_ro;
```

Address: `clickhouse://datalyst_ro:<password>@host:8123/sales`, or port 8443 for an encrypted connection. This is the HTTP port, not the native one (9000 or 9440).

- Don't give the login a `readonly` profile: Datalyst sets read-only mode and a time limit itself, with each query.
- Tables such as `ReplacingMergeTree` are read with `final`, so only the newest version of each row counts. This is slower on big tables with many old rows.
- Tables that read a queue (Kafka, RabbitMQ, NATS, S3Queue) are left out, because reading them removes messages.
- ClickHouse Cloud uses the same connector but isn't part of the automatic tests.

## MongoDB

```javascript
use sales
db.createUser({ user: "datalyst_ro", pwd: "<password>", roles: [{ role: "read", db: "sales" }] })
```

Address: `mongodb://datalyst_ro:<password>@host:27017/sales`

- If the user was created in another database, add `?authSource=admin`.
- For a replica set, list the servers or add `?replicaSet=rs0`. To keep load off the primary, add `?readPreference=secondaryPreferred`.
- Atlas addresses (`mongodb+srv://...`) work with the database name added after the host. Atlas isn't part of the automatic tests.
- Fields are learned from the 200 oldest and 200 newest documents of each collection. Nested fields appear as `address.city`.

## SQLite on the server

A SQLite file can be uploaded as a copy (see [Files](using.md#files)). To ask about a live file, make its folder visible to the API and the worker:

```yaml
# deploy/compose.override.yaml
services:
  api:
    environment:
      DATALYST_SQLITE_DIR: /data/sqlite
    volumes:
      - /srv/myapp/data:/data/sqlite:ro
  worker:
    environment:
      DATALYST_SQLITE_DIR: /data/sqlite
    volumes:
      - /srv/myapp/data:/data/sqlite:ro
```

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml up -d
```

Then add it as **SQLite file on the server**, or as `sqlite:///shop.db`.

- Admins can add any file in that folder, and nothing outside it.
- The container's `datalyst` user must be able to read the file. Keep the mount read-only (`:ro`).
- Keep the file on a local disk. SQLite's locks don't work reliably on network drives.

## Encryption (TLS)

| Mode | Encrypted | Certificate checked |
|---|---|---|
| Default | Depends on the database (below) | Depends on the database |
| `disable` | Never | – |
| `require` | Always | No |
| `verify-ca` | Always | Signed by a trusted CA |
| `verify-full` | Always | Trusted CA and the right host name. Use this in production |

The verify modes trust the system's CAs unless you upload one. Cloud databases usually need their provider's CA, such as the [Amazon RDS bundle](https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem).

| Database | Default mode | In the address |
|---|---|---|
| PostgreSQL | Encrypts when the server offers it | `?sslmode=verify-full` |
| MySQL, MariaDB | Encrypts when the server offers it | `?ssl-mode=VERIFY_IDENTITY` |
| SQL Server | Encrypts, without checking the certificate | `?Encrypt=yes` (`Encrypt=strict` isn't supported) |
| Oracle | Not encrypted. TLS has its own port, usually 2484 | `?protocol=tcps` |
| ClickHouse | On port 8443 like `verify-full`, otherwise not encrypted | `?secure=true` |
| MongoDB | `mongodb+srv://` like `verify-full`, otherwise not encrypted | `?tls=true` |

You can also upload a client certificate and key for servers that ask for one. SQL Server doesn't support this.

## SSH tunnel

For a database behind a bastion (jump) host, enter the SSH host, port, user, and a private key or password. Enter the database's host and port as the bastion sees them.

The first test shows the fingerprint of the bastion's key. Compare it with the output of this command on the bastion:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

The key is saved with the source, and a different one is refused later. If the bastion was rebuilt, tick **Forget it** and test again.

## Cloud sign-in (IAM)

Instead of a saved password, Datalyst can ask the cloud for a short-lived token, as the machine it runs on. TLS is always on.

| Choice | Databases | Set up the database user |
|---|---|---|
| AWS IAM | RDS and Aurora PostgreSQL | `GRANT rds_iam TO datalyst_ro;` |
| AWS IAM | RDS and Aurora MySQL | `CREATE USER datalyst_ro IDENTIFIED WITH AWSAuthenticationPlugin AS 'RDS';` |
| AWS IAM | MongoDB Atlas | Add the role as an AWS IAM user in Atlas |
| Microsoft Entra ID | Azure PostgreSQL and MySQL | Create a database role for the identity |
| Microsoft Entra ID | Azure SQL | `CREATE USER [<identity>] FROM EXTERNAL PROVIDER;` then add it to `db_datareader` |
| Google Cloud IAM | Cloud SQL PostgreSQL and MySQL | Add the service account as an IAM user |

- On AWS, the role needs `rds-db:connect`. On Google Cloud, the service account needs `roles/cloudsql.instanceUser`.
- For Cloud SQL PostgreSQL, the user name is the service account's email without `.gserviceaccount.com`.
- SQL Server on RDS or Cloud SQL, Oracle and ClickHouse need a normal login.
