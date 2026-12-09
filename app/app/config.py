import os

# Connect through HAProxy (never a fixed node) so failover works.
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://root@localhost:26257/bank?sslmode=disable",
)
POOL_MIN = int(os.getenv("POOL_MIN", "2"))
POOL_MAX = int(os.getenv("POOL_MAX", "20"))
CONNECT_TIMEOUT = int(os.getenv("CONNECT_TIMEOUT", "5"))
