import hashlib
import json
from typing import Any, Callable
from functools import wraps
from cachetools import TTLCache

# Simple in-memory fallback for local development.
# In a real environment, this should wrap Redis operations.
_local_cache = TTLCache(maxsize=10000, ttl=3600)

# Short TTL caches for frequently changing admin data
_policy_cache = TTLCache(maxsize=100, ttl=10)  # 10 seconds
_risk_weights_cache = TTLCache(maxsize=100, ttl=10)  # 10 seconds

def serialize_for_cache(obj):
    if hasattr(obj, '__table__'): # Identifies a SQLAlchemy model
        return f"{obj.__class__.__name__}:{getattr(obj, 'id', None)}"
    return str(obj)

def generate_cache_key(prefix: str, *args, **kwargs) -> str:
    """Generate a consistent hash key for the given arguments."""
    # Convert args/kwargs to a JSON string. Sort keys for consistency.
    try:
        payload = json.dumps({"args": args, "kwargs": kwargs}, sort_keys=True, default=serialize_for_cache)
        hash_val = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return f"{prefix}:{hash_val}"
    except TypeError:
        # Fallback if args contain non-serializable objects
        return None

def cached(prefix: str, ttl_seconds: int = 3600):
    """
    Decorator to cache the result of a synchronous or asynchronous function.
    """
    def decorator(func: Callable):
        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            # Extract simple primitives for hashing to avoid hashing full objects
            # For LocalMLService, args[1] is typically the text content.
            # For PolicyEvaluator, we might have to pass specific primitives.
            cache_key = generate_cache_key(prefix, *args[1:], **kwargs)
            
            if cache_key and cache_key in _local_cache:
                return _local_cache[cache_key]
                
            result = func(*args, **kwargs)
            if cache_key:
                _local_cache[cache_key] = result
            return result
        return sync_wrapper
    return decorator


def invalidate_policy_cache():
    """Invalidate policy and risk weights caches on admin changes."""
    _policy_cache.clear()
    _risk_weights_cache.clear()


def get_cached_policies(db, cache_key: str = "all_policies"):
    """Get policies with short TTL caching."""
    if cache_key in _policy_cache:
        return _policy_cache[cache_key]
    
    from database.models import Policy
    policies = db.query(Policy).order_by(Policy.priority.asc()).all()
    _policy_cache[cache_key] = policies
    return policies


def get_cached_risk_weights(db, cache_key: str = "risk_weights"):
    """Get risk weights with short TTL caching."""
    if cache_key in _risk_weights_cache:
        return _risk_weights_cache[cache_key]
    
    from core.risk_settings import get_risk_weights
    weights = get_risk_weights(db)
    _risk_weights_cache[cache_key] = weights
    return weights
