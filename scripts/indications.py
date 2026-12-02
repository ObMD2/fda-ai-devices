"""Extract the Indications for Use statement from an FDA decision PDF's text."""
import re

def extract(text):
    t = text.replace('\r', '')
    pats = [
        r'Indications for Use \(Describe\)(.*?)(?:Type of Use|Prescription Use|Over-The-Counter Use|CONTINUE ON A SEPARATE)',
        r'(?:^|\n)\s*(?:[IVX]+\.|\d+\.)?\s*Indications? for Use(?: Statement)?\s*:?\s*\n(.*?)(?:\n\s*\n\s*(?:[IVX]+\.|\d+\.|[A-Z][A-Za-z ]{3,40}:?\s*\n)|Type of Use)',
        r'Intended Use(?: */ *Indications? for Use)?\s*:?\s*\n(.*?)\n\s*\n',
    ]
    for p in pats:
        for m in re.finditer(p, t, re.S | re.I):
            s = re.sub(r'\s+', ' ', m.group(1)).strip(' :.-')
            s = re.sub(r'^\(?Describe\)?\s*', '', s)
            # drop running page headers such as "Page 2 of 13 Agada-Medical Auto-Seg: 510(k) Summary - K253628"
            s = re.sub(r'Page \d+ of \d+[^.]{0,120}?(?:K\d{6}|DEN\d{6}|P\d{6})\s*', '', s)
            s = re.sub(r'\b(?:K\d{6}|DEN\d{6})\s+Page \d+ of \d+\s*', '', s)
            if 60 <= len(s) <= 4000 and 'Paperwork Reduction' not in s:
                return s + ('' if s.endswith('.') else '.')
    return None
