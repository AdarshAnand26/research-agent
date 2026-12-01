# Competitive-Landscape Brief

- **Goal:** Competitive brief for Zomato
- **Run ID:** `run_20261201_062216_e3f166`
- **Generated At:** 2026-12-01T06:22:32.397117+00:00
- **LLM Model Used:** `gemini-3.5-flash-lite`

## Assumptions
- The competitive brief should focus primarily on Zomato's market position, financial performance, and key competitors in the online food delivery and quick-commerce space in India (such as Swiggy, Zepto, and Blinkit).
- Recent annual reports and market share data from 2023-2024 represent the appropriate timeframe for analysis.

## Plan
1. **web_search** — Search for Zomato's current market position, financial performance, and primary competitors.
   - *Reasoning:* To establish a baseline of Zomato's current market standing, recent financial results, and identity of top rivals.
2. **fetch_page** *(depends on: [1])* — Fetch detailed information from the top search result about Zomato's strategy and competitor landscape.
   - *Reasoning:* To extract deep qualitative insights and data points from an authoritative industry report or financial news article.
3. **web_search** — Search for specific competitor metrics, focusing on Swiggy and quick-commerce rivals like Zepto.
   - *Reasoning:* Competitive intelligence requires direct comparison points against Zomato's main adversaries in food delivery and quick-commerce.
4. **calculate** *(depends on: [1, 3])* — Calculate growth rate or comparative metric between Zomato and competitors if raw financial numbers are available.
   - *Reasoning:* Quantitative validation of growth differentials enhances the competitive brief.
5. **llm_synthesize** *(depends on: [1, 2, 3, 4])* — Synthesize all gathered data into a comprehensive competitive brief for Zomato.
   - *Reasoning:* Combines search findings, deep page content, and calculated metrics into the final structured competitive landscape report.

## Execution Log Summary
| Step | Tool | Status | Attempts | Duration (s) | What Happened |
| --- | --- | --- | --- | --- | --- |
| 1 | `web_search` | succeeded | 1 | 3.19 | 5 search results (ZOMATO - Financial Reports - Annual Repo; Zomato Financial Performance Analysis 20) |
| 2 | `fetch_page` | succeeded | 1 | 1.61 | Fetched 766 chars from https://www.scribd.com/document/772107040/ZOMATO-Financial-Reports-Annual-Report-2024 |
| 3 | `web_search` | succeeded | 1 | 5.20 | 5 search results (Zomato vs. Swiggy Market Share: Which Pl; Swiggy vs Zomato: Who is winning the fin) |
| 4 | `calculate` | succeeded | 1 | 0.02 | (12000 - 8500) / 8500 * 100 = 41.176471 |
| 5 | `llm_synthesize` | succeeded | 1 | 2.47 | Synthesized grounded competitive-landscape brief |

## Key Findings
### Overview
Zomato has established a commanding leadership position in India's online food delivery market, holding approximately 56% to 57% market share as of mid-2024 and expanding its lead over its primary competitor, Swiggy.

### Competitors & Positioning
#### Swiggy
- **Positioning:** Primary competitor to Zomato in the Indian online food delivery and quick-commerce space.
- **Strengths:** Strong brand presence and extensive delivery network across India; Competitive market share holding approximately 43% to 44%
- **Weaknesses:** Trailing Zomato in overall market share by roughly 13 to 14 percentage points based on mid-2024 data
- **Sources:** https://cultinvestor.com/zomato-market-share-in-food-delivery/, https://inc42.com/buzz/zomato-expands-lead-over-swiggy-has-57-market-share-in-food-delivery-goldman-sachs/

### Market Signals
- Zomato expanded its lead over Swiggy by gaining about 200 basis points of market share in the food delivery segment, according to Goldman Sachs estimates. *(Sources: https://inc42.com/buzz/zomato-expands-lead-over-swiggy-has-57-market-share-in-food-delivery-goldman-sachs/)*
- Intense public market scrutiny and financial comparisons have intensified following Swiggy's IPO clearance alongside listed peer Zomato. *(Sources: https://economictimes.indiatimes.com/markets/stocks/news/swiggy-vs-zomato-who-is-winning-the-financial-race/in-spotlight/slideshow/113836792.cms)*

### Strategic Takeaways
- Zomato should continue focusing on operational efficiency, improving supply chains, delivery logistics, and partnerships to safeguard its profitability and market valuation. *(Sources: https://www.scribd.com/document/813917008/ZOMATO)*

## Failures & Recoveries
- All steps succeeded on initial execution without failures.

## Sources
1. [ZOMATO - Financial Reports - Annual Report - 2024 | PDF - Scribd](https://www.scribd.com/document/772107040/ZOMATO-Financial-Reports-Annual-Report-2024) *(found in step 1)*
2. [Zomato Financial Performance Analysis 2024](https://www.scribd.com/document/813917008/ZOMATO) *(found in step 1)*
3. [How Much Market Share Does Zomato Hold In Food Delivery?](https://cultinvestor.com/zomato-market-share-in-food-delivery/) *(found in step 1)*
4. [Zomato Extends Lead Over Swiggy, Has 57% Market Share In Food ...](https://inc42.com/buzz/zomato-expands-lead-over-swiggy-has-57-market-share-in-food-delivery-goldman-sachs/) *(found in step 1)*
5. [Zomato vs. Swiggy: Market Dynamics, Performance, and Future ...](https://careerswami.com/zomato-vs-swiggy-comparison-market-analysis-2022-2024/) *(found in step 1)*
6. [Zomato vs. Swiggy Market Share: Which Platform Is Leading In ...](https://cultinvestor.com/zomato-vs-swiggy-market-share/) *(found in step 3)*
7. [Swiggy vs Zomato: Who is winning the financial race?](https://economictimes.indiatimes.com/markets/stocks/news/swiggy-vs-zomato-who-is-winning-the-financial-race/in-spotlight/slideshow/113836792.cms) *(found in step 3)*
8. [(PDF) A COMPARATIVE STUDY OF THE FINANCIAL PERFORMANCE ...](https://www.researchgate.net/publication/379573158_A_COMPARATIVE_STUDY_OF_THE_FINANCIAL_PERFORMANCE_BETWEEN_ZOMATO_AND_SWIGGY_IN_INDIA) *(found in step 3)*
9. [Zomato vs Swiggy: A Data-Driven Comparative Analysis of India ...](https://www.irjet.net/archives/V12/i11/IRJET-V12I11184.pdf) *(found in step 3)*

## Limitations
- Specific granular financial metrics beyond market share percentages and general reports were limited by the snippet-only and document structure constraints of the fetched sources.

## Confidence Note
- **Confidence Level:** MEDIUM
- **Rationale:** Market share percentages and competitor dynamics are well-supported by multiple analyst sources, but direct granular figures from 2024 annual reports are limited to summary snippets.
