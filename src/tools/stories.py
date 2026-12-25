"""Story identity and near-duplicate headline detection shared by every report."""
import difflib
import hashlib
import re


def make_id(item: dict) -> str:
    return hashlib.sha256(item['url'].encode('utf-8')).hexdigest()[:22]


def similar_headline(first: str, second: str) -> bool:
    """Collapse obvious same-topic headline variants without losing new versions."""
    a = re.findall(r'[a-z0-9]+', first.casefold())
    b = re.findall(r'[a-z0-9]+', second.casefold())
    if not a or not b:
        return False
    if [x for x in a if x.isdecimal()] != [x for x in b if x.isdecimal()]:
        return False
    if difflib.SequenceMatcher(None, ' '.join(a), ' '.join(b)).ratio() > 0.80:
        return True
    shorter, longer = sorted((a, b), key=len)
    return (len(shorter) >= 3 and len(' '.join(shorter)) >= 14
            and longer[:len(shorter)] == shorter)
