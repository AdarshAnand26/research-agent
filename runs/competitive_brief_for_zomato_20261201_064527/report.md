# Competitive-Landscape Brief

- **Goal:** Competitive brief for Zomato
- **Run ID:** `run_20261201_064527_d07246`
- **Generated At:** 2026-12-01T06:45:48.486821+00:00
- **LLM Model Used:** `gemini-3.1-flash-lite`

## Data Freshness
- **Reference Date:** 2026-12-01
- **Newest Source Date:** 2026
- **Newest Source URL:** https://quickcommercemap.com/reports/blinkit-strategy-2026

## Assumptions
- Zomato refers to the Indian food delivery and quick-commerce company.
- The brief should focus on current market positioning, recent financial performance, and key competitors as of December 2026.

## Plan
1. **web_search** — Search for Zomato's current market status, recent rebranding or name changes, and primary competitors.
   - *Reasoning:* To establish the current identity of the company and identify the main competitive landscape.
2. **fetch_page** *(depends on: [1])* — Fetch the latest financial report or investor presentation page for Zomato.
   - *Reasoning:* To obtain raw data for financial performance analysis.
3. **extract_figures** *(depends on: [2])* — Extract key financial figures from the fetched Zomato report.
   - *Reasoning:* To isolate specific metrics needed for performance calculation.
4. **calculate** *(depends on: [3])* — Calculate the quarter-over-quarter revenue growth rate.
   - *Reasoning:* To quantify the recent growth trajectory of Zomato.
5. **web_search** — Search for recent news and strategic shifts regarding Zomato's quick-commerce (Blinkit) or other business lines.
   - *Reasoning:* To understand the diversification strategy and competitive threats in non-food segments.
6. **llm_synthesize** *(depends on: [1, 4, 5])* — Synthesize all gathered data into a competitive brief.
   - *Reasoning:* To provide a comprehensive overview of Zomato's competitive landscape.

## Execution Log Summary
| Step | Tool | Status | Attempts | Duration (s) | What Happened |
| --- | --- | --- | --- | --- | --- |
| 1 | `web_search` | succeeded | 1 | 3.45 | 5 search results (Top 29 Zomato Competitors & Alternatives; Top 6 zomato.com Alternatives & Competit) |
| 2 | `fetch_page` | succeeded | 1 | 1.08 | Fetched 4003 chars from https://www.marketing91.com/zomato-competitors/ |
| 3 | `extract_figures` | failed | 1 | 1.31 | Figure extraction incomplete/ungrounded (missing targets: ['current_quarter_revenue', 'previous_quarter_revenue']) |
| 4 | `calculate` | skipped | 0 | 0.00 | Skipped because extract_figures step 3 failed or had missing figures. |
| 5 | `web_search` | succeeded | 2 | 7.97 | 3 search results (zomato blinkit news: Latest News & Video; India Quick Commerce 2026: Blinkit, Zept) |
| 6 | `llm_synthesize` | succeeded | 1 | 3.55 | Synthesized grounded competitive-landscape brief |

## Key Findings
### Overview
As of December 2026, Zomato (referred to in some financial contexts as 'Eternal') maintains a dominant position in the Indian food delivery and quick-commerce sectors. The company's strategy centers on balancing restaurant commissions, delivery fees, and advertising with the rapid expansion of its quick-commerce arm, Blinkit, which leads the market in dark-store infrastructure.

### Competitors & Positioning
#### Swiggy
- **Positioning:** Primary domestic competitor in food delivery and quick-commerce (Instamart).
- **Strengths:** Strong brand presence in India; Integrated food and quick-commerce ecosystem
- **Weaknesses:** Lower dark-store footprint compared to Blinkit
- **Sources:** https://www.marketing91.com/zomato-competitors/, https://quickcommercemap.com/reports/blinkit-strategy-2026

