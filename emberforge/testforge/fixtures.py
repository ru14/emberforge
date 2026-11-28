"""Test users every generated API must accept, shared by the scenario generator and CodeForge.

These are fixed test tokens, not secrets: they exist only inside generated sandbox apps.
"""

TEST_USERS = {"alice": "test-token-alice", "bob": "test-token-bob"}
INVALID_TOKEN = "test-token-invalid"


def bearer(user: str) -> str:
    return f"Bearer {TEST_USERS[user]}"
