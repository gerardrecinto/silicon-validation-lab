"""Result signature. Standard library only, shared by the server and the agent."""
import hashlib
import hmac


def sign(key, run_id, token, body):
    """HMAC over the exact bytes the agent sends, bound to the run and its lease."""
    return hmac.new(key.encode(), f"{run_id}:{token}:".encode() + body, hashlib.sha256).hexdigest()
