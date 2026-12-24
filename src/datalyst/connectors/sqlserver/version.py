from typing import NamedTuple

# SERVERPROPERTY('ProductMajorVersion') to the product name.
VERSIONS = {14: "2017", 15: "2019", 16: "2022", 17: "2025"}
# SERVERPROPERTY('EngineEdition') of the Azure services.
AZURE_EDITIONS = {5: "Azure SQL Database", 8: "Azure SQL Managed Instance"}


class ServerVersion(NamedTuple):
    major: int
    edition: int

    @property
    def product_name(self) -> str:
        if self.edition in AZURE_EDITIONS:
            return AZURE_EDITIONS[self.edition]
        if self.major in VERSIONS:
            return f"SQL Server {VERSIONS[self.major]}"
        if self.major > max(VERSIONS):
            return "SQL Server (2025 or later)"
        return "SQL Server"
