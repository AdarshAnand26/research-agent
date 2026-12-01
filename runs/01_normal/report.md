# Competitive-Landscape Brief

- **Goal:** Competitive brief for Eternal Limited (formerly Zomato)
- **Run ID:** `run_20261201_123338_583cb9`
- **Generated At:** 2026-12-01T12:36:32.603838+00:00
- **LLM Model Used:** `gemini-3.1-flash-lite`
- **LLM Calls:** 10 real call(s) (cache hits: 0)

## Data Freshness
- **Reference Date:** 2026-12-01
- **Newest Source Date:** 2026
- **Newest Source URL:** https://firmsworld.com/eternal-zomato/

## Assumptions
- The user refers to the Indian food delivery and quick-commerce company Zomato, which has recently undergone corporate restructuring or rebranding to 'Eternal Limited'.
- The research will focus on the current market position, key competitors in food delivery and quick-commerce, and recent financial performance.

## Plan
1. **web_search** — Search for the current corporate structure and market positioning of Eternal Limited (formerly Zomato).
   - *Reasoning:* To confirm the rebranding and identify the primary business segments and current market standing.
2. **web_search** — Search for the latest financial results or investor relations filings for Eternal Limited.
   - *Reasoning:* To obtain a specific URL for financial data as required by the validation rules.
3. **fetch_page** *(depends on: [2])* — Fetch the latest investor relations or financial report page for Eternal Limited.
   - *Reasoning:* To obtain raw financial data for performance analysis from a targeted financial source.
4. **extract_figures** *(depends on: [3])* — Extract key financial metrics from the fetched investor report.
   - *Reasoning:* To isolate specific figures needed for performance calculations.
5. **calculate** *(depends on: [4])* — Calculate the quarter-over-quarter revenue growth rate.
   - *Reasoning:* To quantify the growth trajectory of the company using extracted figures.
6. **web_search** — Search for primary competitors in the food delivery and quick-commerce sectors.
   - *Reasoning:* To identify the competitive landscape and key market rivals.
7. **llm_synthesize** *(depends on: [1, 5, 6])* — Synthesize the competitive brief.
   - *Reasoning:* To compile all gathered data into a structured competitive landscape report.

## Execution Log Summary
| Step | Tool | Status | Attempts | Duration (s) | What Happened |
| --- | --- | --- | --- | --- | --- |
| 1 | `web_search` | succeeded | 1 | 6.23 | 5 search results (Eternal Limited - Wikipedia; Eternal Limited Marketing Analysis Repor) |
| 2 | `web_search` | succeeded | 1 | 3.67 | 3 search results (Financial Reports & Presentations \| Eter; Investor Relations \| Eternal - Zomato) |
| 3 | `fetch_page` | succeeded | 2 | 10.02 | Fetched 4003 chars from https://b.zmtcdn.com/investor-relations/Eternal_Shareholders_Letter_Q2FY26_Results.pdf |
| 4 | `extract_figures` | succeeded | 3 | 109.69 | Extracted 3 grounded figure(s): current_quarter_adjusted_revenue=13968.0 [INR crore, Q2FY26], current_quarter_adjusted_ebitda=500.0 [INR crore, Q2FY26], previous_quarter_adjusted_ebitda=451.0 [INR crore, Q1FY26] |
| 5 | `calculate` | failed | 0 | 17.20 | Grounded calculation could not be constructed: The required figures for 'previous_quarter_revenue' are not present in the Extracted Figures. |
| 6 | `web_search` | succeeded | 3 | 16.42 | 5 search results (Eternal Limited - Wikipedia; Zomato \| Eternal) |
| 7 | `llm_synthesize` | succeeded | 1 | 3.44 | Synthesized grounded competitive-landscape brief |

## Key Findings
### Overview
Eternal Limited (formerly Zomato Limited) is a Gurugram-based multinational holding company operating a diversified digital ecosystem including food delivery (Zomato), quick-commerce (Blinkit), and B2B food supply (Hyperpure). As of Q2 FY26, the company reported consolidated Adjusted Revenue of INR 13,968 crore and an absolute Adjusted EBITDA of over INR 500 crore for the food delivery segment.

### Extracted Figures
| Metric | Value (with Unit & Period) | Status | Source Quote |
| --- | --- | --- | --- |
| current_quarter_adjusted_revenue | 13968.0 INR crore (Q2FY26) | grounded | "Adjusted Revenue grew 172% YoY (85% QoQ) to INR 13,968 crore" |
| current_quarter_adjusted_ebitda | 500.0 INR crore (Q2FY26) | grounded | "the business delivered an absolute Adjusted EBITDA of over INR 500 crore for the quarter" |
| previous_quarter_adjusted_ebitda | 451.0 INR crore (Q1FY26) | grounded | "(vs INR 451 crore in Q1FY26)" |

### Competitors & Positioning
#### Swiggy
- **Positioning:** Primary competitor in the Indian food delivery and quick-commerce sectors.
- **Strengths:** Established duopoly participant in the Indian food delivery market.
- **Weaknesses:** Market share competition with Eternal Limited's Blinkit and Zomato platforms.
- **Sources:** https://economictimes.indiatimes.com/markets/stocks/news/eternal-extends-leadership-in-both-quick-commerce-food-delivery-bernstein-says-citing-5-data-points/articleshow/125407513.cms, https://univest.in/blogs/eternal-vs-swiggy-stock-comparison

