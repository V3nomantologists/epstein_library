"""
Offline label generation script.

Usage: python scripts/generate_labels.py

This script will iterate over documents with empty `ai_label` and generate a short label
by calling the app's `call_ai_summary` wrapper. Requires a valid OPENAI_API_KEY (env or
`.streamlit/secrets.toml`) and the `openai` package installed.
"""
import sqlite3
import time
from pathlib import Path
import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))
from config.settings import DB_PATH

# Import the AI helper from app (app is import-safe for helpers)
from app import call_ai_summary, get_openai_key, openai

PROMPT_TEMPLATE = (
    "Provide a single short phrase (no more than 8 words) that describes the main topic of the following document. "
    "Be concise and use plain text; do not include punctuation at the ends.\n\nDocument:\n"
)

BATCH_COMMIT = 10


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--doc-type", dest="doc_type", help="Only generate labels for this doc_type (e.g., 'email')")
    parser.add_argument("--force", action="store_true", help="Force regeneration of labels even if ai_label exists")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    if args.force:
        if args.doc_type:
            cur.execute("SELECT id, filename FROM documents WHERE doc_type = ? ORDER BY id", (args.doc_type,))
        else:
            cur.execute("SELECT id, filename FROM documents ORDER BY id")
    else:
        if args.doc_type:
            cur.execute("SELECT id, filename FROM documents WHERE (ai_label IS NULL OR trim(ai_label) = '') AND doc_type = ? ORDER BY id", (args.doc_type,))
        else:
            cur.execute("SELECT id, filename FROM documents WHERE ai_label IS NULL OR trim(ai_label) = '' ORDER BY id")

    rows = cur.fetchall()
    total = len(rows)
    if total == 0:
        print("No documents without labels found. Nothing to do.")
        return

    # Validate OpenAI availability before attempting to label documents
    key = get_openai_key()
    if not key:
        print("OpenAI API key not found. Set OPENAI_API_KEY as an environment variable or in Streamlit secrets (streamlit/secrets.toml).")
        return
    if openai is None:
        print("openai package not installed. Add 'openai' to requirements.txt and install it (e.g., `python -m pip install openai`).")
        return

    print(f"Generating labels for {total} documents...")
    idx = 0
    for doc_id, filename in rows:
        idx += 1
        try:
            # Fetch content and doc_type so we can generate specialized email labels
            cur.execute("SELECT content, doc_type FROM documents WHERE id=?", (doc_id,))
            row = cur.fetchone()
            content = row[0] if row else ""
            doc_type = row[1] if row and len(row) > 1 else None

            # If this looks like an email, prompt for a specific format: "Email about <topic> between <A> and <B>"
            if doc_type == 'email':
                import re

                def extract_participants(text):
                    sender = None
                    recipient = None
                    if not text:
                        return sender, recipient

                    # Check top-of-document header block for From/To/Cc/Sent
                    for line in text.split('\n')[:200]:
                        m = re.match(r'(?i)^from:\s*(.+)$', line)
                        if m and not sender:
                            sender = m.group(1).strip()
                            continue
                        m = re.match(r'(?i)^to:\s*(.+)$', line)
                        if m and not recipient:
                            recipient = m.group(1).split(',')[0].strip()
                            continue
                        m = re.match(r'(?i)^cc:\s*(.+)$', line)
                        if m and not recipient:
                            recipient = m.group(1).split(',')[0].strip()
                            continue
                        m = re.match(r'(?i)^sent:\s*(.+)$', line)
                        if m and not sender:
                            a = re.search(r'[\w\.-]+@[\w\.-]+', m.group(1))
                            if a:
                                sender = a.group(0)

                    # Reply-style lines: "On DATE, Name <email> wrote:"
                    m = re.search(r'(?i)On\s.+?,\s*(.+?)\s*(?:<[^>]+>)?\s*wrote:', text)
                    if m and not sender:
                        sender = m.group(1).strip()

                    # Fallback: first email address
                    if not sender:
                        m3 = re.search(r'[\w\.-]+@[\w\.-]+', text)
                        if m3:
                            sender = m3.group(0)

                    if not recipient:
                        m2 = re.search(r'(?i)\bto:\s*(.+)', text)
                        if m2:
                            recipient = m2.group(1).split(',')[0].strip()

                    # Clean 'Name <email>' into 'Name'
                    if sender:
                        m = re.match(r'(?P<name>.+?)\s*<[^>]+>', sender)
                        if m:
                            sender = m.group('name').strip()
                    if recipient:
                        m = re.match(r'(?P<name>.+?)\s*<[^>]+>', recipient)
                        if m:
                            recipient = m.group('name').strip()
                    return sender, recipient

                sender, recipient = extract_participants(content)
                participants_fragment = None
                if sender and recipient:
                    participants_fragment = f"between {sender} and {recipient}"
                elif sender:
                    participants_fragment = f"between {sender}"

                # Prompt the AI to include participants if it can identify them; instruct exact phrasing
                email_prompt = (
                    "Provide a single short phrase in the exact form: 'Email about <topic>'"
                    + (f" {participants_fragment}" if participants_fragment else "")
                    + ". For <topic>, give a concise subject-like phrase (no more than 8 words) describing the main subject of the email thread. If you can, identify the sender and primary recipient and include them as 'between <sender> and <recipient>' in the phrase. Return only that phrase and do not add trailing punctuation.\n\nDocument:\n"
                    + (content[:6000] if content else "")
                )
                prompt = email_prompt
            else:
                prompt = PROMPT_TEMPLATE + (content[:6000] if content else "")

            label = call_ai_summary(prompt, model="gpt-3.5-turbo")
            label = " ".join(label.strip().split())

            # If AI didn't include participants but we detected them, append them
            if doc_type == 'email':
                try:
                    if participants_fragment and 'between' not in label.lower():
                        label = label + ' ' + participants_fragment
                except Exception:
                    pass

            # Post-process: enforce email format prefix when appropriate
            if doc_type == 'email':
                if not label.lower().startswith('email about'):
                    label = 'Email about ' + label
                if len(label.split()) > 12:
                    label = " ".join(label.split()[:12]) + "..."
            else:
                if len(label.split()) > 8:
                    label = " ".join(label.split()[:8]) + "..."

            cur.execute("UPDATE documents SET ai_label=? WHERE id=?", (label, doc_id))
            if idx % BATCH_COMMIT == 0:
                conn.commit()
            print(f"[{idx}/{total}] {filename} -> {label}")
        except Exception as e:
            print(f"[{idx}/{total}] Failed to label {filename}: {e}")
            # continue to next doc
        time.sleep(0.1)  # small throttle to avoid bursts

    conn.commit()
    conn.close()
    print("Done.")


if __name__ == '__main__':
    main()
