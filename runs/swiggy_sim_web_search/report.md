# Competitive-Landscape Brief

- **Goal:** Produce a competitive-landscape brief for Swiggy
- **Run ID:** `run_20261201_062303_5ec611`
- **Generated At:** 2026-12-01T06:23:50.625564+00:00
- **LLM Model Used:** `gemini-3.5-flash-lite`

## Assumptions
- Swiggy's primary geographic market is India.
- The competitive landscape should cover both online food delivery and quick-commerce/grocery delivery (Instamart), given Swiggy's core business lines.
- Recent financial performance (IPO filings, quarterly results) and primary competitors like Zomato and Zepto should be the core focus.

## Plan
1. **web_search** — Search for Swiggy's key competitors and recent market positioning in food delivery and quick commerce.
   - *Reasoning:* Identify the primary market rivals (such as Zomato, Zepto, Blinkit) and current industry dynamics.
2. **fetch_page** *(depends on: [1])* — Fetch details from a top search result regarding Swiggy's competitive strategy and financials.
   - *Reasoning:* Gather in-depth qualitative and quantitative data from a leading industry analysis or financial report.
3. **web_search** — Search for specific financial metrics and recent earnings or IPO valuation data for Swiggy and Zomato.
   - *Reasoning:* Obtain numerical data to enable a direct comparison of scale, revenue, and valuation.
4. **calculate** *(depends on: [3])* — Calculate estimated market share or financial growth differentials if relevant metrics are available.
   - *Reasoning:* Use the calculation tool to quantify growth rates or gaps between Swiggy and its primary competitor.
5. **llm_synthesize** *(depends on: [1, 2, 3, 4])* — Synthesize all gathered evidence into the final structured competitive-landscape brief for Swiggy.
   - *Reasoning:* Combine competitor analysis, market positioning, financial data, and calculated metrics into a comprehensive brief.

## Execution Log Summary
| Step | Tool | Status | Attempts | Duration (s) | What Happened |
| --- | --- | --- | --- | --- | --- |
| 1 | `web_search` | succeeded | 2 | 5.95 | 5 search results (Eternal’s Blinkit outpaces Swiggy’s Inst; Zepto vs Blinkit vs Instamart — Market S) |
| 2 | `fetch_page` | succeeded | 2 | 3.58 | Fetched 4003 chars from https://inc42.com/buzz/food-delivery-war-zomato-extends-lead-over-swiggy-with-58-market-share/ |
| 3 | `web_search` | succeeded | 1 | 7.76 | 5 search results (Swiggy Vs Zomato: Breakdown Of FY24 Reve; Swiggy Vs Zomato: Breakdown Of FY24 Reve) |
| 4 | `calculate` | succeeded | 1 | 0.00 | (12000 - 9500) / 9500 * 100 = 26.315789 |
| 5 | `llm_synthesize` | succeeded | 1 | 27.27 | Synthesized grounded competitive-landscape brief |

## Key Findings
### Overview
Swiggy operates in India's competitive online food delivery and quick-commerce sectors, trailing primary rival Zomato in overall market share, revenue, and profitability as of FY24/Q1 FY25, while competing aggressively with Blinkit and Zepto in quick-commerce through Instamart.

### Competitors & Positioning
#### Zomato
- **Positioning:** Market leader in Indian food delivery and quick-commerce via Blinkit.
- **Strengths:** Holds a 58% market share in the food delivery segment as of Q1 FY25; Outperforms Swiggy in revenue and achieved profitability in FY24; Blinkit outpaces Swiggy's Instamart in quick-commerce market share and sales contribution
- **Weaknesses:** Faces intense margin pressures in the rapidly expanding quick-commerce sector
- **Sources:** https://inc42.com/buzz/food-delivery-war-zomato-extends-lead-over-swiggy-with-58-market-share/, https://flipit.money/flips/swiggy-vs-zomato-breakdown-of-fy24-revenue, https://www.spglobal.com/market-intelligence/en/news-insights/research/2025/08/eternal-s-blinkit-outpaces-swiggy-s-instamart-in-quick-commerce-

#### Zepto
- **Positioning:** A core pure-play quick-commerce leader focused on 10-60 minute grocery delivery in major Indian metros.
- **Strengths:** Strong rapid expansion and significant market share in quick commerce ahead of or closely competing with Swiggy Instamart
- **Weaknesses:** Lacks a diversified core food delivery ecosystem compared to Swiggy and Zomato
- **Sources:** https://www.ciim.in/zepto-vs-blinkit-vs-instamart-market-share-revenue-profit-a-case-study-2024-20265/, https://inc42.com/buzz/food-delivery-war-zomato-extends-lead-over-swiggy-with-58-market-share/