### Market Signals
- Eternal Limited has shifted its quick-commerce business model to inventory ownership, significantly impacting reported revenue figures due to the inclusion of the full monetary value of goods sold. *(Sources: https://b.zmtcdn.com/investor-relations/Eternal_Shareholders_Letter_Q2FY26_Results.pdf)*
- Quick-commerce growth accelerated to 137% YoY in Q2 FY26, with the company expanding its network to 1,816 stores. *(Sources: https://b.zmtcdn.com/investor-relations/Eternal_Shareholders_Letter_Q2FY26_Results.pdf)*

### Strategic Takeaways
- The company is prioritizing market share growth in quick commerce, which has resulted in slower-than-anticipated margin improvements in that segment. *(Sources: https://b.zmtcdn.com/investor-relations/Eternal_Shareholders_Letter_Q2FY26_Results.pdf)*
- Food delivery growth is showing signs of recovery, with NOV (Net Order Value) growth reaching 14% YoY in Q2 FY26. *(Sources: https://b.zmtcdn.com/investor-relations/Eternal_Shareholders_Letter_Q2FY26_Results.pdf)*

## Failures & Recoveries
- **Step 3 (`fetch_page`)** -> `succeeded` (attempts=2)
  - Recovery: Recovered via LLM argument reformulation: {"url": "https://b.zmtcdn.com/investor-relations/Eternal_Shareholders_Letter_Q2FY26_Results.pdf"}
- **Step 4 (`extract_figures`)** -> `succeeded` (attempts=3)
  - Recovery: Tried ranked source https://www.eternal.com/investor-relations/ -> Figure extraction incomplete/ungrounded (missing targets: ['current_quarter_revenue', 'previous_quarter_revenue'])
  - Recovery: Reformulated targets: ['current_quarter_revenue', 'previous_quarter_revenue'] -> ['current_quarter_adjusted_revenue', 'previous_quarter_adjusted_revenue'] on fetched text #1 (https://b.zmtcdn.com/investor-relations/Eternal_Shareholders_Letter_Q2FY26_Results.pdf; reason: The source text provides 'Adjusted Revenue' for the current quarter (Q2FY26) and implies the previous quarter's figure through the provided growth percentage, though the absolute value for the previous quarter is not explicitly stated as a standalone figure. However, the text provides explicit 'Adjusted EBITDA' figures for both the current and previous quarters, which are comparable financial metrics.)
- **Step 5 (`calculate`)** -> `failed` (attempts=0)
  - Error: Grounded calculation could not be constructed: The required figures for 'previous_quarter_revenue' are not present in the Extracted Figures.
- **Step 6 (`web_search`)** -> `succeeded` (attempts=3)
  - Recovery: Succeeded on retry 2 after transient failure.

## Sources
1. [Eternal Limited - Wikipedia](https://en.wikipedia.org/wiki/Eternal_Limited) *(found in step 1)*
2. [Eternal Limited Marketing Analysis Report](https://www.scribd.com/document/949312456/Marketing-Report-on-Eternal-Limited-Group-C5) *(found in step 1)*
3. [Eternal Limited (NSE: ZOMATO): Corporate Profile & Financials](https://firmsworld.com/eternal-zomato/) *(found in step 1)*
4. [Eternal Limited - Company Profile & Financials | The Company ...](https://www.thecompanycheck.com/company/eternal-limited/L93030DL2010PLC198141) *(found in step 1)*
5. [Eternal Limited: Business Model Insights | PDF | Market ...](https://www.scribd.com/document/908974407/Eternal-Ltd-Business-Economics-Analysis) *(found in step 1)*
6. [Financial Reports & Presentations | Eternal - Zomato](https://www.eternal.com/investor-relations/results/) *(found in step 2)*
7. [Investor Relations | Eternal - Zomato](https://www.eternal.com/investor-relations/) *(found in step 2)*
8. [Headline Results for Q2FY26 - b.zmtcdn.com](https://b.zmtcdn.com/investor-relations/Eternal_Shareholders_Letter_Q2FY26_Results.pdf) *(found in step 2)*
9. [Zomato | Eternal](https://www.eternal.com/our-businesses/zomato/) *(found in step 6)*
10. [Eternal](https://www.eternal.com/) *(found in step 6)*
11. [Eternal extends leadership in both quick commerce & food ...](https://economictimes.indiatimes.com/markets/stocks/news/eternal-extends-leadership-in-both-quick-commerce-food-delivery-bernstein-says-citing-5-data-points/articleshow/125407513.cms) *(found in step 6)*
12. [Eternal vs Swiggy: Food Delivery Stocks Compared 2027](https://univest.in/blogs/eternal-vs-swiggy-stock-comparison) *(found in step 6)*

## Limitations
- The calculation for quarter-over-quarter revenue growth could not be performed due to the absence of specific prior-quarter revenue figures in the provided source data.
- Financial data is primarily sourced from Q2 FY26 reports; while some sources mention FY 2026 or FY 2027, specific audited breakdowns for the most recent periods are limited.
- 1 step(s) did not complete cleanly: Step 5 (failed)

## Confidence Note
- **Confidence Level:** HIGH
- **Rationale:** The brief is based on official investor relations documents and reputable financial news sources. Financial figures are explicitly cited from the Q2 FY26 shareholder letter.
