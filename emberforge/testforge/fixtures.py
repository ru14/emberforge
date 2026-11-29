"""Test users every generated API must accept, shared by the scenario generator and CodeForge.

These are test tokens, not secrets: they exist only inside generated sandbox apps.
"""

TEST_USERS = {"alice": "test-token-alice", "bob": "test-token-bob"}
# Generated apps accept any "test-token-<name>" as user <name>, so each scenario can use its own
# users and never see another scenario's data. Anything else is not a valid token.
TOKEN_PREFIX = "test-token-"
TOKEN_NAME_PATTERN = r"^[a-z0-9-]{1,40}$"
INVALID_TOKEN = "not-a-test-token"


def bearer(user: str) -> str:
    return f"Bearer {TEST_USERS[user]}"