#### Zepto
- **Positioning:** Pure-play quick-commerce competitor.
- **Strengths:** Significant dark-store network (1,088 locations)
- **Weaknesses:** Lacks the diversified restaurant discovery/delivery ecosystem of Zomato
- **Sources:** https://quickcommercemap.com/reports/blinkit-strategy-2026

#### Uber Eats
- **Positioning:** Global food delivery competitor.
- **Strengths:** Extensive global footprint; Strong technological infrastructure
- **Weaknesses:** Limited direct competition in the Indian quick-commerce market
- **Sources:** https://www.marketing91.com/zomato-competitors/

### Market Signals
- Blinkit leads the Indian quick-commerce market with 1,955 dark stores, representing a 34.8% market share. *(Sources: https://quickcommercemap.com/reports/blinkit-strategy-2026)*
- Goldman Sachs projects the company (Eternal) to reach $1 billion EBITDA by FY29, driven by Blinkit's margin expansion. *(Sources: https://economictimes.indiatimes.com/topic/zomato-blinkit-news)*

### Strategic Takeaways
- The company is increasingly focused on quick-commerce as a primary growth engine, leveraging its dark-store lead to achieve scale and profitability. *(Sources: https://economictimes.indiatimes.com/topic/zomato-blinkit-news, https://quickcommercemap.com/reports/blinkit-strategy-2026)*
- Success in the current landscape depends on maintaining demand while managing merchant fees and customer acquisition costs in a highly competitive environment. *(Sources: https://balancedscorecardexamples.com/blogs/company-brand-position/zomato)*

## Failures & Recoveries
- **Step 3 (`extract_figures`)** -> `failed` (attempts=1)
  - Error: Figure extraction incomplete/ungrounded (missing targets: ['current_quarter_revenue', 'previous_quarter_revenue'])
- **Step 4 (`calculate`)** -> `skipped` (attempts=0)
  - Error: Skipped because extract_figures step 3 failed or had missing figures.
- **Step 5 (`web_search`)** -> `succeeded` (attempts=2)
  - Recovery: Succeeded on retry 1 after transient failure.

## Sources
1. [Top 29 Zomato Competitors & Alternatives in 2026 - Marketing91](https://www.marketing91.com/zomato-competitors/) *(found in step 1)*
2. [Top 6 zomato.com Alternatives & Competitors - Semrush](https://www.semrush.com/website/zomato.com/competitors/) *(found in step 1)*
3. [Top Zomato Competitors & Lookalikes - markets.apistemic.com](https://markets.apistemic.com/companies/zomato-9dd9q) *(found in step 1)*
4. [Zomato Competitive Landscape 2025: 2 Rivals, 3 Moats](https://balancedscorecardexamples.com/blogs/company-brand-position/zomato) *(found in step 1)*
5. [Top Zomato Alternatives, Competitors - CB Insights](https://www.cbinsights.com/company/zomato-media/alternatives-competitors) *(found in step 1)*
6. [zomato blinkit news: Latest News & Videos, Photos about ...](https://economictimes.indiatimes.com/topic/zomato-blinkit-news) *(found in step 5)*
7. [India Quick Commerce 2026: Blinkit, Zepto, Instamart](https://digitalinasia.com/india-quick-commerce-blinkit-zepto-instamart/) *(found in step 5)*
8. [The Blinkit Strategy Report 2026 - quickcommercemap.com](https://quickcommercemap.com/reports/blinkit-strategy-2026) *(found in step 5)*

## Limitations
- Financial figure extraction failed due to missing specific quarterly revenue data in the provided tool outputs.
- The term 'Eternal' is noted as a potential corporate reference, but the brief continues to use 'Zomato' as requested by the user.
- 2 step(s) did not complete cleanly: Step 3 (failed), Step 4 (skipped)

## Confidence Note
- **Confidence Level:** HIGH
- **Rationale:** The brief is synthesized from recent 2026 market reports and news, providing a clear picture of the competitive landscape and strategic direction, despite the lack of raw financial statements.
