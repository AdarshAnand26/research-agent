# Competitive-Landscape Brief

- **Goal:** Create a competitive brief for Swiggy, including its market position, recent financial performance, and key competitors as of December 2026.
- **Run ID:** `run_20261201_122611_e1082c`
- **Generated At:** 2026-12-01T12:26:42.582382+00:00
- **LLM Model Used:** `gemini-3.1-flash-lite`
- **LLM Calls:** 7 real call(s) (cache hits: 0)

## Data Freshness
- **Reference Date:** 2026-12-01
- **Newest Source Date:** 2026
- **Newest Source URL:** https://www.swiggy.com/corporate/investor-relations/reports-and-publications/

## Assumptions
- Swiggy refers to the Indian food delivery and quick-commerce company.
- Financial data is available via public filings or recent news reports.
- The competitive landscape includes major players like Zomato and Zepto.

## Plan
1. **web_search** — Search for Swiggy's current market status, recent rebranding, and primary competitors.
   - *Reasoning:* To establish the current operational identity and identify the main competitive set.
2. **web_search** — Search for Swiggy's latest financial performance metrics.
   - *Reasoning:* To gather raw data for financial analysis.
3. **fetch_page** *(depends on: [1])* — Fetch detailed information from a primary source regarding Swiggy's business model and recent strategic shifts.
   - *Reasoning:* To get granular details on their quick-commerce (Instamart) and food delivery strategy.
4. **extract_figures** *(depends on: [2])* — Extract financial figures from the search results.
   - *Reasoning:* To prepare the data for calculation.
5. **calculate** *(depends on: [4])* — Calculate the profit margin ratio.
   - *Reasoning:* To quantify financial efficiency using symbolic variables.
6. **llm_synthesize** *(depends on: [1, 3, 5])* — Synthesize all gathered information into a competitive brief.
   - *Reasoning:* To provide the final deliverable.

## Execution Log Summary
| Step | Tool | Status | Attempts | Duration (s) | What Happened |
| --- | --- | --- | --- | --- | --- |
| 1 | `web_search` | succeeded | 2 | 6.36 | 5 search results (Swiggy Limited (SWIGGY) Competitive Anal; Swiggy - 2026 Company Profile, Team, Fun) |
| 2 | `web_search` | succeeded | 1 | 3.98 | 5 search results (Reports and Publications - Swiggy; Financial Results - Swiggy) |
| 3 | `fetch_page` | succeeded | 2 | 4.53 | Fetched 4002 chars from https://www.swiggy.com/corporate/investor-relations/reports-and-publications/ |
| 4 | `extract_figures` | succeeded | 2 | 3.03 | Extracted 1 grounded figure(s): annual_revenue=230530000000.0 |
| 5 | `calculate` | failed | 0 | 1.77 | Grounded calculation could not be constructed: The required variable 'net_profit' is not present in the Extracted Figures. |
| 6 | `llm_synthesize` | succeeded | 1 | 4.19 | Synthesized grounded competitive-landscape brief |

## Key Findings
### Overview
As of December 2026, Swiggy maintains a strong market position in India's food delivery and quick-commerce sectors, reporting a consolidated revenue of INR 23,053 Crores for FY2026, representing a 51.4% year-on-year growth.

### Competitors & Positioning
#### Zomato
- **Positioning:** Primary competitor in food delivery and quick-commerce.
- **Strengths:** Strong market presence; Direct competition in core delivery segments
- **Weaknesses:** Intense market rivalry impacting margins
- **Sources:** https://koalagains.com/stocks/NSE/SWIGGY/competition, https://exactitudeconsultancy.com/companies/swiggy/

#### Zepto
- **Positioning:** Key competitor in the quick-commerce segment.
- **Strengths:** Specialized focus on rapid delivery
- **Weaknesses:** Limited service scope compared to Swiggy's diversified ecosystem
- **Sources:** https://tracxn.com/d/companies/swiggy/__8L46lNfjqGM9DHz7xSR4zs7iWwa57QNKLZaVbfNa3T4