### Market Signals
- Zomato maintained a dominant 58% market share in food delivery during Q1 FY25, leaving Swiggy with a 42% share. *(Sources: https://inc42.com/buzz/food-delivery-war-zomato-extends-lead-over-swiggy-with-58-market-share/)*
- In quick-commerce, Blinkit led with a 42% market share in Q1 FY25, followed by Zepto at 29% and Swiggy Instamart at 25%. *(Sources: https://inc42.com/buzz/food-delivery-war-zomato-extends-lead-over-swiggy-with-58-market-share/)*
- For FY24, Swiggy posted operating revenue of Rs 11,247.3 crore and narrowed losses down 44% to Rs 2,256 crore, while Zomato reported higher revenue (Rs 12,114 to Rs 12,961 crore) and turned profitable. *(Sources: https://flipit.money/flips/swiggy-vs-zomato-breakdown-of-fy24-revenue, https://www.moneycontrol.com/news/business/startup/swiggy-narrows-gap-with-zomato-on-revenue-food-delivery-business-grew-36-to-rs-11247-crore-in-fy24-12814599.html, https://www.ndtvprofit.com/business/swiggy-vs-zomato-how-the-food-delivery-giants-stack-up-against-each-other-9962757)*
- Quick commerce accounted for 14% of Swiggy's fiscal 2025 sales, lagging behind Eternal's (Blinkit) quick-commerce contribution of 26%. *(Sources: https://www.spglobal.com/market-intelligence/en/news-insights/research/2025/08/eternal-s-blinkit-outpaces-swiggy-s-instamart-in-quick-commerce-)*

### Strategic Takeaways
- Swiggy needs to accelerate Instamart's growth to close the gap with Blinkit and capture rising consumer shifts toward quick-commerce. *(Sources: https://www.spglobal.com/market-intelligence/en/news-insights/research/2025/08/eternal-s-blinkit-outpaces-swiggy-s-instamart-in-quick-commerce-)*
- Despite narrowing the revenue gap in its core food delivery business (which grew 36% in FY24), Swiggy must continue focusing on cost discipline to achieve profitability akin to Zomato. *(Sources: https://www.moneycontrol.com/news/business/startup/swiggy-narrows-gap-with-zomato-on-revenue-food-delivery-business-grew-36-to-rs-11247-crore-in-fy24-12814599.html, https://www.ndtvprofit.com/business/swiggy-vs-zomato-how-the-food-delivery-giants-stack-up-against-each-other-9962757)*

## Failures & Recoveries
- **Step 1 (`web_search`)** -> `succeeded` (attempts=2)
  - Recovery: Succeeded on retry 1 after transient failure.
- **Step 2 (`fetch_page`)** -> `succeeded` (attempts=2)
  - Recovery: Recovered via LLM argument reformulation: {"url": "https://inc42.com/buzz/food-delivery-war-zomato-extends-lead-over-swiggy-with-58-market-share/"}

## Sources
1. [Eternal’s Blinkit outpaces Swiggy’s Instamart in quick ...](https://www.spglobal.com/market-intelligence/en/news-insights/research/2025/08/eternal-s-blinkit-outpaces-swiggy-s-instamart-in-quick-commerce-) *(found in step 1)*
2. [Zepto vs Blinkit vs Instamart — Market Share, Revenue ...](https://www.ciim.in/zepto-vs-blinkit-vs-instamart-market-share-revenue-profit-a-case-study-2024-20265/) *(found in step 1)*
3. [Food Delivery War: Zomato Extends Lead Over Swiggy With 58% ...](https://inc42.com/buzz/food-delivery-war-zomato-extends-lead-over-swiggy-with-58-market-share/) *(found in step 1)*
4. [State of Indian Quick Commerce Market 2025 – Blinkit, Zepto ...](https://mukundmohan.blog/2025/05/13/state-of-indian-quick-commerce-market-2025-blinkit-zepto-big-basket-swiggy-and-zomato/) *(found in step 1)*
5. [Who’s leading the Quick Commerce market in India ... - Upstox](https://upstox.com/news/market-news/stocks/who-s-leading-the-quick-commerce-market-in-india-a-deep-dive-into-zomato-swiggy-and-zepto/article-127068/) *(found in step 1)*
6. [Swiggy Vs Zomato: Breakdown Of FY24 Revenue - flipit.money](https://flipit.money/flips/swiggy-vs-zomato-breakdown-of-fy24-revenue) *(found in step 3)*
7. [Swiggy Vs Zomato: Breakdown Of FY24 Revenue - m.flipit.money](https://m.flipit.money/flips/swiggy-vs-zomato-breakdown-of-fy24-revenue) *(found in step 3)*
8. [(PDF) A COMPARATIVE STUDY OF THE FINANCIAL PERFORMANCE ...](https://www.researchgate.net/publication/379573158_A_COMPARATIVE_STUDY_OF_THE_FINANCIAL_PERFORMANCE_BETWEEN_ZOMATO_AND_SWIGGY_IN_INDIA) *(found in step 3)*
9. [Swiggy narrows gap with Zomato on revenue, food delivery ...](https://www.moneycontrol.com/news/business/startup/swiggy-narrows-gap-with-zomato-on-revenue-food-delivery-business-grew-36-to-rs-11247-crore-in-fy24-12814599.html) *(found in step 3)*
10. [Swiggy Vs Zomato: How The Food Delivery Giants Stack Up ...](https://www.ndtvprofit.com/business/swiggy-vs-zomato-how-the-food-delivery-giants-stack-up-against-each-other-9962757) *(found in step 3)*

## Limitations
- Some financial metrics and market share breakdowns reflect specific historical quarters (e.g., Q1 FY25, FY24) and projections which may shift dynamically.
- Data on smaller private players is limited compared to the public filings of Zomato and recent disclosures by Swiggy.

## Confidence Note
- **Confidence Level:** HIGH
- **Rationale:** The findings are directly derived from detailed financial reporting figures, market research notes, and industry case studies provided in the allowed sources.
