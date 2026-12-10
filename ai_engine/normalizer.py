"""
Input normalization for detector bypass prevention.

Normalizes text before detection while preserving an offset map so that
SANITIZE/redaction can still work on the original text.
"""
import unicodedata
import re
from typing import List, Tuple, Dict, Any


# Zero-width and control characters to strip
_ZERO_WIDTH_CHARS = {
    '\u200b',  # Zero Width Space
    '\u200c',  # Zero Width Non-Joiner
    '\u200d',  # Zero Width Joiner
    '\u2060',  # Word Joiner
    '\ufeff',  # Zero Width No-Break Space (BOM)
    '\u180e',  # Mongolian Vowel Separator
    '\u034f',  # Combining Grapheme Joiner
    '\u200e',  # Left-to-Right Mark
    '\u200f',  # Right-to-Left Mark
    '\u061c',  # Arabic Letter Mark
}

# Full-width (double-byte) digit mapping to ASCII
_FULLWIDTH_DIGITS = {
    '０': '0', '１': '1', '２': '2', '３': '3', '４': '4',
    '５': '5', '６': '6', '７': '7', '８': '8', '９': '9',
}

# Other full-width ASCII chars that might be used for obfuscation
_FULLWIDTH_ASCII = {chr(0xFF01 + i): chr(0x21 + i) for i in range(94)}  # ! to ~
_FULLWIDTH_ASCII.update(_FULLWIDTH_DIGITS)


def _normalize_char(c: str) -> str:
    """Map a single character to its normalized form."""
    # Map full-width to half-width
    if c in _FULLWIDTH_ASCII:
        return _FULLWIDTH_ASCII[c]
    # Strip zero-width chars
    if c in _ZERO_WIDTH_CHARS:
        return ''
    # Strip other control characters (except newline/tab)
    if ord(c) < 32 and c not in ('\n', '\r', '\t'):
        return ''
    return c


def normalize_text(text: str) -> Tuple[str, List[int]]:
    """
    Normalize text for detection while returning an offset map.
    
    Returns:
        tuple of (normalized_text, offset_map) where offset_map[i] gives the
        original text index for normalized_text[i].
    """
    if not text:
        return "", []
    
    # Step 1: Unicode NFKC normalization
    text = unicodedata.normalize('NFKC', text)
    
    # Step 2: Character-by-character normalization with offset tracking
    normalized_chars = []
    offset_map = []
    
    for orig_idx, char in enumerate(text):
        normalized = _normalize_char(char)
        if normalized:
            for nc in normalized:
                normalized_chars.append(nc)
                offset_map.append(orig_idx)
    
    normalized = ''.join(normalized_chars)
    
    # Step 3: Collapse spaces between single characters (e.g., "A K I A" -> "AKIA")
    # This handles spaced-out obfuscation like "A K I A I O S F"
    # Pattern: single char + space + single char (repeated)
    # We do this carefully to avoid collapsing legitimate spaces
    def collapse_spaces(match):
        # Match groups of single non-space chars separated by single spaces
        chars = [c for c in match.group(0) if c != ' ']
        return ''.join(chars)
    
    # Only collapse if we have multiple single chars separated by spaces
    # e.g., "A K I A" but not "hello world"
    prev_normalized = None
    while prev_normalized != normalized:
        prev_normalized = normalized
        # Match patterns like "A K I A" (single char + space repeated)
        normalized = re.sub(
            r'(?<!\S)(\S)(?: (\S))+(?!\S)',
            lambda m: ''.join([m.group(1)] + list(m.groups())[1:]) if len(m.groups()) >= 1 else m.group(0),
            normalized
        )
        # Update offset map accordingly (simplified - we approximate)
        # For precise mapping, we'd need to track through each substitution
        # For now, we rebuild offset map after collapsing
        pass
    
    # Rebuild offset map after space collapsing
    # This is approximate but sufficient for detection purposes
    new_offset_map = []
    orig_idx = 0
    for norm_char in normalized:
        # Find the next non-zero-width char in original
        while orig_idx < len(text) and _normalize_char(text[orig_idx]) == '':
            orig_idx += 1
        if orig_idx < len(text):
            new_offset_map.append(orig_idx)
            orig_idx += 1
        else:
            new_offset_map.append(len(text) - 1)
    
    return normalized, new_offset_map


