"""Canonical taxonomy for the organization agent.

Why this exists
---------------
The classifier used to have unrestricted authority over final folder names. It
produced ``HR/Recruiting`` on one run and ``HR/Recruitment`` on the next, split
``Legal/Contracts`` from ``Legal/Agreements``, and invented dump folders
(``Unsorted``, ``Review``, ``Uncategorized``) despite the prompt forbidding them
in as many words. A prompt is a request; this file is a constraint.

The division of responsibility is now:

    LLM        decides what a document is ABOUT
    this file  decides what that category is CALLED on disk

Configurability
---------------
``CanonicalTaxonomy`` is data, not code. A deployment with its own filing
standard replaces ``categories``/``aliases`` wholesale (or loads them from
somewhere else) and the pipeline follows. Passing an EMPTY taxonomy is
explicitly supported and restores the previous emergent behaviour, where the
model's own names are kept after normalisation -- so this can be adopted or
declined per deployment without a code change.

The built-in default below is deliberately broad and generic. It is NOT the
benchmark's label set: it covers the folder structures that recur across most
organisations, and is expected to be replaced by anyone with a real filing
standard.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Category paths the organizer is allowed to create, most specific last. Two
# levels throughout: deep trees stop helping a human find anything.
_DEFAULT_CATEGORIES: tuple[str, ...] = (
    # People
    "HR/Policies",
    "HR/Employee Records",
    "HR/Recruitment",
    "HR/Leave & Absence",
    "HR/Training",
    # Money
    "Finance/Invoices",
    "Finance/Budgets",
    "Finance/Financial Reports",
    "Finance/Expenses",
    "Finance/Payroll",
    "Finance/Tax",
    # Build
    "Engineering/Software Engineering",
    "Engineering/Machine Learning",
    "Engineering/Computer Vision",
    "Engineering/Natural Language Processing",
    "Engineering/Large Language Models",
    "Engineering/Data Engineering",
    "Engineering/Security",
    "Engineering/Technical Documentation",
    # Obligations
    "Legal/Contracts",
    "Legal/NDAs",
    "Legal/Compliance",
    "Legal/Intellectual Property",
    # Direction
    "Management/Strategy",
    "Management/Project Reports",
    "Management/Meeting Reports",
    "Management/Presentations",
    # Running the place
    "Operations/Procedures",
    "Operations/Internal Documentation",
    "Operations/Operations Reports",
    "Operations/Vendor Management",
    # Sales-side
    "Sales & Marketing/Proposals",
    "Sales & Marketing/Marketing Material",
    "Sales & Marketing/Customer Records",
    # Personal
    "Personal/Identity Documents",
    "Personal/Certificates",
    # Deliberately NOT called "Photos". Measured, not guessed: under that name
    # the model refused to file three image files whose VLM descriptions began
    # "an anime-style illustration of..." and sent them to the fallback
    # instead -- correctly, since an illustration is plainly not a photo.
    # Renaming this category and changing nothing else moved all three into it
    # on the next run. The classifier reads a category name as a definition, so
    # a name narrower than the bucket it represents silently costs coverage.
    "Personal/Images & Artwork",
)

# Alternative spellings mapped onto a canonical path. Only the cases a stemmer
# genuinely cannot reach belong here: abbreviations ("CV" -> "Computer Vision")
# and true synonyms ("Agreements" -> "Contracts"). Plurals, casing and
# punctuation are already handled by domain/taxonomy.comparison_key, so listing
# them here would be redundant noise.
#
# Keys are matched case-insensitively against BOTH the full proposed path and
# its individual segments, so "Recruiting" and "HR/Recruiting" both resolve.
_DEFAULT_ALIASES: dict[str, str] = {
    # HR
    "recruiting": "HR/Recruitment",
    "hiring": "HR/Recruitment",
    "talent acquisition": "HR/Recruitment",
    "cvs": "HR/Recruitment",
    "resumes": "HR/Recruitment",
    "job descriptions": "HR/Recruitment",
    "people operations": "HR/Policies",
    "human resources": "HR/Policies",
    "onboarding": "HR/Employee Records",
    "personnel": "HR/Employee Records",
    "leave": "HR/Leave & Absence",
    "absence": "HR/Leave & Absence",
    "holiday": "HR/Leave & Absence",
    # Finance
    "bills": "Finance/Invoices",
    "receipts": "Finance/Invoices",
    "billing": "Finance/Invoices",
    "accounts payable": "Finance/Invoices",
    "capital expenditure": "Finance/Budgets",
    "capex": "Finance/Budgets",
    "financial statements": "Finance/Financial Reports",
    "accounting": "Finance/Financial Reports",
    "reimbursements": "Finance/Expenses",
    "travel expenses": "Finance/Expenses",
    # Engineering — the abbreviation cases a stemmer provably cannot resolve
    "cv": "Engineering/Computer Vision",
    "vision": "Engineering/Computer Vision",
    "image processing": "Engineering/Computer Vision",
    "ocr": "Engineering/Computer Vision",
    "nlp": "Engineering/Natural Language Processing",
    "text processing": "Engineering/Natural Language Processing",
    "llm": "Engineering/Large Language Models",
    "llms": "Engineering/Large Language Models",
    "genai": "Engineering/Large Language Models",
    "generative ai": "Engineering/Large Language Models",
    "rag": "Engineering/Large Language Models",
    "ml": "Engineering/Machine Learning",
    "deep learning": "Engineering/Machine Learning",
    "data science": "Engineering/Machine Learning",
    "ai": "Engineering/Machine Learning",
    "artificial intelligence": "Engineering/Machine Learning",
    "software": "Engineering/Software Engineering",
    "development": "Engineering/Software Engineering",
    "devops": "Engineering/Software Engineering",
    "infrastructure": "Engineering/Software Engineering",
    "deployment": "Engineering/Software Engineering",
    "architecture": "Engineering/Software Engineering",
    "api": "Engineering/Technical Documentation",
    "documentation": "Engineering/Technical Documentation",
    "runbooks": "Engineering/Technical Documentation",
    "data": "Engineering/Data Engineering",
    "databases": "Engineering/Data Engineering",
    "cybersecurity": "Engineering/Security",
    "infosec": "Engineering/Security",
    # Legal
    "agreements": "Legal/Contracts",
    "msa": "Legal/Contracts",
    "sla": "Legal/Contracts",
    "service level agreements": "Legal/Contracts",
    "nda": "Legal/NDAs",
    "non disclosure": "Legal/NDAs",
    "confidentiality": "Legal/NDAs",
    "privacy": "Legal/Compliance",
    "data protection": "Legal/Compliance",
    "gdpr": "Legal/Compliance",
    "regulatory": "Legal/Compliance",
    "security compliance": "Legal/Compliance",
    "patents": "Legal/Intellectual Property",
    "trademarks": "Legal/Intellectual Property",
    # Management
    "board": "Management/Presentations",
    "decks": "Management/Presentations",
    "slides": "Management/Presentations",
    "minutes": "Management/Meeting Reports",
    "meeting notes": "Management/Meeting Reports",
    "status reports": "Management/Project Reports",
    "projects": "Management/Project Reports",
    "programme": "Management/Project Reports",
    "market positioning": "Management/Strategy",
    "roadmap": "Management/Strategy",
    "business": "Management/Strategy",
    # Operations
    "sop": "Operations/Procedures",
    "standard operating procedures": "Operations/Procedures",
    "change management": "Operations/Procedures",
    "incident management": "Operations/Procedures",
    "wiki": "Operations/Internal Documentation",
    "handbooks": "Operations/Internal Documentation",
    "service availability": "Operations/Operations Reports",
    "capacity planning": "Operations/Operations Reports",
    "vendors": "Operations/Vendor Management",
    "suppliers": "Operations/Vendor Management",
    "procurement": "Operations/Vendor Management",
    # Sales & marketing
    "proposals": "Sales & Marketing/Proposals",
    "rfp": "Sales & Marketing/Proposals",
    "quotes": "Sales & Marketing/Proposals",
    "marketing": "Sales & Marketing/Marketing Material",
    "campaigns": "Sales & Marketing/Marketing Material",
    "crm": "Sales & Marketing/Customer Records",
    "customers": "Sales & Marketing/Customer Records",
    # Personal
    "ids": "Personal/Identity Documents",
    "id": "Personal/Identity Documents",
    "passport": "Personal/Identity Documents",
    "identity": "Personal/Identity Documents",
    "certificates": "Personal/Certificates",
    "diplomas": "Personal/Certificates",
    "qualifications": "Personal/Certificates",
    "images": "Personal/Images & Artwork",
    "pictures": "Personal/Images & Artwork",
    # Standalone image files are described by the VLM at index time, and it
    # describes what it sees: "an anime-style illustration of...", "a
    # comic-style illustration of...". The model then proposes a category in
    # that vocabulary, which matched nothing and sent real, clearly personal
    # images to the fallback. Photos is the personal-image bucket, so these
    # belong to it -- an illustration of a person is not a different filing
    # problem from a photograph of one.
    "photos": "Personal/Images & Artwork",
    "photographs": "Personal/Images & Artwork",
    "illustrations": "Personal/Images & Artwork",
    "illustration": "Personal/Images & Artwork",
    "artwork": "Personal/Images & Artwork",
    "art": "Personal/Images & Artwork",
    "drawings": "Personal/Images & Artwork",
    "graphics": "Personal/Images & Artwork",
    "screenshots": "Personal/Images & Artwork",
    "media": "Personal/Images & Artwork",
    # Diagrams and infographics are usually explaining a subject rather than
    # being personal, so they go to documentation rather than to Photos.
    "diagrams": "Engineering/Technical Documentation",
    "infographics": "Engineering/Technical Documentation",
}

# Names the model reaches for when it has nothing to say. They are not
# categories, and letting one through produces a folder whose only meaning is
# "the classifier gave up" -- which the review lane already communicates,
# without creating a directory for it.
GENERIC_NAMES: frozenset[str] = frozenset({
    "misc", "miscellaneous", "other", "others", "unsorted", "uncategorized",
    "uncategorised", "unknown", "review", "general", "various", "temp", "tmp",
    "stuff", "files", "documents", "docs", "folder", "new folder", "untitled",
    "to sort", "to review", "unfiled", "assorted",
})


@dataclass(frozen=True)
class CanonicalTaxonomy:
    """The folder names the organizer is permitted to create.

    ``enabled`` is derived rather than configured: an empty ``categories``
    tuple means "no canonical taxonomy", which restores the emergent behaviour
    where the model's own (normalised) names are used. That makes adopting or
    declining this layer a data decision, not a code change.
    """

    categories: tuple[str, ...] = _DEFAULT_CATEGORIES
    aliases: dict[str, str] = field(default_factory=lambda: dict(_DEFAULT_ALIASES))

    # Where a file goes when its proposed category matches nothing canonical.
    # A single, named, predictable destination beats whatever the model would
    # otherwise have invented -- and unlike an invented folder, the user learns
    # its meaning once.
    fallback_category: str = "Unclassified"

    # How close a proposed name must be to a canonical one to snap to it, as a
    # fraction of matching stemmed tokens. 0.5 means "at least half the
    # meaningful words agree". Below this, the proposal is treated as a genuine
    # miss and routed to the fallback rather than forced into the nearest
    # category, because a confident wrong filing is worse than an honest
    # unclassified one.
    match_threshold: float = 0.5

    @property
    def enabled(self) -> bool:
        return bool(self.categories)


def default_taxonomy() -> CanonicalTaxonomy:
    return CanonicalTaxonomy()


def emergent_taxonomy() -> CanonicalTaxonomy:
    """No canonical constraint: keep the model's own normalised names.

    The pre-existing behaviour, kept as a named, supported option rather than
    something a deployment has to reconstruct by passing an empty tuple.
    """
    return CanonicalTaxonomy(categories=(), aliases={})