### Market Signals
- Swiggy completed a significant INR 10,000 Crores Qualified Institutions Placement (QIP) and monetized its stake in Rapido for approximately INR 2,400 Crores to strengthen its balance sheet. *(Sources: https://scanx.trade/stock-market-news/companies/swiggy-latest-results-consolidated-revenue-up-51-4-yoy-to-23-053-crore-in-fy26/46497127)*
- B2C Gross Order Value (GOV) grew by 45.5% to INR 67,734 Crores in FY2026. *(Sources: https://scanx.trade/stock-market-news/companies/swiggy-latest-results-consolidated-revenue-up-51-4-yoy-to-23-053-crore-in-fy26/46497127)*

### Strategic Takeaways
- Swiggy is prioritizing capital efficiency and balance sheet strength through strategic divestments and institutional funding to support its expansion in food tech and quick commerce. *(Sources: https://scanx.trade/stock-market-news/companies/swiggy-latest-results-consolidated-revenue-up-51-4-yoy-to-23-053-crore-in-fy26/46497127, https://www.thecompanycheck.com/company/b/swiggy/gusdtizn0mtgywi5u)*

## Failures & Recoveries
- **Step 1 (`web_search`)** -> `succeeded` (attempts=2)
  - Recovery: Succeeded on retry 1 after transient failure.
- **Step 3 (`fetch_page`)** -> `succeeded` (attempts=2)
  - Recovery: Recovered via LLM argument reformulation: {"url": "https://www.swiggy.com/corporate/investor-relations/reports-and-publications/"}
- **Step 4 (`extract_figures`)** -> `succeeded` (attempts=2)
  - Recovery: Recovered via reformulated targets (The source text provides the annual revenue for FY 2025-26, but does not provide a specific net profit figure.) on https://www.swiggy.com/corporate/investor-relations/reports-and-publications/
- **Step 5 (`calculate`)** -> `failed` (attempts=0)
  - Error: Grounded calculation could not be constructed: The required variable 'net_profit' is not present in the Extracted Figures.

## Sources
1. [Swiggy Limited (SWIGGY) Competitive Analysis & Comparison ...](https://koalagains.com/stocks/NSE/SWIGGY/competition) *(found in step 1)*
2. [Swiggy - 2026 Company Profile, Team, Funding, Competitors ...](https://tracxn.com/d/companies/swiggy/__8L46lNfjqGM9DHz7xSR4zs7iWwa57QNKLZaVbfNa3T4) *(found in step 1)*
3. [Swiggy - 2026 Company Profile, Funding & Investors | The ...](https://www.thecompanycheck.com/company/b/swiggy/gusdtizn0mtgywi5u) *(found in step 1)*
4. [Swiggy Competitors & Competitive Strategy](https://corpdigest.com/company/swiggy/competitive-strategy) *(found in step 1)*
5. [Swiggy · company profile & market coverage | Exactitude ...](https://exactitudeconsultancy.com/companies/swiggy/) *(found in step 1)*
6. [Reports and Publications - Swiggy](https://www.swiggy.com/corporate/investor-relations/reports-and-publications/) *(found in step 2)*
7. [Financial Results - Swiggy](https://www.swiggy.com/corporate/investor-relations/financial-results/) *(found in step 2)*
8. [Swiggy Revenue 2026: ~$2.7B + Financial Statements](https://corpdigest.com/company/swiggy/financials) *(found in step 2)*
9. [Swiggy Latest Results: Consolidated Revenue Up 51.4% YoY to ...](https://scanx.trade/stock-market-news/companies/swiggy-latest-results-consolidated-revenue-up-51-4-yoy-to-23-053-crore-in-fy26/46497127) *(found in step 2)*
10. [Swiggy quarterly and annual financials: results, revenue ...](https://trendlyne.com/fundamentals/financials/2755533/SWIGGY/swiggy-ltd/) *(found in step 2)*

## Limitations
- Net profit figures were not explicitly provided in the source material, preventing the calculation of profit margins.
- Specific market share percentages for competitors were not available in the provided source data.
- 1 step(s) did not complete cleanly: Step 5 (failed)

## Confidence Note
- **Confidence Level:** HIGH
- **Rationale:** The brief is based on official FY2026 financial results and corporate filings from Swiggy's investor relations portal and verified financial news sources.
