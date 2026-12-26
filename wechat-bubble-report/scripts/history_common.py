"""Shared session stop signal and exact history-title check."""
import re

class Stop(Exception):
    """Stop before moving or switching any other window."""

def check_title(title,contact):
    if not contact.strip() or any(x in contact for x in ('\n','\r','\0')):return False
    q=re.escape(contact)
    return bool(re.fullmatch(r'与\s*(?:“'+q+r'”|"'+q+r'"|「'+q+r'」|'+q+r')\s*的聊天记录(?:\s*[（(]\d+[）)])?',title.strip()))
