"""
Offline document type classification.

Usage: python scripts/generate_types.py [--method heuristic|ai]

This script will iterate over documents and set the `doc_type` and `type_source` fields.
- `heuristic` uses simple filename and content regex rules
- `ai` uses the AI `call_ai_summary` helper to assign a short categorical type (requires OPENAI_API_KEY)
"""
import sqlite3
import time
import argparse
from pathlib import Path
import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import DB_PATH
from app import call_ai_summary, get_openai_key, openai

BATCH_COMMIT = 10

HEURISTIC_PATTERNS = [
    (r'\binvoice\b', 'invoice'),
    (r'\binvoic\b', 'invoice'),
    (r'\bcontract\b', 'contract'),
    (r'\bagreement\b', 'contract'),
    (r'\bletter\b', 'letter'),
    (r'\breport\b', 'report'),
    (r'\bmemorandum\b', 'memo'),
    (r'\bpress release\b', 'press release'),
    (r'\bpetition\b', 'petition'),
    (r'\bopinion\b', 'opinion'),
    (r'\bdocket\b', 'docket'),
    (r'\bcourt\b', 'court'),
]

# Additional quick email detection: presence of common headers or email-address patterns
EMAIL_PATTERNS = [r'^from:\s*', r'^to:\s*', r'^subject:\s*', r'@']

AI_PROMPT_TEMPLATE = (
    "Provide a single short category (one to three words) that best describes the type of the following document (examples: invoice, contract, letter, report). "
    "Return only the category text without punctuation or commentary.\n\nDocument:\n"
)


def heuristic_type(text, filename):
    txt = (filename + " " + (text or "")).lower()
    import re
    # Check email patterns first (headers or addresses)
    for p in EMAIL_PATTERNS:
        if re.search(p, txt, re.IGNORECASE | re.MULTILINE):
            return 'email'

    for pattern, label in HEURISTIC_PATTERNS:
        if re.search(pattern, txt):
            return label
    # If we find 'court' mentioned in content return 'court' (redundant but explicit)
    if re.search(r'\bcourt\b', txt):
        return 'court'

    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--method", choices=["heuristic", "ai"], default="heuristic", help="Classification method to use")
    parser.add_argument("--fallback-ai", action="store_true", help="Fallback to AI for documents that remain unknown after heuristic checks (requires OPENAI_API_KEY).")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute("SELECT id, filename, content, doc_type FROM documents ORDER BY id")
    rows = cur.fetchall()
    total = len(rows)
    if total == 0:
        print("No documents found in DB.")
        return

    print(f"Classifying types for {total} documents using method={args.method} (fallback_ai={args.fallback_ai})...")

    # Quick validation for AI method or fallback
    if args.method == "ai" or args.fallback_ai:
        key = get_openai_key()
        if not key:
            if args.method == "ai":
                print("OpenAI API key not found. Set OPENAI_API_KEY as an environment variable or in Streamlit secrets.")
                return
            else:
                # fallback-ai requested but no key: will skip fallback
                key = None
        if openai is None and args.method == "ai":
            print("openai package not installed. Add 'openai' to requirements.txt and install it (e.g., `python -m pip install openai`).")
            return

    idx = 0
    for doc_id, filename, content, existing_type in rows:
        idx += 1
        try:
            # Skip if a non-unknown type already exists (unless forced)
            if existing_type and existing_type.strip() and existing_type.lower() != 'unknown' and not args.fallback_ai and not args.method == 'ai' and not args.fallback_ai:
                print(f"[{idx}/{total}] Skipping {filename} (already has type: {existing_type})")
                continue
            # If existing type is 'unknown' we allow reclassification when fallback_ai is enabled or method=ai
            if existing_type and existing_type.strip() and existing_type.lower() == 'unknown' and args.fallback_ai is False and args.method != 'ai':
                print(f"[{idx}/{total}] Skipping {filename} (already unknown and no fallback requested)")
                continue

            label = None
            source = None

            if args.method == "heuristic":
                label = heuristic_type(content, filename)
                source = "heuristic"

            elif args.method == "ai":
                prompt = AI_PROMPT_TEMPLATE + (content[:6000] if content else "")
                label = call_ai_summary(prompt, model="gpt-3.5-turbo")
                label = " ".join(label.strip().split())
                if len(label.split()) > 3:
                    label = " ".join(label.split()[:3]) + "..."
                source = "ai"

            # If heuristic produced nothing and fallback requested, try AI
            if (not label or label.lower() == 'unknown') and args.fallback_ai:
                try:
                    prompt = AI_PROMPT_TEMPLATE + (content[:6000] if content else "")
                    label_ai = call_ai_summary(prompt, model="gpt-3.5-turbo")
                    label_ai = " ".join(label_ai.strip().split())
                    if label_ai:
                        label = label_ai
                        source = "ai-fallback"
                except Exception:
                    pass

            if not label:
                label = "unknown"
                if not source:
                    source = "heuristic"

            label = label.strip()
            cur.execute("UPDATE documents SET doc_type=?, type_source=? WHERE id=?", (label, source, doc_id))
            if idx % BATCH_COMMIT == 0:
                conn.commit()
            print(f"[{idx}/{total}] {filename} -> {label} (source={source})")
        except Exception as e:
            print(f"[{idx}/{total}] Failed to classify {filename}: {e}")
        time.sleep(0.05)

    conn.commit()
    conn.close()
    print("Done.")


if __name__ == '__main__':
    main()
