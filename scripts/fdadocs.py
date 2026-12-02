"""Links to a device's FDA records. The tool links to FDA documents; it does not download them."""


def database_url(sub):
    """The device's own FDA database record, which links to its decision summary."""
    if sub.startswith('K'):
        return f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfpmn/pmn.cfm?ID={sub}"
    if sub.startswith('DEN'):
        return f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfpmn/denovo.cfm?ID={sub}"
    if sub.startswith('P'):
        base, _, supp = sub.partition('/')
        return f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfpma/pma.cfm?id={base}{supp}"
    return None


def summary_pdf_url(sub):
    """Most likely address of the public decision summary PDF (opened by the reader, not fetched here)."""
    if sub.startswith('K'):
        return f"https://www.accessdata.fda.gov/cdrh_docs/pdf{int(sub[1:3])}/{sub}.pdf"
    if sub.startswith('DEN'):
        return f"https://www.accessdata.fda.gov/cdrh_docs/reviews/{sub}.pdf"
    if sub.startswith('P'):
        base, _, supp = sub.partition('/')
        return f"https://www.accessdata.fda.gov/cdrh_docs/pdf{int(base[1:3])}/{base}{supp}B.pdf"
    return None
