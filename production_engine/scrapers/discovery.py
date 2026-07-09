"""
production_engine/scrapers/discovery.py
========================================
Contact Page Discovery Service.

Parses homepage links using BeautifulSoup to find potential about/contact subpages.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from typing import List, Set

CONTACT_KEYWORDS = re.compile(
    r"(contact|about|team|support|reach|get-in-touch|info|help|office|location|meet-us)",
    re.IGNORECASE
)


class ContactPageDiscovery:
    """
    Parses homepage content to find URLs of potential contact/about pages.
    """

    @staticmethod
    def discover_pages(homepage_url: str, html: str) -> List[str]:
        """
        Scans HTML links for potential contact page URLs.
        Returns:
            List of absolute URLs matching contact keywords.
        """
        candidates: Set[str] = set()
        candidates.add(homepage_url)  # Always scan the homepage itself

        try:
            soup = BeautifulSoup(html, "lxml")
            parsed_home = urlparse(homepage_url)
            base_domain = parsed_home.netloc.lower()

            for link in soup.find_all("a", href=True):
                href = link["href"].strip()
                link_text = link.get_text().strip()

                # Score matches based on href keywords or text keywords
                if CONTACT_KEYWORDS.search(href) or CONTACT_KEYWORDS.search(link_text):
                    absolute_url = urljoin(homepage_url, href)
                    parsed_candidate = urlparse(absolute_url)

                    # Ensure the candidate belongs to the same domain to avoid off-site loops
                    cand_domain = parsed_candidate.netloc.lower()
                    if cand_domain == base_domain or cand_domain.endswith("." + base_domain):
                        # Clean fragments/queries
                        clean_url = f"{parsed_candidate.scheme}://{parsed_candidate.netloc}{parsed_candidate.path}"
                        candidates.add(clean_url)

        except Exception:
            pass

        # Return up to top 3 discovery targets (homepage + 2 most specific matches)
        # Order by length (shorter paths first like '/about' or '/contact')
        sorted_candidates = sorted(list(candidates), key=len)
        return sorted_candidates[:4]