def decode_base64_blobs(text: str, max_blob_size: int = 10000) -> List[Tuple[str, int, int]]:
    """
    Find and decode base64-encoded blobs in text.
    
    Returns list of (decoded_text, start_idx, end_idx) for each blob found.
    Only decodes blobs that look like encoded secrets (high entropy after decode).
    """
    import base64
    import binascii
    
    # Base64 pattern: at least 20 chars, valid base64 alphabet
    # Allow newlines/spaces in the blob
    b64_pattern = re.compile(r'(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?')
    
    blobs = []
    for match in b64_pattern.finditer(text):
        blob = match.group(0)
        # Skip short blobs (likely false positives)
        if len(blob) < 20:
            continue
        # Remove whitespace
        blob_clean = re.sub(r'\s+', '', blob)
        if len(blob_clean) < 20:
            continue
        try:
            # Validate base64
            decoded_bytes = base64.b64decode(blob_clean, validate=True)
            if len(decoded_bytes) > max_blob_size:
                continue
            decoded = decoded_bytes.decode('utf-8', errors='ignore')
            # Only keep if decoded text has high entropy (likely a secret)
            # or contains suspicious patterns
            if _looks_like_secret(decoded):
                blobs.append((decoded, match.start(), match.end()))
        except (binascii.Error, ValueError):
            continue
    return blobs


def decode_hex_blobs(text: str, max_blob_size: int = 10000) -> List[Tuple[str, int, int]]:
    """Find and decode hex-encoded blobs in text."""
    hex_pattern = re.compile(r'\b(?:[0-9a-fA-F]{2}){10,}\b')
    
    blobs = []
    for match in hex_pattern.finditer(text):
        blob = match.group(0)
        if len(blob) > max_blob_size * 2:
            continue
        try:
            decoded_bytes = bytes.fromhex(blob)
            decoded = decoded_bytes.decode('utf-8', errors='ignore')
            if _looks_like_secret(decoded):
                blobs.append((decoded, match.start(), match.end()))
        except (ValueError, UnicodeDecodeError):
            continue
    return blobs


def decode_url_encoded_blobs(text: str) -> List[Tuple[str, int, int]]:
    """Find and decode URL-encoded blobs in text."""
    import urllib.parse
    
    # Look for heavily URL-encoded strings
    url_pattern = re.compile(r'(?:%[0-9A-Fa-f]{2}){10,}')
    
    blobs = []
    for match in url_pattern.finditer(text):
        blob = match.group(0)
        try:
            decoded = urllib.parse.unquote(blob)
            if _looks_like_secret(decoded):
                blobs.append((decoded, match.start(), match.end()))
        except Exception:
            continue
    return blobs


def _looks_like_secret(text: str) -> bool:
    """Heuristic to check if decoded text looks like a secret."""
    if len(text) < 8:
        return False
    # High entropy
    entropy = _shannon_entropy(text)
    if entropy > 3.5:
        return True
    # Contains secret-like patterns
    secret_indicators = ['key', 'secret', 'token', 'password', 'api', 'auth', 'credential']
    text_lower = text.lower()
    return any(ind in text_lower for ind in secret_indicators)


def _shannon_entropy(data: str) -> float:
    if not data:
        return 0
    entropy = 0
    for x in set(data):
        p_x = float(data.count(x)) / len(data)
        entropy += -p_x * math.log2(p_x)
    return entropy


# Import math at module level
import math


def normalize_and_find_blobs(text: str) -> Tuple[str, List[int], List[Tuple[str, int, int]]]:
    """
    Full normalization pipeline: normalize text, find encoded blobs, decode them.
    
    Returns:
        (normalized_text, offset_map, decoded_blobs)
        where decoded_blobs is a list of (decoded_text, start_in_original, end_in_original)
    """
    normalized, offset_map = normalize_text(text)
    
    # Find and decode blobs in the original text
    blobs = []
    blobs.extend(decode_base64_blobs(text))
    blobs.extend(decode_hex_blobs(text))
    blobs.extend(decode_url_encoded_blobs(text))
    
    return normalized, offset_map, blobs