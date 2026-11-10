# SEO & Audit Integration Guidelines for Case Studies

This document guides the agent on how to integrate keyword planning data and Screaming Frog audit best practices into generated case studies.

---

## 1. Keyword Integration Rules

1. **Primary Keyword**:
   - Must be selected from the qualified commercial/transactional keyword shortlist (e.g. `custom software development melbourne`, `ai knowledge assistant`, `managed erp implementation`, `logistics software development`).
   - Placement:
     - In the `<title>` tag (near the front).
     - In the primary `<h1>` headline.
     - Within the first 100 words of the Introduction / Executive Summary.
     - In at least one `<h2>` subheading.
     - In the URL slug: `/case-study/<primary-keyword-slug>/`.

2. **Secondary / LSI Keywords**:
   - Select 2–3 related semantic terms from keyword clusters.
   - Naturally weave into technical solution and architecture descriptions.
   - Never force keywords where they sound awkward or violate the formal, plain-spoken brand voice.

---

## 2. Screaming Frog SEO Audit Compliance

Case study drafts must satisfy all technical health criteria identified in the Screaming Frog crawl audits:

| SEO Factor | Audit Standard | Case Study Rule |
|:---|:---|:---|
| **Title Tag** | 50–65 characters | Keep concise: `[Primary Benefit / Client] | Jaarvis Case Study` |
| **Meta Description** | 130–155 characters | Must contain the primary keyword, state the outcome, and end with a clear statement. |
| **Heading Structure** | Exactly one `<h1>` | Use single `<h1>` for page title. Use sequential `<h2>` and `<h3>` tags. Never skip heading levels. |
| **Word Count** | 800–1,500 words | Ensure sufficient technical depth and context to avoid "thin content" warnings. |
| **Internal Linking** | 2–4 contextually relevant links | Link to corresponding Jaarvis hero services: |
| | | - `/our-services/custom-software-development/` |
| | | - `/our-services/ai-solutions/` |
| | | - `/our-services/it-consulting/` |
| | | - `/our-services/it-managed-services/` |
| **Indexability** | Clean canonical | Provide self-referential canonical URL recommendation. |

---

## 3. Schema Markup (Structured Data)

Every case study should include a recommended JSON-LD `TechArticle` / `Article` schema snippet:

```json
{
  "@context": "https://schema.org",
  "@type": "TechArticle",
  "headline": "[Case Study Title]",
  "description": "[Meta Description]",
  "author": {
    "@type": "Organization",
    "name": "Jaarvis Technologies",
    "url": "https://jaarvis.com.au"
  },
  "publisher": {
    "@type": "Organization",
    "name": "Jaarvis Technologies",
    "logo": {
      "@type": "ImageObject",
      "url": "https://jaarvis.com.au/assets/logo.png"
    }
  },
  "about": [
    {
      "@type": "Thing",
      "name": "[Hero Service Line]"
    }
  ]
}
```
